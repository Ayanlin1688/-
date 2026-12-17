"""整壳内容宿主：承载 QStackedWidget 页面栈 + 页面外框 + 悬浮玻璃操作条。

不替换既有 stackedWidget（8 个页面实例与 core 信号绑定其上），
只提供包裹层与统一的卡片/悬浮岛视觉，供 MainWindow 采用。

E2 扩展（不改 R1/E1 既有接口）：
- EP12-01 ``SlidingIndicator`` 复用到操作按钮组与分段容器；
- EP12-04 中央主按钮纵向展开 ≤3 个已有操作，Esc / 外部点击收回；
- EP12-05 监听页面滚动条，累计下滑 ≥24px 收缩到 40px 紧凑态。
"""
from __future__ import annotations

from PyQt5.QtCore import (
    Qt, QRect, QRectF, QPoint, QSize, QEvent, QTimer, QPropertyAnimation,
    QEasingCurve, pyqtProperty, pyqtSignal,
)
from PyQt5 import sip
from PyQt5.QtGui import QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (
    QWidget, QFrame, QVBoxLayout, QHBoxLayout, QSizePolicy, QAbstractButton,
    QToolButton, QScrollArea, QGraphicsOpacityEffect, QApplication,
)

from .. import materials
from ..components.glass_surface import (
    GlassActionBar, GlassSurface, ShellFloatingMainButton, SlidingIndicator,
)
from ..motion import reduced_motion
from ..tokens import px
from .tokens import (
    SHELL_SPACE, SHELL_RADIUS, SHELL_WIDTH, SHELL_HEIGHT, SHELL_MOTION, HIT_MIN,
)


def _alive(widget):
    """QObject 包装器是否仍指向存活的 C++ 对象（延迟回调里防 RuntimeError）。"""
    if widget is None:
        return False
    try:
        return not sip.isdeleted(widget)
    except (RuntimeError, ReferenceError, TypeError):
        return False


def _queue_call(owner, callback):
    """0ms 延迟调用，触发前确认 owner 未被销毁（窗口关闭时的排队回调）。"""
    QTimer.singleShot(0, lambda: callback() if _alive(owner) else None)


def _resolve_index(value, items):
    """把 index / key / widget 统一解析为 ``items`` 中的下标。"""
    if isinstance(value, int) and not isinstance(value, bool):
        return value if 0 <= value < len(items) else -1
    for index, item in enumerate(items):
        if not _alive(item):
            continue
        if value is item:
            return index
        try:
            candidates = (
                getattr(item, '_key', None), item.objectName(), item.text(),
                item.accessibleName(), item.toolTip(),
            )
        except RuntimeError:
            continue
        if value in candidates:
            return index
    return -1


class ShellSegmentedControl(QFrame):
    """EP12-01：分段控件与侧栏共用 ``SlidingIndicator``（不是第二套动画）。"""

    segmentSelected = pyqtSignal(int)

    def __init__(self, segments=None, parent=None):
        super().__init__(parent)
        self.setObjectName('shellActionSegments')
        self.setAttribute(Qt.WA_StyledBackground, False)
        self._buttons = []
        self._current = -1
        self._indicator = SlidingIndicator(self, duration=SHELL_MOTION['indicator'])
        self._indicator.setObjectName('shellSegmentIndicator')
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(SHELL_SPACE['xxs']))
        if segments:
            self.set_segments(segments, emit=False)

    def set_segments(self, segments, emit=True):
        lay = self.layout()
        while lay.count():
            item = lay.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        self._buttons = []
        for index, spec in enumerate(segments or []):
            key, text = (spec, spec) if isinstance(spec, str) else tuple(spec[:2])
            button = QToolButton(self)
            button._key = key
            button.setObjectName('shellSegment_' + str(key))
            button.setText(text)
            button.setAccessibleName(text)
            button.setToolTip(text)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setMinimumHeight(px(HIT_MIN))
            button.setMinimumWidth(px(44))
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, i=index: self.set_current(i))
            self._buttons.append(button)
            lay.addWidget(button)
        if self._buttons:
            self.set_current(0, animate=False, emit=emit)
        else:
            self._current = -1
            self._indicator.hide()

    def set_current(self, index_or_key, animate=True, emit=True):
        index = _resolve_index(index_or_key, self._buttons)
        if index < 0:
            return False
        self._current = index
        for i, button in enumerate(self._buttons):
            button.setChecked(i == index)
        self._sync_indicator(animate=animate)
        if emit:
            self.segmentSelected.emit(index)
        return True

    def current(self):
        return self._current

    def _sync_indicator(self, animate=True):
        if not _alive(self) or not _alive(self._indicator):
            return
        if self._current < 0 or self._current >= len(self._buttons):
            self._indicator.hide()
            return
        button = self._buttons[self._current]
        if not _alive(button):
            self._indicator.hide()
            return
        self._indicator.move_to(QRect(button.geometry()), animate=animate)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        _queue_call(self, lambda: self._sync_indicator(animate=False))


class ShellFloatingQuickMenu(QFrame):
    """EP12-04：锚定主按钮上方的纵向快捷操作浮层（Qt.Popup）。"""

    itemTriggered = pyqtSignal(int)

    def __init__(self, sources, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setObjectName('shellFloatingQuickMenu')
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedWidth(px(168))
        self._anchor = None
        self._items = []
        self._effects = []
        self._anims = []
        self._geom_anims = []
        self._final_geometries = []
        self._timers = []
        self._stagger_ms = SHELL_MOTION['stagger']
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']),
                               px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']))
        lay.setSpacing(px(SHELL_SPACE['xxs']))
        for index, source in enumerate(list(sources)[:3]):
            item = QToolButton(self)
            item.setObjectName('shellQuickItem_' + (source.objectName() or str(index)))
            item.setText(source.text() or source.toolTip() or source.accessibleName())
            item.setToolTip(source.toolTip() or source.text())
            item.setIcon(source.icon())
            item.setIconSize(QSize(px(20), px(20)))
            item.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if not source.icon().isNull()
                                    else Qt.ToolButtonTextOnly)
            item.setMinimumHeight(px(HIT_MIN))
            item.setCursor(Qt.PointingHandCursor)
            item.clicked.connect(lambda _checked=False, i=index, s=source: self._trigger(i, s))
            effect = QGraphicsOpacityEffect(item)
            item.setGraphicsEffect(effect)
            anim = QPropertyAnimation(effect, b'opacity', self)
            anim.setDuration(SHELL_MOTION['hover'])
            anim.setEasingCurve(QEasingCurve.OutCubic)
            geom = QPropertyAnimation(item, b'geometry', self)
            geom.setDuration(SHELL_MOTION['hover'])
            geom.setEasingCurve(QEasingCurve.OutCubic)
            self._items.append(item)
            self._effects.append(effect)
            self._anims.append(anim)
            self._geom_anims.append(geom)
            self._final_geometries.append(QRect())
            lay.addWidget(item)

    def _later(self, delay, callback):
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(callback)
        timer.start(max(0, delay))
        self._timers.append(timer)

    def _clear_timers(self):
        for timer in self._timers:
            timer.stop()
        self._timers = []

    def _trigger(self, index, source):
        # 复用原按钮的 clicked 信号链，不造空操作。
        source.click()
        self.itemTriggered.emit(index)
        self.collapse(immediate=True)

    def show_above(self, anchor):
        self._anchor = anchor
        pos = anchor.mapToGlobal(QPoint(anchor.width() // 2, 0))
        screen = QApplication.desktop().screenGeometry(anchor)
        x = max(screen.left(), min(pos.x() - self.width() // 2,
                                   screen.right() - self.width()))
        y = max(screen.top(), pos.y() - self.height() - px(SHELL_SPACE['xs']))
        self.move(x, y)
        self.show()
        self.setFocus()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        _queue_call(self, self._animate_open)

    def _animate_open(self):
        if not self.isVisible():
            return
        self.layout().activate()
        for index, item in enumerate(self._items):
            final = QRect(item.geometry())
            self._final_geometries[index] = final
            if reduced_motion():
                self._effects[index].setOpacity(1.0)
                item.setGeometry(final)
                continue
            item.setGeometry(final.translated(0, px(SHELL_SPACE['xxs'])))
            self._effects[index].setOpacity(0.0)
            delay = index * self._stagger_ms
            anim, geom = self._anims[index], self._geom_anims[index]
            anim.stop(); geom.stop()
            anim.setStartValue(0.0); anim.setEndValue(1.0)
            geom.setStartValue(item.geometry()); geom.setEndValue(final)
            self._later(delay, anim.start)
            self._later(delay, geom.start)

    def collapse(self, immediate=False):
        if not self.isVisible():
            self._detach_filter()
            return
        self._clear_timers()
        if immediate or reduced_motion():
            self._detach_filter()
            self.hide()
            return
        for index, item in enumerate(self._items):
            final = self._final_geometries[index] or QRect(item.geometry())
            anim, geom = self._anims[index], self._geom_anims[index]
            anim.stop(); geom.stop()
            anim.setStartValue(self._effects[index].opacity()); anim.setEndValue(0.0)
            geom.setStartValue(QRect(item.geometry()))
            geom.setEndValue(final.translated(0, px(SHELL_SPACE['xxs'])))
            delay = (len(self._items) - 1 - index) * self._stagger_ms
            self._later(delay, anim.start)
            self._later(delay, geom.start)
        self._later((len(self._items) - 1) * self._stagger_ms + SHELL_MOTION['hover'] + 20,
                    self._finish_collapse)

    def _finish_collapse(self):
        self._detach_filter()
        self.hide()

    def _detach_filter(self):
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress and self.isVisible():
            if obj is not self and not self.isAncestorOf(obj):
                anchor = self._anchor
                if anchor is not None and (obj is anchor or anchor.isAncestorOf(obj)):
                    return False
                self.collapse(immediate=True)
        return False

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.collapse(immediate=True)
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        self.collapse()
        super().focusOutEvent(event)

    def closeEvent(self, event):
        self._clear_timers()
        self._detach_filter()
        super().closeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        rect = self.rect().adjusted(1, 1, -1, -1)
        path.addRoundedRect(rect, px(SHELL_RADIUS['subnav']), px(SHELL_RADIUS['subnav']))
        painter.fillPath(path, materials.surface_fill(1))
        painter.setPen(QPen(materials.surface_border(1, True), max(1, px(1))))
        painter.drawPath(path)


class ShellFusionMask(QFrame):
    """EP11④：岛内主按钮组的连续形状遮罩（分离 → 桥接 → 分离）。

    这是 Qt 二维形状插值，不是物理仿真；只在 ``ShellContentHost.action_bar``
    内实例化，不作用于侧栏导航 / 设置卡片 / 其他玻璃表面。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('shellFusionMask')
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self._buttons = []
        self._amount = 0.0
        self._anim = QPropertyAnimation(self, b'fusionAmount', self)
        self._anim.setDuration(SHELL_MOTION['hover'])
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    @pyqtProperty(float)
    def fusionAmount(self):
        return self._amount

    @fusionAmount.setter
    def fusionAmount(self, value):
        self._amount = max(0.0, min(1.0, float(value)))
        self.update()

    def set_buttons(self, buttons):
        """仅接受岛内按钮：主操作 + 相邻 1-2 个动作按钮。"""
        self._buttons = [button for button in (buttons or []) if button is not None]
        self.update()

    def set_fusion(self, amount, animate=True):
        """0=分离，1=桥接；reduced_motion 下 0ms 到位。"""
        target = max(0.0, min(1.0, float(amount)))
        self._anim.stop()
        if not animate or reduced_motion():
            self.fusionAmount = target
            return
        self._anim.setStartValue(self._amount)
        self._anim.setEndValue(target)
        self._anim.start()

    def _ordered_rects(self):
        rects = []
        for button in self._buttons:
            if not button.isVisible():
                continue
            rect = QRectF(button.geometry())
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            rects.append(rect)
        return sorted(rects, key=lambda rect: rect.center().x())

    def _bridge_between(self, left, right, amount):
        width = max(0.0, right.left() - left.right()) * max(0.0, min(1.0, amount))
        if width <= 0:
            return QRectF()
        inset = min(left.height(), right.height()) * 0.28
        return QRectF(left.right(), left.top() + inset, width,
                      left.height() - inset * 2)

    def _fusion_geometry(self, amount=None):
        """返回 (连续 QPainterPath, 桥接矩形列表)，供绘制与测试观察形状变化。"""
        strength = self._amount if amount is None else max(0.0, min(1.0, float(amount)))
        rects = self._ordered_rects()
        base_radius = px(SHELL_RADIUS['control'])
        radius = max(1.0, base_radius * (1.0 - 0.55 * strength))
        path = QPainterPath()
        for rect in rects:
            path.addRoundedRect(rect, radius, radius)
        bridges = []
        for index in range(len(rects) - 1):
            bridge = self._bridge_between(rects[index], rects[index + 1], strength)
            if not bridge.isEmpty():
                bridges.append(bridge)
                path.addRect(bridge)
        return path.simplified(), bridges

    def paintEvent(self, event):
        if not self._buttons:
            return
        path, _bridges = self._fusion_geometry()
        if path.isEmpty():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        # floating_fill 在 glass=False 时恒 alpha=255；融合形状不改写填充契约。
        painter.fillPath(path, materials.floating_fill(hover=round(2 * self._amount)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update()


class ShellContentHost(QWidget):
    """内容外框：顶部套一个玻璃卡片容器，底部挂独立悬浮岛。"""

    def __init__(self, stacked_widget=None, parent=None):
        super().__init__(parent)
        self.setObjectName('shellContentHost')
        self._stacked_widget = stacked_widget
        root = QVBoxLayout(self)
        root.setContentsMargins(px(SHELL_SPACE['lg']), px(SHELL_SPACE['lg']),
                                px(SHELL_SPACE['lg']), px(SHELL_WIDTH['floating_gap']))
        root.setSpacing(px(SHELL_SPACE['md']))

        self.card = GlassSurface(self, radius=SHELL_RADIUS['card'], elevated=True)
        self.card.setObjectName('shellContentCard')
        self.card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._card_layout = QVBoxLayout(self.card)
        # 内容区内边距用 sm(12) 而非 lg(20)：最小窗口 1000×680 下，20px 会把
        # 表格/列表底部行挤出内层 QScrollArea 视口，使 widgetAt 命中落到玻璃卡
        # 而非行内控件（A3 点击坐标回归）。12px 仍在 8px 栅格内且留足热区。
        self._card_layout.setContentsMargins(px(SHELL_SPACE['sm']), px(SHELL_SPACE['sm']),
                                             px(SHELL_SPACE['sm']), px(SHELL_SPACE['sm']))
        self._card_layout.setSpacing(px(SHELL_SPACE['md']))
        if stacked_widget is not None:
            self._card_layout.addWidget(stacked_widget, 1)

        # W2：内容区头部行（页面标题 + 全局状态占位），嵌在卡片之上、
        # 24px 内容边距内。默认空槽，set_header() 注入真实 ShellTitleBar。
        self._header_slot = QWidget(self)
        self._header_slot.setObjectName('shellHeaderSlot')
        self._header_slot.setFixedHeight(0)
        self._header_layout = QVBoxLayout(self._header_slot)
        self._header_layout.setContentsMargins(0, 0, 0, 0)
        self._header_layout.setSpacing(0)
        root.addWidget(self._header_slot, 0)
        # 头部槽先于卡片入列：标题语义行在卡片之上（G08 单一标题位）。
        root.addWidget(self.card, 1)

        # W3：悬浮玻璃岛默认隐藏且 0 高，set_actions() 有动作才恢复 56px 显示。
        self.action_bar = GlassActionBar(self, radius=SHELL_RADIUS['floating'])
        self.action_bar.setObjectName('shellActionBar')
        self._action_layout = QHBoxLayout(self.action_bar)
        self._action_layout.setContentsMargins(px(SHELL_SPACE['sm']), px(SHELL_SPACE['xs']),
                                               px(SHELL_SPACE['sm']), px(SHELL_SPACE['xs']))
        self._action_layout.setSpacing(px(SHELL_SPACE['sm']))
        self._action_layout.setAlignment(Qt.AlignRight)
        # EP11④：融合遮罩先创建，绘制在按钮之下；严格只属于 action_bar。
        self._fusion_mask = ShellFusionMask(self.action_bar)
        self._fusion_mask.setGeometry(self.action_bar.rect())
        self._fusion_hover = set()
        self._fusion_pressed = False
        # EP12-01：按钮组指示器是绝对定位覆盖层，不进入布局、不接收鼠标事件。
        self._action_indicator = SlidingIndicator(self.action_bar,
                                                   duration=SHELL_MOTION['indicator'])
        self._action_indicator.setObjectName('shellActionIndicator')
        # EP12-04：中央主按钮与快捷浮层（仅在有动作时显示）。
        self.quick_main = ShellFloatingMainButton(self.action_bar)
        self.quick_main.clicked.connect(self.toggle_quick_actions)
        self.quick_main.installEventFilter(self)
        self.action_bar.installEventFilter(self)
        self._quick_menu = None
        self._segments = None
        self._actions = []
        self._action_click_slots = {}
        self._current_action = 0
        self.action_bar.setFixedHeight(0)
        self.action_bar.hide()
        root.addWidget(self.action_bar, 0, Qt.AlignBottom)

        self._compact = False
        self._bar_height = SHELL_HEIGHT['floating_expanded']
        self._height_anim = QPropertyAnimation(self, b'barHeight', self)
        self._height_anim.setDuration(SHELL_MOTION['collapse'])
        self._height_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._scroll_connections = []
        self._scroll_last = {}
        self._scroll_accum = 0
        self.bind_scroll_sources()

    # ---- 既有接口（R1/E1）-------------------------------------------------
    def set_header(self, widget):
        """把标题语义行嵌入卡片之上的头部槽（W2/G08）。"""
        self._header_slot.setFixedHeight(widget.height())
        layout = self._header_layout
        for i in range(layout.count()):
            existing = layout.itemAt(i).widget()
            if existing is not None and existing is not widget:
                existing.setParent(None)
        if layout.count() == 0:
            layout.addWidget(widget, 0)
        else:
            layout.itemAt(0).widget().raise_()
        self._header_slot.setVisible(True)
        self.updateGeometry()

    def set_actions(self, actions):
        """有动作才显示悬浮岛并恢复 56px，无动作保持隐藏 0 高（W3/G09）。"""
        layout = self._action_layout
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is None or widget in (self.quick_main, self._segments):
                continue
            self._disconnect_action(widget)
            widget.setParent(None)
        self._close_quick_actions(immediate=True)
        self._actions = list(actions or [])
        if self._segments is not None:
            layout.addWidget(self._segments)
        for widget in self._actions:
            layout.addWidget(widget)
            self._connect_action(widget)
        layout.insertWidget(layout.count() // 2, self.quick_main)
        self._update_quick_main()
        if self._actions:
            self._apply_bar_height(animate=False)
            self.action_bar.show()
        else:
            self.barHeight = 0
            self._action_indicator.hide()
            self.action_bar.hide()
        _queue_call(self, lambda: self._sync_action_indicator(animate=False))
        self._update_fusion_buttons()
        self.updateGeometry()

    def add_action(self, widget):
        index = self._action_layout.indexOf(self.quick_main)
        if index < 0:
            self._action_layout.addWidget(widget)
        else:
            self._action_layout.insertWidget(index, widget)
        self._actions.append(widget)
        self._connect_action(widget)
        self._update_quick_main()
        if self._action_layout.count() > 0:
            self._apply_bar_height(animate=False)
            self.action_bar.show()
        _queue_call(self, lambda: self._sync_action_indicator(animate=False))
        self._update_fusion_buttons()

    def refresh_theme(self):
        self.card.update()
        self.action_bar.update()
        self._action_indicator.update()
        self._fusion_mask.update()
        if self._segments is not None:
            self._segments._indicator.update()

    # ---- EP12-01：指示器复用 ----------------------------------------------
    def set_current_action(self, index_or_key, animate=True):
        """按 index / key / widget 激活操作，按钮组指示器同步移动。"""
        index = _resolve_index(index_or_key, self._actions)
        if index < 0:
            return False
        self._current_action = index_or_key
        self._sync_action_indicator(animate=animate)
        if self._segments is not None and index < len(self._segments._buttons):
            self._segments.set_current(index, animate=animate, emit=False)
        return True

    def current_action(self):
        return self._current_action

    def current_action_index(self):
        return _resolve_index(self._current_action, self._actions)

    # ---- EP11④：仅岛内主按钮组融合 ---------------------------------------
    def set_fusion(self, amount, animate=True):
        """驱动主按钮组连续遮罩：0=分离，1=桥接；reduced_motion 直接到位。"""
        self._fusion_mask.set_fusion(amount, animate=animate)

    def fusion_amount(self):
        return self._fusion_mask.fusionAmount

    def _update_fusion_buttons(self):
        if not _alive(self) or not _alive(self.action_bar):
            return
        buttons = []
        if self.quick_main is not None and self.quick_main.isVisible():
            buttons.append(self.quick_main)
            center_x = self.quick_main.geometry().center().x()
            others = [widget for widget in self._actions
                      if isinstance(widget, QWidget) and widget.isVisible()]
            others.sort(key=lambda widget: abs(widget.geometry().center().x() - center_x))
            buttons.extend(others[:2])
        self._fusion_mask.setGeometry(self.action_bar.rect())
        self._fusion_mask.set_buttons(buttons)
        self._sync_fusion_target()

    def _sync_fusion_target(self):
        target = 1.0 if self._fusion_hover or self._fusion_pressed else 0.0
        self._fusion_mask.set_fusion(target)

    def set_action_segments(self, segments, on_select=None):
        """在岛内挂 ≥2 段的分段容器；复用同一 ``SlidingIndicator`` 类。"""
        if self._segments is not None:
            self._action_layout.removeWidget(self._segments)
            self._segments.setParent(None)
        control = ShellSegmentedControl(segments, self.action_bar)
        self._segments = control
        self._action_layout.insertWidget(0, control)
        control.segmentSelected.connect(
            lambda index: (on_select(index) if callable(on_select) else None,
                           self.set_current_action(index))
        )
        _queue_call(control, lambda: control._sync_indicator(animate=False))
        self.updateGeometry()
        return control

    def _connect_action(self, widget):
        if not isinstance(widget, QAbstractButton):
            return
        clicked = getattr(widget, 'clicked', None)
        if clicked is None:
            return
        slot = lambda _checked=False, w=widget: self.set_current_action(w, animate=True)
        clicked.connect(slot)
        widget.installEventFilter(self)
        self._action_click_slots[widget] = slot

    def _disconnect_action(self, widget):
        widget.removeEventFilter(self)
        slot = self._action_click_slots.pop(widget, None)
        if slot is None:
            return
        try:
            widget.clicked.disconnect(slot)
        except (TypeError, RuntimeError):
            pass

    def _sync_action_indicator(self, animate=True):
        if not _alive(self) or not _alive(self._action_indicator):
            return
        index = _resolve_index(self._current_action, self._actions)
        if index < 0 or not self._actions or not _alive(self._actions[index]):
            self._action_indicator.hide()
            return
        self._action_indicator.move_to(QRect(self._actions[index].geometry()), animate=animate)

    # ---- EP12-04：主操作纵列展开 ------------------------------------------
    def _quick_sources(self):
        return [widget for widget in self._actions if isinstance(widget, QAbstractButton)][:3]

    def _update_quick_main(self):
        self.quick_main.setVisible(bool(self._actions) and bool(self._quick_sources()))

    def toggle_quick_actions(self):
        if self._quick_menu is not None and self._quick_menu.isVisible():
            self._close_quick_actions(immediate=True)
        else:
            self.open_quick_actions()

    def open_quick_actions(self):
        sources = self._quick_sources()
        if not sources:
            return
        self._close_quick_actions(immediate=True)
        menu = ShellFloatingQuickMenu(sources, self)
        self._quick_menu = menu
        self.quick_main.set_expanded(True)
        menu.show_above(self.quick_main)

    def _close_quick_actions(self, immediate=False):
        self.quick_main.set_expanded(False)
        if self._quick_menu is not None:
            self._quick_menu.collapse(immediate=immediate)

    # ---- EP12-05：场景感知收缩 --------------------------------------------
    @pyqtProperty(int)
    def barHeight(self):
        return self._bar_height

    @barHeight.setter
    def barHeight(self, value):
        self._bar_height = int(value)
        self.action_bar.setFixedHeight(self._bar_height)
        vertical = px(SHELL_SPACE['xxs'] if self._compact else SHELL_SPACE['xs'])
        self._action_layout.setContentsMargins(px(SHELL_SPACE['sm']), vertical,
                                               px(SHELL_SPACE['sm']), vertical)
        icon_size = px(18 if self._compact else 20)
        for widget in self._actions + [self.quick_main]:
            if hasattr(widget, 'setIconSize'):
                widget.setIconSize(QSize(icon_size, icon_size))
        # 热区 40→32，始终 ≥ HIT_MIN；岛底边锚点不变。
        self.quick_main.setFixedSize(px(32 if self._compact else 40),
                                     px(32 if self._compact else 40))
        _queue_call(self, lambda: self._sync_action_indicator(animate=False))
        _queue_call(self, self._update_fusion_buttons)

    def bind_scroll_sources(self):
        """（重）绑定页面内 QScrollArea 的纵向滚动条。"""
        for bar, slot in self._scroll_connections:
            try:
                bar.valueChanged.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._scroll_connections = []
        self._scroll_last = {}
        stack = self._stacked_widget
        if stack is None:
            return
        for area in stack.findChildren(QScrollArea):
            bar = area.verticalScrollBar()
            if bar is None:
                continue
            slot = lambda value, source=bar: self._on_scroll_value(source, value)
            bar.valueChanged.connect(slot)
            self._scroll_connections.append((bar, slot))
            self._scroll_last[bar] = bar.value()

    def _on_scroll_value(self, bar, value):
        previous = self._scroll_last.get(bar, value)
        self._scroll_last[bar] = value
        delta = value - previous
        if delta > 0:
            self._scroll_accum += delta
        else:
            self._scroll_accum = 0
        if not self._compact and self._scroll_accum >= px(SHELL_HEIGHT['scroll_threshold']):
            self.set_compact(True)
        elif self._compact and delta < 0:
            self.set_compact(False)

    @property
    def scroll_accum(self):
        return self._scroll_accum

    @property
    def compact(self):
        return self._compact

    def _apply_bar_height(self, animate=True):
        target = 0 if not self._actions else px(
            SHELL_HEIGHT['floating_compact'] if self._compact else SHELL_HEIGHT['floating_expanded'])
        self._height_anim.stop()
        if not animate or reduced_motion():
            self.barHeight = target
            return
        self._height_anim.setStartValue(self._bar_height)
        self._height_anim.setEndValue(target)
        self._height_anim.start()

    def set_compact(self, compact: bool, animate=True):
        """56px ↔ 40px 连续收缩；仅改高度与图标，不改布局锚点与选中态。"""
        compact = bool(compact)
        if self._compact == compact:
            return
        self._compact = compact
        self._apply_bar_height(animate=animate)

    def eventFilter(self, obj, event):
        if obj is self.quick_main and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Escape:
                self._close_quick_actions(immediate=True)
                return True
        if obj is self.action_bar and event.type() in (QEvent.LayoutRequest, QEvent.Resize):
            _queue_call(self, lambda: self._sync_action_indicator(animate=False))
            _queue_call(self, self._update_fusion_buttons)
        if obj in self._fusion_mask._buttons:
            if event.type() == QEvent.Enter:
                self._fusion_hover.add(obj)
                self._sync_fusion_target()
            elif event.type() == QEvent.Leave:
                self._fusion_hover.discard(obj)
                self._sync_fusion_target()
            elif event.type() == QEvent.MouseButtonPress:
                self._fusion_pressed = True
                self._sync_fusion_target()
            elif event.type() in (QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick):
                self._fusion_pressed = False
                self._sync_fusion_target()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        _queue_call(self, lambda: self._sync_action_indicator(animate=False))
