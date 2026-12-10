"""v3.8.11 共用视觉件（spec-v3811-visual §6）。

给页面工程师的四件基础设施，避免 21 处重复手写样式：

* :func:`make_badge`            —— 统一徽章（20 高 / 8 padding / micro / radius 4）
* :func:`apply_selected`        —— 卡片选中态「加一层」，绝不改子按钮的可见性/数量
* :func:`apply_selected_row`    —— 行选中态：浅底 + 左侧 2px 主色条（D2）
* :class:`OverlayActionButton`  —— 24×24 悬浮图标按钮（alpha 0.55 → 1.0 / 120ms）
* :class:`FocusSourceFilter`    —— 应用级焦点来源过滤器（键盘环 / 鼠标中性边框）

度量一律从 ``ui.tokens.METRICS``（已随 set_interface_scale 经 px() 缩放）与
``ui.tokens.RADIUS`` / ``FONT`` / ``MOTION`` 读取；颜色一律从 ``ui.materials.palette()``
即 ``ui.palettes.THEMES`` 读取，本文件不含任何硬编码色值。

典型用法::

    from ui.components.ui_visual_common import (
        make_badge, apply_selected, OverlayActionButton, FocusSourceFilter,
    )

    badge = make_badge('success', '已完成')          # kind ∈ success/warning/error
    apply_selected(card, True)                      # 选中卡片，按钮集合不受影响
    close = OverlayActionButton(FIF.DELETE, parent=thumb)  # 命中区仅 24×24
    focus_filter = FocusSourceFilter()              # 生命周期随页面/应用持有
"""
from __future__ import annotations

import weakref

from PyQt5.QtCore import (QEasingCurve, QEvent, QObject, QSize, Qt, QTimer,
                          QVariantAnimation)
from PyQt5.QtGui import QColor, QIcon
from PyQt5.QtWidgets import QApplication, QLabel, QSizePolicy, QToolButton, QWidget

from .. import materials, tokens

_BADGE_KINDS = ('success', 'warning', 'error')
_MARKER = '/* v3811:generated */'


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------
def _css_color(value) -> str:
    """palette 里的 HEX 原样返回，rgba 元组交给 materials.rgba()。"""
    if isinstance(value, str):
        return value
    return materials.rgba(value)


def _blend_color(first, second, ratio: float) -> str:
    """按 ratio 在两个 palette 颜色间插值（用于 overlay 的 120ms 过渡）。"""
    left = QColor(first) if isinstance(first, str) else QColor(*first)
    right = QColor(second) if isinstance(second, str) else QColor(*second)
    ratio = max(0.0, min(1.0, float(ratio)))
    channels = (
        round(left.red() + (right.red() - left.red()) * ratio),
        round(left.green() + (right.green() - left.green()) * ratio),
        round(left.blue() + (right.blue() - left.blue()) * ratio),
        round(left.alpha() + (right.alpha() - left.alpha()) * ratio),
    )
    return 'rgba(%d,%d,%d,%d)' % channels


def _event_property_name(event) -> str:
    """QDynamicPropertyChangeEvent 的属性名（QByteArray → str）。"""
    name = event.propertyName()
    return name.data().decode() if hasattr(name, 'data') else str(name)


def _target_name(widget: QWidget) -> str:
    """取得 QSS 局部选择器用的 objectName（空名字才补一个稳定名）。"""
    name = widget.objectName()
    if not name:
        name = 'v3811Visual%d' % id(widget)
        widget.setObjectName(name)
    return name


def _visual_state(widget: QWidget) -> dict:
    """读取控件的样式状态；首次使用时以当前 stylesheet 为基准。"""
    state = widget.property('_v3811VisualState')
    if not isinstance(state, dict):
        state = {'base': widget.styleSheet(), 'selected': False,
                 'focus': '', 'bar': False}
        widget.setProperty('_v3811VisualState', state)
    return state


def _restyle(widget: QWidget) -> None:
    """按「基准样式 + 选中层 + 焦点层」重排 stylesheet。"""
    state = _visual_state(widget)
    current = widget.styleSheet()
    if _MARKER not in current:
        # 宿主在外部刷新过 stylesheet：把它当作新的基准，避免互相覆盖。
        state['base'] = current
        widget.setProperty('_v3811VisualState', state)
    palette = materials.palette()
    name = _target_name(widget)
    rules = [state['base'], _MARKER]
    if state['selected']:
        background = _css_color(palette['surface_selected'])
        if state.get('bar'):
            # D2 行选中：只叠浅底，2px 主色条由独立子控件绘制（见 apply_selected_row）。
            rules.append('#%s { background:%s; }' % (name, background))
        else:
            # B1/I4 卡选中：1px accent 描边，不改任何子按钮。
            rules.append(
                '#%s { background:%s; border:1px solid %s; }'
                % (name, background, palette['accent']))
    focus = state.get('focus') or ''
    if focus in ('keyboard', 'mouse'):
        width = (tokens.METRICS['FOCUS_RING_W'] if focus == 'keyboard'
                 else tokens.METRICS['FOCUS_MOUSE_BORDER_W'])
        color = (palette['focus_keyboard'] if focus == 'keyboard'
                 else _css_color(palette['focus_neutral']))
        rules.append('#%s { border:%dpx solid %s; }' % (name, width, color))
    widget.setStyleSheet('\n'.join(rules))


# ---------------------------------------------------------------------------
# 1) 徽章
# ---------------------------------------------------------------------------
class _BadgeLabel(QLabel):
    """make_badge() 返回的 QLabel 子类；主题切换时自动重刷配色。"""

    def __init__(self, kind: str, text: str, parent=None):
        super().__init__(str(text), parent)
        self._kind = kind
        self.setObjectName('v3811Badge')
        self.setProperty('badgeKind', kind)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setFixedHeight(tokens.METRICS['BADGE_H'])
        font = self.font()
        font.setPixelSize(tokens.FONT['micro'])
        self.setFont(font)
        self.refresh_colors()
        materials.register_theme_callback(self.refresh_colors)

    def refresh_interface_scale(self) -> None:
        """界面缩放总线回调：高度/字号随 tokens 同步。"""
        self.setFixedHeight(tokens.METRICS['BADGE_H'])
        font = self.font()
        font.setPixelSize(tokens.FONT['micro'])
        self.setFont(font)
        self.refresh_colors()

    def refresh_colors(self) -> None:
        palette = materials.palette()
        bg = palette['badge_%s_bg' % self._kind]
        fg = palette['badge_%s_fg' % self._kind]
        self.setStyleSheet(
            '#v3811Badge { background:%s; color:%s; border-radius:%dpx; '
            'padding:%dpx %dpx; font-size:%dpx; font-weight:600; }'
            % (_css_color(bg), fg, tokens.RADIUS['badge'],
               tokens.METRICS['BADGE_PAD_Y'], tokens.METRICS['BADGE_PAD_X'],
               tokens.FONT['micro']))
        self.adjustSize()


def make_badge(kind: str, text: str, parent=None) -> QLabel:
    """创建统一徽章。

    参数:
        kind: ``success`` / ``warning`` / ``error``，决定 palette 中的
            ``badge_{kind}_bg`` 与 ``badge_{kind}_fg``；其它值抛 ValueError。
        text: 徽章文字（不截断，宽度由 sizeHint 决定）。
        parent: 可选父控件。

    返回 QLabel 子类实例，带 ``badgeKind`` 动态属性、固定高 BADGE_H(20)、
    FONT.micro(11)、RADIUS.badge(4)、左右 padding BADGE_PAD_X(8)。
    """
    if kind not in _BADGE_KINDS:
        raise ValueError('badge kind must be one of %s, got %r' % (_BADGE_KINDS, kind))
    return _BadgeLabel(kind, text, parent)


# ---------------------------------------------------------------------------
# 2) 选中态
# ---------------------------------------------------------------------------
def apply_selected(widget: QWidget, on: bool) -> QWidget:
    """给卡片/行叠加选中层：surface_selected 浅底 + 1px accent 描边。

    只改 ``widget`` 自身的 stylesheet 与 ``selected`` / ``v3811Selected``
    动态属性；**不遍历、不 hide、不 disable 任何子控件**，因此选中前后
    (下载/复制/删除) 按钮集合、enabled、rect 全部恒定（B1/I4）。

    宿主若自行刷新了 stylesheet，再次调用本函数会把新 stylesheet 记为基准；
    主题切换后可在宿主的 ``refresh_colors()`` 里调用
    ``apply_selected(widget, widget.property('selected'))`` 重刷配色。
    """
    state = _visual_state(widget)
    state['selected'] = bool(on)
    state['bar'] = False  # B1/I4 固定 1px 描边，不继承行选中条
    widget.setProperty('_v3811VisualState', state)
    widget.setProperty('selected', bool(on))
    widget.setProperty('v3811Selected', bool(on))
    _restyle(widget)
    return widget


class _SelectionBar(QWidget):
    """D2 选中行左侧主色条：x=宿主左缘，宽 SELECT_BAR_W，高=宿主高。

    独立子控件而非 QSS border，是为了让「左条宽实测 2px」能直接读 rect；
    透明于鼠标事件，不抢占行内按钮的点击。
    """

    def __init__(self, host: QWidget):
        super().__init__(host)
        self._host_ref = weakref.ref(host)
        self.setObjectName('v3811SelectionBar')
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setProperty('selectionBar', True)
        self.refresh_colors()
        host.installEventFilter(self)
        materials.register_theme_callback(self.refresh_colors)

    def eventFilter(self, obj, event):  # noqa: D102 - Qt 事件过滤器
        host = self._host_ref()
        if (host is not None and obj is host
                and event.type() in (QEvent.Resize, QEvent.Show, QEvent.Move)):
            self._sync_geometry()
        return super().eventFilter(obj, event)

    def _sync_geometry(self) -> None:
        host = self._host_ref()
        if host is None:
            return
        width = tokens.METRICS['SELECT_BAR_W']
        self.setGeometry(0, 0, width, host.height())
        self.setProperty('selectionBarWidth', width)

    def refresh_colors(self) -> None:
        host = self._host_ref()
        if host is None:
            return
        self.setStyleSheet(
            '#v3811SelectionBar { background:%s; border:0; }'
            % materials.palette()['accent'])
        self._sync_geometry()
        state = _visual_state(host)
        if state.get('bar') and state.get('selected'):
            _restyle(host)  # 主题切换时同步重刷宿主浅底


def apply_selected_row(widget: QWidget, on: bool) -> QWidget:
    """给电商任务行叠加 D2 选中态：surface_selected 浅底 + 左侧 2px 主色条。

    与 :func:`apply_selected` 的区别：本函数用独立子控件绘制左条，宿主
    stylesheet 只叠浅底（无 1px 描边），方便「左条宽实测 2px」直接读 rect。

    断言契约::

        apply_selected_row(row, True)
        row.property('selected') is True
        row.property('selectionBarWidth') == tokens.METRICS['SELECT_BAR_W']
        bar = row.property('selectionBar')   # 也可 row.findChild(QWidget, 'v3811SelectionBar')
        bar.rect().width() == tokens.METRICS['SELECT_BAR_W']
        bar.rect().height() == row.height()
        bar.x() == 0                          # 宿主左缘

    左条宽度取自 ``tokens.METRICS['SELECT_BAR_W']``（已是缩放后的 px，
    不要再套 ``px()``）；颜色取自 palette 的 accent / surface_selected，
    无硬编码色值。左条透明于鼠标事件，行内按钮集合/.enabled/rect 均不变。
    """
    state = _visual_state(widget)
    state['selected'] = bool(on)
    state['bar'] = bool(on)
    widget.setProperty('_v3811VisualState', state)
    widget.setProperty('selected', bool(on))
    widget.setProperty('v3811Selected', bool(on))
    width = tokens.METRICS['SELECT_BAR_W']
    widget.setProperty('selectionBarWidth', width if on else 0)

    bar = widget.findChild(_SelectionBar, 'v3811SelectionBar')
    if bar is None:
        bar = _SelectionBar(widget)
        widget.setProperty('selectionBar', bar)
    bar.setVisible(bool(on))
    bar._sync_geometry()
    if on:
        bar.raise_()
    _restyle(widget)
    return widget


# ---------------------------------------------------------------------------
# 3) overlay 图标按钮
# ---------------------------------------------------------------------------
class OverlayActionButton(QToolButton):
    """缩略图右上角动作按钮：固定 OVERLAY_BTN(24)×24，命中区仅按钮自身。

    * 默认 ``overlayAlpha == 0.55``；hover 或键盘焦点时 ``== 1.0``；
    * 视觉过渡走 QVariantAnimation，时长 ``MOTION.fast``(120ms)，
      ``transitionMs`` 动态属性供代码契约断言；
    * ``focusSource`` 由 :class:`FocusSourceFilter` 写入（keyboard/mouse），
      本按钮也会在属性变化时同步 alpha；
    * ``refresh_colors()`` 已注册 materials 主题回调，明暗切换自动跟随。

    参数:
        icon: QIcon 或 qfluentwidgets.FluentIcon（如 ``FIF.DELETE``）；可为空。
        parent: 父控件（通常是缩略图外层 frame，不是图像本身）。
        accessibleName: 读屏名称，建议含对象定位如「删除第 3 张图片」。
    """

    def __init__(self, icon=None, parent=None, accessibleName: str = ''):
        super().__init__(parent)
        size = tokens.METRICS['OVERLAY_BTN']
        self.setObjectName('v3811OverlayButton')
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolButtonStyle(Qt.ToolButtonIconOnly)
        if icon is not None:
            self.setIcon(icon if isinstance(icon, QIcon) else icon.icon())
        self.setIconSize(QSize(max(1, size - 8), max(1, size - 8)))
        if accessibleName:
            self.setAccessibleName(accessibleName)

        self._hovered = False
        self._alpha = 0.55
        self._visual_alpha = 0.55
        self.setProperty('overlayAlpha', self._alpha)
        self.setProperty('focusSource', 'mouse')
        self.setProperty('transitionMs', tokens.MOTION['fast'])

        self._animation = QVariantAnimation(self)
        self._animation.setDuration(tokens.MOTION['fast'])
        self._animation.setEasingCurve(QEasingCurve.OutQuad)
        self._animation.valueChanged.connect(self._set_visual_alpha)

        self.setAttribute(Qt.WA_Hover, True)
        self.setMouseTracking(True)
        self.installEventFilter(self)
        self.refresh_colors()
        materials.register_theme_callback(self.refresh_colors)

    # -- 对外只读的状态 -------------------------------------------------
    def overlayAlpha(self) -> float:
        """当前目标 alpha（0.55 默认 / 1.0 hover 或键盘焦点）。"""
        return self._alpha

    def focusSource(self) -> str:
        """最近一次焦点来源：keyboard / mouse。"""
        return str(self.property('focusSource') or 'mouse')

    # -- 视觉 -----------------------------------------------------------
    def refresh_interface_scale(self) -> None:
        """界面缩放总线回调：24×24 命中区与图标尺寸随 tokens 同步。"""
        size = tokens.METRICS['OVERLAY_BTN']
        self.setFixedSize(size, size)
        self.setIconSize(QSize(max(1, size - 8), max(1, size - 8)))
        self.refresh_colors()

    def refresh_colors(self) -> None:
        palette = materials.palette()
        base = palette['overlay_button_bg']
        hover = palette['overlay_button_bg_hover']
        ratio = ((self._visual_alpha - 0.55) / 0.45) if self._alpha >= 0.55 else 0.0
        bg = _blend_color(base, hover, ratio)
        fg = _blend_color(palette['overlay_button_fg'],
                          palette['overlay_button_fg_hover'], ratio)
        self.setStyleSheet(
            '#v3811OverlayButton { background:%s; color:%s; border:0; '
            'border-radius:%dpx; }' % (bg, fg, tokens.RADIUS['control']))

    def _set_visual_alpha(self, value) -> None:
        self._visual_alpha = float(value)
        self.refresh_colors()

    def _sync_alpha(self) -> None:
        keyboard_focus = self.hasFocus() and self.focusSource() == 'keyboard'
        target = 1.0 if (self._hovered or keyboard_focus) else 0.55
        if target != self._alpha:
            self._alpha = target
            self.setProperty('overlayAlpha', target)
        animation = self._animation
        if animation.state() == QVariantAnimation.Running:
            animation.stop()
        animation.setStartValue(self._visual_alpha)
        animation.setEndValue(target)
        animation.start()

    def eventFilter(self, obj, event):  # noqa: D102 - Qt 事件过滤器
        if obj is self:
            kind = event.type()
            if kind == QEvent.Enter:
                self._hovered = True
                self._sync_alpha()
            elif kind == QEvent.Leave:
                self._hovered = False
                self._sync_alpha()
            elif kind in (QEvent.FocusIn, QEvent.FocusOut):
                self._sync_alpha()
            elif kind == QEvent.DynamicPropertyChange:
                if _event_property_name(event) == 'focusSource':
                    self._sync_alpha()
        return super().eventFilter(obj, event)


# ---------------------------------------------------------------------------
# 5) 焦点来源过滤器
# ---------------------------------------------------------------------------
class FocusSourceFilter(QObject):
    """应用级事件过滤器：区分键盘 / 鼠标焦点来源（H1）。

    监听 ``MouseButtonPress`` / ``MouseButtonDblClick`` 与 ``FocusIn`` /
    ``FocusAboutToChange``：

    * 鼠标按下置 ``app.lastFocusSource='mouse'``，并用 0ms 定时器复位，
      避免长按/拖曳把后续键盘焦点误判为鼠标；
    * 获得焦点时给目标控件写 ``focusSource``（keyboard/mouse）并重绘：
      keyboard = 2px 主色环（focus_keyboard），mouse = 1px 中性边框
      （focus_neutral，样式表不含主色）；失焦写 ``none`` 清环；
    * 外部代码（如页面自己的兜底过滤器）改写 ``focusSource`` 时会收到
      DynamicPropertyChange，本过滤器同步重刷 QSS，保证属性与视觉同源；
    * 本过滤器只返回 False，不拦截任何事件。

    典型用法（在 MainWindow 初始化时创建一次并持有引用）::

        self.focus_source_filter = FocusSourceFilter(self)
    """

    def __init__(self, app=None, parent=None):
        super().__init__(parent)
        self._app = None
        self._mouse_press_active = False
        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(self._clear_mouse_press)
        self.install(app)

    def install(self, app=None):
        """把过滤器装到 QApplication 上（默认取 QApplication.instance()）。"""
        app = app or QApplication.instance()
        if app is None or app is self._app:
            return self._app
        if self._app is not None:
            self._app.removeEventFilter(self)
        self._app = app
        app.setProperty('lastFocusSource', 'keyboard')
        app.installEventFilter(self)
        return app

    def uninstall(self) -> None:
        """从 QApplication 上摘除过滤器（测试隔离用）。"""
        if self._app is not None:
            self._app.removeEventFilter(self)
            self._app = None

    def _clear_mouse_press(self) -> None:
        self._mouse_press_active = False

    def _apply_source(self, widget: QWidget, source: str) -> None:
        normalized = source if source in ('keyboard', 'mouse') else ''
        state = _visual_state(widget)
        if (state.get('focus') == normalized
                and str(widget.property('focusSource') or '') == source):
            return  # 属性与视觉已同源，避免 DynamicPropertyChange 递归
        # 先写状态再写属性：属性变更会同步发 DynamicPropertyChange，
        # 此时状态必须已是新值，否则会被自己的过滤器当成外部改动重入。
        state['focus'] = normalized
        widget.setProperty('_v3811VisualState', state)
        widget.setProperty('focusSource', source)
        if self._app is not None and source in ('keyboard', 'mouse'):
            self._app.setProperty('lastFocusSource', source)
        _restyle(widget)
        widget.style().polish(widget)
        widget.update()

    def eventFilter(self, obj, event):  # noqa: D102 - Qt 事件过滤器
        kind = event.type()
        if kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            self._mouse_press_active = True
            if self._app is not None:
                self._app.setProperty('lastFocusSource', 'mouse')
            self._reset_timer.start(0)
        elif kind == QEvent.FocusIn and isinstance(obj, QWidget):
            self._apply_source(
                obj, 'mouse' if self._mouse_press_active else 'keyboard')
        elif kind == QEvent.FocusAboutToChange and isinstance(obj, QWidget):
            if obj.property('focusSource') == 'keyboard':
                self._apply_source(obj, 'none')
        elif (kind == QEvent.DynamicPropertyChange and isinstance(obj, QWidget)
              and _event_property_name(event) == 'focusSource'):
            # 外部过滤器/页面代码纠正焦点来源（如 popup 关闭后改回 mouse）时，
            # 同步重刷 QSS，避免属性是 mouse 但残留 2px 主色环。
            source = str(obj.property('focusSource') or '')
            if source not in ('keyboard', 'mouse'):
                source = 'none'
            state = _visual_state(obj)
            normalized = source if source in ('keyboard', 'mouse') else ''
            if state.get('focus') != normalized:
                self._apply_source(obj, source)
        return False


__all__ = [
    'make_badge', 'apply_selected', 'apply_selected_row',
    'OverlayActionButton', 'FocusSourceFilter',
]
