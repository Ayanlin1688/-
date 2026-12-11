"""E1 侧栏交互零件：手风琴分组、浮出菜单、调宽手柄与拖拽占位。

所有颜色来自 ``ui.materials.palette()``；所有动画在 ``reduced_motion()``
为真时直接落到终态。度量只取 shell token / ui.tokens.px，不散落硬编码。
"""
from __future__ import annotations

from PyQt5.QtCore import (
    Qt, QRect, QSize, QPoint, QEasingCurve, QPropertyAnimation, pyqtProperty, pyqtSignal, QTimer,
)
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen, QFont, QPalette
from PyQt5.QtWidgets import (
    QWidget, QFrame, QToolButton, QVBoxLayout, QHBoxLayout, QLabel, QApplication,
    QGraphicsOpacityEffect, QGraphicsDropShadowEffect,
)
from qfluentwidgets import FluentIcon as FIF

from core.i18n import tr
from .. import materials
from ..components.brand_widgets import draw_chevron
from ..motion import reduced_motion
from ..tokens import px
from .tokens import SHELL_SPACE, SHELL_RADIUS, SHELL_FONT, SHELL_METRIC, SHELL_MOTION, SHELL_WIDTH


class ShellGroupArrow(QWidget):
    """分组箭头：旋转角与展开态严格一致，可中断。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(px(SHELL_METRIC['chevron']), px(SHELL_METRIC['chevron']))
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._rotation = 0.0
        self._anim = QPropertyAnimation(self, b'rotation', self)
        self._anim.setDuration(SHELL_MOTION['accordion'])
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    @pyqtProperty(float)
    def rotation(self):
        return self._rotation

    @rotation.setter
    def rotation(self, value):
        self._rotation = float(value)
        self.update()

    def set_expanded(self, expanded: bool, animate: bool = True):
        # 与折叠按钮共用「0° 向下」基准：展开 0°，收起 -90°（向右）。
        target = 0.0 if expanded else -90.0
        self._anim.stop()
        if reduced_motion() or not animate:
            self.rotation = target
            return
        self._anim.setStartValue(self._rotation)
        self._anim.setEndValue(target)
        self._anim.start()

    def paintEvent(self, event):
        th = materials.palette()
        # 箭头自身对鼠标透明，hover 由分组标题承载：text3 → text2。
        owner = self.parentWidget()
        hover = bool(owner is not None and owner.underMouse())
        color = th['text2'] if hover else th['text3']
        side = px(SHELL_METRIC['chevron'])
        box = QRect((self.width() - side) // 2, (self.height() - side) // 2, side, side)
        painter = QPainter(self)
        # 尺寸/线宽/端点与品牌行折叠按钮完全一致：同一绘制函数。
        draw_chevron(painter, box, color, self._rotation)


class ShellGroupHeader(QWidget):
    """可点击的分组标题：只有 normal / hover 两态 + 按下 1px 位移。

    v3.8.8 F7：组标题不是导航项，永远不进入选中态；焦点只用 1px 主色环表达，
    不填底色，也不残留 accent 底。箭头沿用矢量 chevron，展开 0° / 收起 -90°。
    """

    def __init__(self, title: str, on_clicked=None, parent=None):
        super().__init__(parent)
        self._title = title
        self._on_clicked = on_clicked
        self.setObjectName('shellNavGroup_' + title)
        self.setProperty('shellGroup', True)
        self.setProperty('shellGroupState', 'normal')
        self.setFixedHeight(px(SHELL_METRIC['row']))  # R2：分组行高 32
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(title)
        self.setToolTip(title)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # 内容单独成层：按下只位移内容 1px，焦点环画在外层且不受 QSS 底色污染。
        self._content = QWidget(self)
        self._content.setAutoFillBackground(False)
        self._content.setAttribute(Qt.WA_TranslucentBackground, True)
        root.addWidget(self._content)
        lay = QHBoxLayout(self._content)
        lay.setContentsMargins(px(SHELL_SPACE['sm']), 0, px(SHELL_SPACE['xs']), 0)
        lay.setSpacing(0)
        self._title_label = QLabel(title, self._content)
        self._title_label.setObjectName('shellNavGroupLabel')
        # v3.8.9 F11：组标题不再复用 overline 11px（中文偏小），独立取
        # group_header 12px / 字重 600（DemiBold 等价于 600）。
        font = QFont(self._title_label.font())
        font.setPixelSize(px(SHELL_FONT['group_header'][0]))
        font.setWeight(QFont.DemiBold)
        self._title_label.setFont(font)
        self._title_label.setAutoFillBackground(False)
        self._arrow = ShellGroupArrow(self._content)
        lay.addWidget(self._title_label, 1)
        lay.addWidget(self._arrow, 0)
        self._hovered = False
        self._pressed = False
        self._apply_title_color()

    def _set_state(self, hovered: bool):
        hovered = bool(hovered)
        if hovered == self._hovered:
            return
        self._hovered = hovered
        self.setProperty('shellGroupState', 'hover' if hovered else 'normal')
        self._apply_title_color()
        self._arrow.update()
        self.update()

    def _apply_title_color(self):
        """normal=text2 / hover=text1；没有第三态，更不复用导航项选中色。"""
        th = materials.palette()
        palette = QPalette(self._title_label.palette())
        palette.setColor(QPalette.WindowText, QColor(th['text1'] if self._hovered else th['text2']))
        self._title_label.setPalette(palette)

    def _apply_press_offset(self):
        self._content.move(0, px(1) if self._pressed else 0)

    def enterEvent(self, event):
        # 箭头对鼠标透明：由标题行转交 hover，让箭头 text3 → text2 即时刷新。
        self._set_state(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._set_state(False)
        super().leaveEvent(event)

    def focusInEvent(self, event):
        self.update()  # 焦点环只描边，不触发 hover 底色。
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.update()
        super().focusOutEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_press_offset()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_press_offset()
        # T3：侧栏展开动画途中组标题行只有十几像素，标题文字会被截断。
        # 宽度不够时先只留箭头，resize 到够宽再显示文字。
        self._title_label.setVisible(self._title_fits())

    def _title_fits(self) -> bool:
        margins = px(SHELL_SPACE['sm']) + px(SHELL_SPACE['xs'])
        arrow_w = max(self._arrow.width(), self._arrow.sizeHint().width())
        text_w = self._title_label.fontMetrics().horizontalAdvance(self._title)
        return self.width() >= margins + text_w + arrow_w

    def paintEvent(self, event):
        """hover 低 alpha 提亮 + 可选 1px 焦点环；选中高亮一律不绘制。"""
        if self.width() <= 0 or self.height() <= 0:
            return
        th = materials.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        radius = px(SHELL_RADIUS['control'])
        if self._hovered:
            ink = th.get('ink', (255, 255, 255))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(ink[0], ink[1], ink[2], 12))
            painter.drawRoundedRect(self.rect(), radius, radius)
        if self.hasFocus():
            painter.setPen(QPen(QColor(th['accent']), 1, Qt.SolidLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), radius, radius)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and callable(self._on_clicked):
            self._pressed = True
            self._apply_press_offset()
            self._on_clicked()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._pressed = False
        self._apply_press_offset()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if callable(self._on_clicked):
                self._on_clicked()
            event.accept()
            return
        super().keyPressEvent(event)

    def set_expanded(self, expanded: bool, animate: bool = True):
        self._arrow.set_expanded(expanded, animate=animate)

    def refresh_theme(self):
        self._apply_title_color()
        self._arrow.update()
        self.update()

    @property
    def arrow_rotation(self):
        return self._arrow.rotation


class ShellGroupStack(QWidget):
    """分组子项容器：高度 + 裁剪 + 透明度连续动画，可中断。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('shellGroupStack')
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(SHELL_SPACE['xxs']))
        lay.setAlignment(Qt.AlignTop)
        self._reveal = 1.0
        self._full_height = 0
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._anim = QPropertyAnimation(self, b'reveal', self)
        self._anim.setDuration(SHELL_MOTION['accordion'])
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.setMinimumHeight(0)

    @pyqtProperty(float)
    def reveal(self):
        return self._reveal

    @reveal.setter
    def reveal(self, value):
        self._reveal = max(0.0, min(1.0, float(value)))
        self._effect.setOpacity(self._reveal)
        self.setFixedHeight(self._target_height())
        self.updateGeometry()

    def _target_height(self):
        return max(0, round(self._full_height * self._reveal))

    def refresh_content_height(self):
        height = max(0, self.layout().sizeHint().height())
        self._full_height = height
        self.setFixedHeight(self._target_height())
        self.updateGeometry()

    def set_revealed(self, expanded: bool, animate: bool = True):
        target = 1.0 if expanded else 0.0
        self._anim.stop()
        if reduced_motion() or not animate:
            self.reveal = target
            return
        self._anim.setStartValue(self._reveal)
        self._anim.setEndValue(target)
        self._anim.start()

    def sizeHint(self):
        return QSize(0, self._target_height())

    def minimumSizeHint(self):
        return QSize(0, self._target_height())


class ShellFlyoutTrigger(QToolButton):
    """折叠态分组浮出入口：带 enter/leave 宽限信号。"""

    entered = pyqtSignal()
    left = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        # R2-2：图标入口必须有语义与可见图形，避免折叠态出现无图标空白方框。
        self.setText('')
        self.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(tr('展开分组'))
        self.setToolTip(tr('展开分组'))
        self._group_title = ''
        self.setFixedHeight(px(SHELL_WIDTH['group_header']))
        # G14 热区：折叠态浮出入口不得低于 28px（100% 缩放下实测仅 25px 宽）。
        self.setMinimumWidth(px(28))
        # U4-5：≡ 降到 16px（与导航项 20px 区分），避免被当成"更多菜单"。
        self.setIconSize(QSize(px(16), px(16)))
        # U1-3：Fluent 默认给 QToolButton 铺白底，深色下图标又是近白的 text1，
        # 合成一个白色实心方块。去底 + 去边框，只留图标本身。
        self.setAutoRaise(True)
        self.setStyleSheet('QToolButton{background:transparent;border:0;}')
        self.refresh_icon()
        materials.register_theme_callback(self.refresh_icon)

    def refresh_icon(self):
        """图标颜色取当前 palette，主题切换即时同步；不使用硬编码色值。

        U1-3：用次级文字色而不是 text1——深色主题 text1 近白，与浅色底板对比不足。
        U4-5：再降一档到 text3，让 ≡ 触发器与导航项图标（text2）明确区分。
        """
        color = materials.palette()['text3']
        self.setIcon(FIF.MENU.icon(color=color))

    def set_group_title(self, title: str):
        """分组标题进入无障碍名称，便于屏幕阅读器区分多个浮出入口。"""
        self._group_title = title or ''
        self.retranslate_ui()

    def retranslate_ui(self):
        # U4-5 / V19：tooltip / 无障碍名称保持「展开分组」前缀（test_u4_u5_fixes
        # 契约），组名由 add_group() → set_group_title() 注入，形如
        # 「展开分组 · 创作中心」；无组名时回退为纯「展开分组」。三组共用本入口。
        name = tr('展开分组')
        if self._group_title:
            name = name + ' · ' + self._group_title
        self.setAccessibleName(name)
        self.setToolTip(name)

    def enterEvent(self, event):
        self.entered.emit()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.left.emit()
        super().leaveEvent(event)


class ShellFlyoutItem(QToolButton):
    """EP12-02：折叠态只显图标，hover 时图标+文字弹性展开，外壳宽度不动。"""

    def __init__(self, key, text, icon, flyout, parent=None):
        super().__init__(parent)
        self._key = key
        self._text = text
        self._flyout = flyout
        self._reveal = 0.0
        self.setObjectName('shellFlyoutItem_' + key)
        self.setText(text)
        self.setToolTip(text)
        self.setAccessibleName(text)
        # U1-4：与 ShellNavItem 同因——FluentIcon.icon() 会把图标固化成构造期主题的
        # 黑色 pixmap，深色下浮出项图标同样近黑。保存图标源，按 palette 重取色。
        self._icon_source = icon
        self._icon_color = None
        if icon is not None:
            self.setIcon(icon.icon() if hasattr(icon, 'icon') else icon)
        self.setIconSize(QSize(px(SHELL_METRIC['nav_icon']), px(SHELL_METRIC['nav_icon'])))
        self.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(px(SHELL_WIDTH['nav_row']))
        self._collapsed_width = px(44)
        self._full_width = max(self._collapsed_width, px(176))
        self.setFixedWidth(self._collapsed_width)
        self._anim = QPropertyAnimation(self, b'flyoutReveal', self)
        self._anim.setDuration(SHELL_MOTION['hover'])
        curve = QEasingCurve(QEasingCurve.OutBack)
        try:
            curve.setOvershoot(0.25)  # 克制回弹，禁止重度弹跳
        except AttributeError:
            pass
        self._anim.setEasingCurve(curve)
        self._tint_icon()
        materials.register_theme_callback(self._tint_icon)

    def _tint_icon(self):
        """U1-4：浮出项没有选中态，图标统一取 ``text2``；QIcon 源保持原样不崩。

        与 ``ShellFlyoutTrigger.refresh_icon`` 同模式：构造末尾取一次色，并注册
        主题回调随切换即时同步；按目标色缓存，避免重复解析 SVG。
        """
        src = self._icon_source
        if src is None or not hasattr(src, 'icon'):
            return
        color = materials.palette()['text2']
        if color == self._icon_color:
            return
        try:
            self.setIcon(src.icon(color=color))
        except (TypeError, RuntimeError):
            return
        self._icon_color = color

    @pyqtProperty(float)
    def flyoutReveal(self):
        return self._reveal

    @flyoutReveal.setter
    def flyoutReveal(self, value):
        self._reveal = max(0.0, min(1.08, float(value)))
        self.setFixedWidth(round(self._collapsed_width +
                                 (self._full_width - self._collapsed_width) *
                                 min(1.0, self._reveal)))
        self.update()

    def set_expanded(self, expanded: bool, animate: bool = True):
        self._anim.stop()
        target = 1.0 if expanded else 0.0
        if reduced_motion() or not animate:
            self.flyoutReveal = target
            return
        self._anim.setStartValue(self._reveal)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, event):
        # hover 展开与 E1 的 120ms 宽限共存：进入条目即撤销待关闭。
        if self._flyout is not None:
            self._flyout.cancel_close()
            owner = getattr(self._flyout, '_owner', None)
            if owner is not None:
                owner._cancel_flyout_close()
        self.set_expanded(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.set_expanded(False)
        super().leaveEvent(event)

    def paintEvent(self, event):
        th = materials.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        hover = 1.0 if self.underMouse() else 0.0
        path = QPainterPath()
        path.addRoundedRect(1, 1, self.width() - 2, self.height() - 2,
                            px(SHELL_RADIUS['control']), px(SHELL_RADIUS['control']))
        painter.fillPath(path, materials.surface_fill(hover))
        border = materials.surface_border(hover)
        painter.setPen(QPen(border, max(1, px(1))))
        painter.drawPath(path)
        side = px(12)
        icon_rect = QRect(side, (self.height() - self.iconSize().height()) // 2,
                          self.iconSize().width(), self.iconSize().height())
        self.icon().paint(painter, icon_rect)
        if self._reveal > 0.01:
            text_color = QColor(th['text1'])
            text_color.setAlpha(round(255 * min(1.0, self._reveal)))
            painter.setPen(text_color)
            text_rect = self.rect().adjusted(px(40), 0, -px(8), 0)
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, self._text)


class ShellFlyout(QFrame):
    """折叠态浮出菜单：Qt.Popup，锚定触发图标右侧，避开视口边缘。"""

    def __init__(self, trigger, entries, on_select, owner=None, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setObjectName('shellFlyout')
        self._trigger = trigger
        self._owner = owner
        self._closing = False
        self._anchor = QPoint()
        self._grace = QTimer(self)
        self._grace.setSingleShot(True)
        self._grace.timeout.connect(self._on_grace_timeout)
        self._fade = QPropertyAnimation(self, b'windowOpacity', self)
        self._fade.setDuration(SHELL_MOTION['flyout'])
        self._fade.setEasingCurve(QEasingCurve.OutCubic)
        self._slide = QPropertyAnimation(self, b'pos', self)
        self._slide.setDuration(SHELL_MOTION['flyout'])
        self._slide.setEasingCurve(QEasingCurve.OutCubic)
        self._entry_buttons = []
        self.setFixedWidth(px(200))
        self.setFocusPolicy(Qt.StrongFocus)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']),
                               px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']))
        lay.setSpacing(px(SHELL_SPACE['xxs']))
        for key, text, icon in entries:
            button = ShellFlyoutItem(key, text, icon, self, self)
            button.clicked.connect(lambda _checked=False, k=key: self._select(k, on_select))
            self._entry_buttons.append(button)
            lay.addWidget(button)

    def _select(self, key, on_select):
        self.close_flyout(immediate=True)
        if callable(on_select):
            on_select(key)

    def anchor_position(self) -> QPoint:
        """锚点 = 触发器右边缘；越界时翻到左侧，并夹在屏幕可见区。"""
        origin = self._trigger.mapToGlobal(QPoint(self._trigger.width(), 0))
        screen = QApplication.desktop().screenGeometry(self._trigger)
        if origin.x() + self.width() > screen.right():
            left = self._trigger.mapToGlobal(QPoint(0, 0)).x() - self.width()
            origin.setX(max(screen.left(), left))
        origin.setX(max(screen.left(), min(origin.x(), screen.right() - self.width())))
        origin.setY(max(screen.top(), min(origin.y(), screen.bottom() - self.height())))
        self._anchor = QPoint(origin)
        return QPoint(origin)

    def show_at_anchor(self):
        target = self.anchor_position()
        self.move(target)
        self.show()
        self._fade.stop()
        if reduced_motion():
            self.setWindowOpacity(1.0)
            return
        self.setWindowOpacity(0.0)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self._slide.stop()
        self._slide.setStartValue(target + QPoint(0, px(4)))
        self._slide.setEndValue(target)
        self._slide.start()

    def cancel_close(self):
        self._grace.stop()

    def schedule_close(self):
        if self._closing:
            return
        self._grace.start(SHELL_MOTION['grace'])

    def _on_grace_timeout(self):
        self.close_flyout()

    def close_flyout(self, immediate: bool = False):
        if self._closing:
            return
        self._grace.stop()
        self._closing = True
        if immediate or reduced_motion():
            self.close()
            return
        self._fade.stop()
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        try:
            self._fade.finished.disconnect()
        except TypeError:
            pass
        self._fade.finished.connect(self.close)
        self._fade.start()

    def closeEvent(self, event):
        self._grace.stop()
        self._fade.stop()
        self._slide.stop()
        owner = self._owner
        if owner is not None:
            try:
                owner._on_flyout_closed(self)
            except (RuntimeError, AttributeError):
                pass
        super().closeEvent(event)

    def enterEvent(self, event):
        if self._owner is not None:
            self._owner._cancel_flyout_close()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._owner is not None:
            self._owner._schedule_flyout_close()
        super().leaveEvent(event)

    def focusOutEvent(self, event):
        if self._owner is not None:
            self._owner._schedule_flyout_close()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close_flyout(immediate=True)
            if self._trigger is not None:
                self._trigger.setFocus()
            event.accept()
            return
        if event.key() in (Qt.Key_Up, Qt.Key_Down):
            step = -1 if event.key() == Qt.Key_Up else 1
            buttons = self._entry_buttons
            current = buttons.index(self.focusWidget()) if self.focusWidget() in buttons else -1
            target = max(0, min(len(buttons) - 1, current + step)) if buttons else -1
            if target >= 0:
                buttons[target].setFocus()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        th = materials.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        surface = th['surface']
        color = QColor(int(surface[0]), int(surface[1]), int(surface[2]),
                       max(220, int(surface[3])))
        border = th['border_elev']
        painter.setPen(QPen(QColor(border[0], border[1], border[2], border[3]),
                            max(1, px(1))))
        painter.setBrush(color)
        radius = px(SHELL_RADIUS['subnav'])
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), radius, radius)


class ShellResizeHandle(QWidget):
    """展开态右边缘手柄：SplitHCursor + 键盘方向键 + clamp 写回配置。"""

    def __init__(self, sidebar):
        super().__init__(sidebar)
        self.setObjectName('shellResizeHandle')
        self.setAccessibleName(tr('调整侧栏宽度'))
        self.setCursor(Qt.SplitHCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedWidth(px(4))
        self._dragging = False
        self._start_x = 0
        self._start_width = 0
        self.hide()

    def mousePressEvent(self, event):
        self._dragging = True
        self._start_x = event.globalPos().x()
        self._start_width = self.parentWidget().width()
        self.setFocus()
        event.accept()

    def mouseMoveEvent(self, event):
        if not self._dragging:
            return
        delta = event.globalPos().x() - self._start_x
        self.parentWidget().apply_nav_width_px(self._start_width + delta, persist=False)
        event.accept()

    def mouseReleaseEvent(self, event):
        if not self._dragging:
            return
        self._dragging = False
        self.parentWidget().persist_nav_width()
        event.accept()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            sidebar = self.parentWidget()
            step = px(16) if event.key() == Qt.Key_Right else -px(16)
            sidebar.apply_nav_width_px(sidebar.width() + step, persist=True)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        th = materials.palette()
        border = th['border']
        painter = QPainter(self)
        painter.setPen(QPen(QColor(border[0], border[1], border[2], border[3]),
                            max(1, px(1))))
        painter.drawLine(self.width() // 2, 0, self.width() // 2, self.height())


class ShellDragPlaceholder(QWidget):
    """拖拽原位占位：虚线框取调色板强调色，不使用硬编码色值。"""

    def __init__(self, height: int, parent=None):
        super().__init__(parent)
        self.setObjectName('shellDragPlaceholder')
        self.setFixedHeight(max(0, height))
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event):
        th = materials.palette()
        ar, ag, ab = th['accent_rgb']
        pen = QPen(QColor(ar, ag, ab, 150), max(1, px(1)), Qt.DashLine)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        radius = px(SHELL_RADIUS['control'])
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), radius, radius)
