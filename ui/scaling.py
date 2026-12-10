"""Extra interface scale, independent of Qt's system DPI scaling."""

import math
import sys
import weakref

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QAbstractButton, QHeaderView, QLayout, QBoxLayout, QGridLayout, QWidget
from qfluentwidgets import CardWidget, ImageLabel, RoundMenu

from . import tokens

SCALE_CHOICES = ('auto', '1.0', '1.1', '1.25', '1.3', '1.4', '1.5', '1.6', '1.75')
# 自动模式只做「分辨率补偿」：以 1080p 逻辑高度为基准，按 0.5 次幂收敛，
# 再与系统 DPI 取较大者；自动补偿的总倍率上限 1.75（系统 DPI 更高时跟随系统）。
AUTO_MAX_TOTAL = 1.75
REFERENCE_HEIGHT = 1080.0
AUTO_MIN_WINDOW_SCALE = tokens.MIN_INTERFACE_SCALE
# 段40收尾：仅限制由窗口宽度推导的倍率；显式 extra_scale 不受影响。
WINDOW_SCALE_FLOOR = 1.0
AUTO_REFERENCE_WINDOW_WIDTH = tokens.REFERENCE_WINDOW_WIDTH


def screen_factors(screen) -> dict[str, float | int]:
    """Return DPI / 96 and Qt logical screen/work-area dimensions, without re-scaling."""
    size = screen.size()
    available = screen.availableGeometry()
    return {
        'dpi': float(screen.logicalDotsPerInch()) / 96.0,
        'logical_width': size.width(),
        'logical_height': size.height(),
        'available_width': available.width(),
        'available_height': available.height(),
    }


def system_dpi(screen, hwnd=None, win32_get=None) -> int:
    """Return the *real* system DPI as an integer (96/120/144/168 on 100/125/150/175%).

    Qt5 reports ``logicalDotsPerInch() == 96`` under high-DPI scaling, so that
    value cannot drive the "系统 DPI" readout. Resolution order:

    1. ``GetDpiForWindow(hwnd)`` on Windows — the per-window effective DPI;
    2. ``screen.physicalDotsPerInch()`` — physical panel DPI;
    3. ``screen.logicalDotsPerInch()`` — last-resort fallback.

    ``win32_get`` is an injectable callable for offscreen tests (receives hwnd).
    Never raises: a bad handle or missing method degrades to the next source.
    """
    candidates = []
    getter = win32_get
    if getter is None and hwnd is not None and sys.platform == 'win32':
        try:
            import ctypes
            user32 = ctypes.windll.user32
            getter = lambda h: user32.GetDpiForWindow(int(h))
        except Exception:
            getter = None
    if getter is not None:
        try:
            candidates.append(getter(hwnd))
        except Exception:
            pass
    for method in ('physicalDotsPerInch', 'logicalDotsPerInch'):
        try:
            value = getattr(screen, method)()
            candidates.append(value)
        except Exception:
            pass
    for value in candidates:
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number) and number > 0:
            return int(round(number))
    return 96


def _clamp(value, low, high):
    return max(low, min(high, value))


def _auto_total(factors, dpi):
    """Auto-mode total scale: follow the system DPI, add damped resolution compensation."""
    height = factors['logical_height']
    resolution_gain = 1.0
    try:
        height = float(height)
    except (TypeError, ValueError):
        height = REFERENCE_HEIGHT
    if math.isfinite(height) and height > REFERENCE_HEIGHT:
        resolution_gain = min(AUTO_MAX_TOTAL, math.sqrt(height / REFERENCE_HEIGHT))
    total = dpi * resolution_gain
    # 不缩小到 100% 设计基线以下，也不低于系统 DPI（跟随系统 DPI）。
    total = max(total, dpi, 1.0)
    # 自动补偿的总倍率上限；系统 DPI 本身高于 1.75 时保持系统比例。
    total = min(total, max(dpi, AUTO_MAX_TOTAL))
    return total


def interface_factors(screen, ui_scale='auto'):
    """Extra scale (``z``) applied on top of Qt's system DPI, and the resulting ``total``.

    ``auto`` follows the system DPI and only adds damped compensation for logical
    screens taller than 1080p (1080p/100% is exactly 1.0); manual choices stay
    extra multiplier caps as the user picked them. The main window applies
    its available-width constraint to either setting.
    """
    factors = screen_factors(screen)
    dpi = factors['dpi']
    if not math.isfinite(dpi) or dpi <= 0:
        dpi = 1.0
    if str(ui_scale).strip().lower() == 'auto':
        extra = _auto_total(factors, dpi) / dpi
    else:
        try:
            extra = float(ui_scale)
        except (TypeError, ValueError):
            return interface_factors(screen, 'auto')
        if not math.isfinite(extra):
            return interface_factors(screen, 'auto')
        extra = _clamp(extra, 1.0, 1.75)
    extra = _clamp(extra, 1.0, 2.0)
    return dict(factors, dpi=dpi, z=extra, total=dpi * extra)


def auto_window_scale(width, height, screen_scale=1.0):
    """Fit the shared desktop structure to a window under the chosen scale cap.

    Height is validated with the geometry, while vertical page scrolling
    handles shorter windows. Using only width keeps the same design width
    across window aspect ratios and automatic or manual settings.
    """
    try:
        width = float(width)
        height = float(height)
        screen_scale = float(screen_scale)
    except (TypeError, ValueError):
        return 1.0
    if not all(math.isfinite(value) and value > 0 for value in (width, height, screen_scale)):
        return 1.0
    # 段40收尾：窗口变窄时不再整体缩小（下限 1.0，且不低于用户选择的倍率），
    # 小窗改由页面断点切换为上下堆叠。最小可读倍率与真实宽度断点另段实现。
    # 窗口宽度推导的倍率下限为 WINDOW_SCALE_FLOOR，且不低于所选倍率：窄窗不再整体缩小。
    fit = max(screen_scale, min(screen_scale, width / AUTO_REFERENCE_WINDOW_WIDTH), min(WINDOW_SCALE_FLOOR, screen_scale))
    return _clamp(fit, AUTO_MIN_WINDOW_SCALE, 2.0)


def _alive(widget):
    return widget is not None and not sip.isdeleted(widget)


def _scalable(widget):
    if not _alive(widget):
        return False
    root = widget.window()
    return (_alive(root) and not getattr(root, '_closing', False)
            and not getattr(root, '_studio_delete_pending', False)
            and (root.isVisible() or not root.testAttribute(Qt.WA_WState_ExplicitShowHide)))


def _managed_scale(widget):
    """Return whether a widget owns its scaled geometry and typography."""
    current = widget
    while isinstance(current, QWidget):
        if current.property('studioManagedScale'):
            return True
        current = current.parentWidget()
    return False


class InterfaceScaler(QObject):
    """Reapply immutable 100% baselines; never multiply previously scaled values."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.base_font = QFont(app.font())
        if self.base_font.pointSizeF() <= 0:
            self.base_font.setPointSizeF(10)
        self.scale = 1.0
        self.widgets = weakref.WeakKeyDictionary()
        self.layouts = weakref.WeakKeyDictionary()
        self.pending = weakref.WeakSet()
        self.applying = False
        self.disposed = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._refresh_pending)
        app.installEventFilter(self)

    def eventFilter(self, watched, event):
        if (self.disposed or self.applying
                or event.type() not in (QEvent.Polish, QEvent.Show, QEvent.StyleChange, QEvent.FontChange)
                or not isinstance(watched, QWidget) or not _scalable(watched)
                or _managed_scale(watched)):
            return False
        state = self.widgets.get(watched)
        if (state is not None and state['applied_scale'] == self.scale
                and watched.styleSheet() == state['last_style']
                and not self._font_size_changed(watched, state)):
            return False
        self.pending.add(watched)
        if not self.timer.isActive():
            self.timer.start(0)
        return False

    def _font_baseline(self, widget):
        if not widget.testAttribute(Qt.WA_SetFont):
            return None
        font = QFont(widget.font())
        if (font.pixelSize() <= 0 and self.scale != 1.0
                and font.pointSizeF() == self.app.font().pointSizeF()):
            font.setPointSizeF(self.base_font.pointSizeF())
        return font

    def _font_size_changed(self, widget, state):
        if state['font'] is None:
            return False
        font = widget.font()
        return (font.pixelSize(), font.pointSizeF()) != state['last_font_size']

    def _capture(self, widget):
        minimum, maximum = widget.minimumSize(), widget.maximumSize()
        state = dict(font=self._font_baseline(widget), applied_scale=None,
                     style=widget.styleSheet(), last_style=None, style_sources={}, last_font_size=None,
                     minimum=minimum, maximum=maximum)
        if isinstance(widget, QAbstractButton):
            state['icon'] = widget.iconSize()
        if isinstance(widget, QHeaderView):
            state['section_size'] = widget.defaultSectionSize()
        if isinstance(widget, CardWidget):
            state['radius'] = (widget.getBorderRadius(),)
        elif isinstance(widget, ImageLabel):
            state['radius'] = tuple(getattr(widget, name) for name in (
                '_topLeftRadius', '_topRightRadius', '_bottomLeftRadius', '_bottomRightRadius'))
        self.widgets[widget] = state
        return state

    def _refresh_widget(self, widget):
        if _managed_scale(widget):
            return
        state = self.widgets.get(widget)
        if state is None:
            state = self._capture(widget)
        style = widget.styleSheet()
        scale_changed = state['applied_scale'] != self.scale
        if not scale_changed and style == state['last_style'] and not self._font_size_changed(widget, state):
            return
        if state['last_style'] is not None and style != state['last_style']:
            state['style'] = state['style_sources'].get(style, style)
        scaled_style = tokens.scale_stylesheet(state['style'], self.scale)
        state['style_sources'][scaled_style] = state['style']
        state['last_style'] = scaled_style
        if style != scaled_style:
            widget.setStyleSheet(scaled_style)
        if state['font'] is not None:
            scaled_font = QFont(widget.font())
            if state['font'].pixelSize() > 0:
                scaled_font.setPixelSize(max(1, round(state['font'].pixelSize() * self.scale)))
            else:
                scaled_font.setPointSizeF(state['font'].pointSizeF() * self.scale)
            if widget.font() != scaled_font:
                widget.setFont(scaled_font)
        popup = widget.window()
        menu_view = isinstance(popup, RoundMenu) and widget is getattr(popup, 'view', None)
        # RoundMenu sizes its view from menu items, the screen and its already
        # scaled anchor. Re-scaling those constraints clips its animated mask.
        if (not widget.isWindow() and not menu_view and not widget.property('studioManagedGeometry')
                and state['applied_scale'] != self.scale):
            minimum = state['minimum']
            maximum = state['maximum']
            scaled_minimum = QSize(round(minimum.width() * self.scale), round(minimum.height() * self.scale))
            scaled_maximum = QSize(*[16777215 if value == 16777215 else round(value * self.scale)
                                    for value in (maximum.width(), maximum.height())])
            if widget.minimumSize() != scaled_minimum:
                widget.setMinimumSize(scaled_minimum)
            if widget.maximumSize() != scaled_maximum:
                widget.setMaximumSize(scaled_maximum)
        if 'icon' in state and state['applied_scale'] != self.scale:
            icon = state['icon']
            # QAbstractButton may use QWIDGETSIZE_MAX as its default icon size.
            # Keep Qt's unbounded sentinel intact instead of overflowing QSize.
            icon_size = QSize(*[
                value if value < 0 or value >= 16777215 else round(value * self.scale)
                for value in (icon.width(), icon.height())
            ])
            if widget.iconSize() != icon_size:
                widget.setIconSize(icon_size)
        if 'section_size' in state and state['applied_scale'] != self.scale:
            widget.setDefaultSectionSize(round(state['section_size'] * self.scale))
        if 'radius' in state and state['applied_scale'] != self.scale:
            widget.setBorderRadius(*[round(value * self.scale) for value in state['radius']])
        effect = widget.graphicsEffect()
        if effect is not None and state['applied_scale'] != self.scale:
            effect.updateBoundingRect()
        state['applied_scale'] = self.scale
        font = widget.font()
        state['last_font_size'] = (font.pixelSize(), font.pointSizeF())
        widget.updateGeometry()
        widget.update()

    def _refresh_layout(self, layout):
        parent = layout.parentWidget() if hasattr(layout, 'parentWidget') else None
        if parent is not None and _managed_scale(parent):
            return
        state = self.layouts.get(layout)
        if state is None:
            margins = layout.contentsMargins()
            # Layouts built from logical (100%) values, e.g. _base_px cards.
            scale = 1.0 if layout.property('logicalBaseline') else (self.scale or 1.0)
            state = dict(margins=tuple(round(value / scale) for value in (
                             margins.left(), margins.top(), margins.right(), margins.bottom())),
                         spacing=round(layout.spacing() / scale) if layout.spacing() >= 0 else layout.spacing(),
                         spacers=[])
            if isinstance(layout, QGridLayout):
                horizontal, vertical = layout.horizontalSpacing(), layout.verticalSpacing()
                state['grid_spacing'] = tuple(
                    round(value / scale) if value >= 0 else value for value in (horizontal, vertical))
            self.layouts[layout] = state
        current_spacers = {layout.itemAt(index).spacerItem() for index in range(layout.count())}
        state['spacers'] = [entry for entry in state['spacers'] if entry[0] in current_spacers]
        if isinstance(layout, QBoxLayout):
            known_spacers = {entry[0] for entry in state['spacers']}
            for spacer in current_spacers - known_spacers - {None}:
                size = spacer.sizeHint()
                policy = spacer.sizePolicy()
                baseline = QSize(round(size.width() / self.scale), round(size.height() / self.scale))
                state['spacers'].append((spacer, baseline, policy.horizontalPolicy(), policy.verticalPolicy()))
        scaled_margins = tuple(round(value * self.scale) for value in state['margins'])
        margins = layout.contentsMargins()
        if not layout.property('studioManagedMargins') and scaled_margins != (margins.left(), margins.top(), margins.right(), margins.bottom()):
            layout.setContentsMargins(*scaled_margins)
        if state['spacing'] >= 0 and layout.spacing() != round(state['spacing'] * self.scale):
            layout.setSpacing(round(state['spacing'] * self.scale))
        if 'grid_spacing' in state:
            horizontal, vertical = state['grid_spacing']
            if horizontal >= 0 and layout.horizontalSpacing() != round(horizontal * self.scale):
                layout.setHorizontalSpacing(round(horizontal * self.scale))
            if vertical >= 0 and layout.verticalSpacing() != round(vertical * self.scale):
                layout.setVerticalSpacing(round(vertical * self.scale))
        for spacer, size, horizontal, vertical in state['spacers']:
            if spacer in current_spacers and _alive(spacer):
                scaled_size = QSize(round(size.width() * self.scale), round(size.height() * self.scale))
                if spacer.sizeHint() != scaled_size:
                    spacer.changeSize(scaled_size.width(), scaled_size.height(), horizontal, vertical)
                    layout.invalidate()

    def _refresh_pending(self):
        self.timer.stop()
        if self.disposed or self.applying:
            return
        pending = list(self.pending)
        self.pending.clear()
        self.applying = True
        try:
            layouts = set()
            for widget in pending:
                if _scalable(widget) and not _managed_scale(widget):
                    self._refresh_widget(widget)
                    layouts.update(widget.findChildren(QLayout))
            for layout in layouts:
                if _alive(layout) and not _managed_scale(layout.parentWidget() if hasattr(layout, 'parentWidget') else None):
                    self._refresh_layout(layout)
        finally:
            self.applying = False

    def apply(self, scale):
        if self.disposed:
            return
        self.timer.stop()
        self.pending.clear()
        self.applying = True
        old_scale = self.scale
        roots = [root for root in self.app.topLevelWidgets() if _scalable(root)]
        frozen = [(root, root.updatesEnabled()) for root in roots if root.isVisible()]
        try:
            for root, _enabled in frozen:
                root.setUpdatesEnabled(False)
            widgets = [widget for widget in self.app.allWidgets() if _scalable(widget)]
            for widget in widgets:
                if _alive(widget) and widget not in self.widgets:
                    self._capture(widget)
            # New layouts and spacers use the current px() scale when created.
            # Capture their baselines before switching to the next scale.
            layouts = {layout for root in roots for layout in root.findChildren(QLayout)}
            for layout in layouts:
                if _alive(layout):
                    self._refresh_layout(layout)
            self.scale = scale
            tokens.set_interface_scale(scale)
            font = QFont(self.base_font)
            font.setPointSizeF(self.base_font.pointSizeF() * scale)
            if self.app.font() != font:
                self.app.setFont(font)
            for widget in widgets:
                if _alive(widget):
                    self._refresh_widget(widget)
            layouts = {layout for root in self.app.topLevelWidgets() if _scalable(root)
                       for layout in root.findChildren(QLayout)}
            for layout in layouts:
                if _alive(layout):
                    self._refresh_layout(layout)
            for widget in widgets:
                refresh = getattr(widget, 'refresh_interface_scale', None)
                if _alive(widget) and callable(refresh):
                    refresh()
            for root in roots:
                committed = getattr(root, 'on_interface_scale_committed', None)
                if _alive(root) and callable(committed):
                    committed(old_scale, scale)
            for layout in layouts:
                if _alive(layout):
                    layout.invalidate()
                    layout.activate()
        finally:
            self.applying = False
            for root, enabled in frozen:
                if _alive(root):
                    root.setUpdatesEnabled(enabled)
                    if enabled:
                        root.update()

    def dispose(self):
        if self.disposed:
            return
        self.app.removeEventFilter(self)
        self.apply(1.0)
        self.disposed = True
        self.timer.stop()
        self.pending.clear()
        self.widgets.clear()
        self.layouts.clear()
        if getattr(self.app, '_interface_scaler', None) is self:
            del self.app._interface_scaler
        self.deleteLater()


def apply_interface_scale(app, screen, ui_scale='auto', *, extra_scale=None):
    screen = screen or app.primaryScreen()
    factors = interface_factors(screen, ui_scale)
    if extra_scale is not None:
        try:
            extra_scale = float(extra_scale)
        except (TypeError, ValueError):
            extra_scale = factors['z']
        if math.isfinite(extra_scale):
            factors['z'] = _clamp(extra_scale, AUTO_MIN_WINDOW_SCALE, 2.0)
            factors['total'] = factors['dpi'] * factors['z']
    scaler = getattr(app, '_interface_scaler', None)
    if not _alive(scaler) or scaler.disposed:
        scaler = InterfaceScaler(app)
        app._interface_scaler = scaler
    scaler.apply(factors['z'])
    return factors
