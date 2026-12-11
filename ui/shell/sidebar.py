"""全新侧边栏骨架：展开 240px / 收起 64px，分组标题 + 图标 + 文字，
选中态为独立滑动胶囊（240ms OutCubic，可被快速点击打断，宽度/缩放变化时跟随）。

实现遵守 DESIGN_EXTRACT.md 的 R01 / R07 / R09 / R11 / R16 / R17：
- 热区 40px 高（≥ 28px 下限），随 px() 缩放；
- 折叠态每项提供 tooltip 与 accessibleName；
- 胶囊为透明鼠标事件覆盖层，只做视觉；
- 快速连续点击先 stop() 旧动画并从当前几何续接，绝不闪断。

颜色全部取 ``ui.materials.palette()``，零硬编码色值。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, QRect, QRectF, QSize, QPoint, QEasingCurve, QPropertyAnimation, pyqtProperty, pyqtSignal, QTimer, QEvent, QMimeData
from PyQt5.QtGui import QColor, QPainter, QFont, QPen, QFontMetrics, QMouseEvent, QDrag, QCursor
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QToolButton, QSizePolicy, QGraphicsDropShadowEffect, QApplication

from core.i18n import tr

from .. import materials, tokens as ui_tokens
from ..motion import reduced_motion
from ..tokens import px
from .tokens import SHELL_SPACE, SHELL_RADIUS, SHELL_FONT, SHELL_MOTION, SHELL_WIDTH
from .brand import ShellBrandRow
from .sidebar_parts import (
    ShellGroupHeader, ShellGroupStack, ShellFlyout, ShellFlyoutTrigger,
    ShellResizeHandle, ShellDragPlaceholder,
)

NAV_MIME = 'application/x-lin-nav-key'
FIXED_NAV_KEYS = frozenset({'workspacePage', 'settingsPage', 'workspace', 'settings'})
NAV_WIDTH_MIN = 200
NAV_WIDTH_MAX = 320


class ShellNavItem(QToolButton):
    """单个导航行：图标 + 文字，折叠态只留图标并居中。

    自绘三态（R09/R14）：hover 提亮 / press 下沉 / 选中字重 600 + 焦点环（G14）。
    不调用 ``super().paintEvent``——QFluentWidgets 全局 QSS 会把 QToolButton
    画成带边框的方块；这里需要的是无边框、透明底、胶囊之上的行为。

    E1-06：按住 300ms 触发拖拽（普通点击路由不变）；可见 grip 只是绘制提示，
    不额外占用行右边缘的点击热区。
    """

    dragRequested = pyqtSignal(object)

    def __init__(self, key: str, text: str, icon=None, expanded: bool = True, parent=None):
        super().__init__(parent)
        self._key = key
        self._text = text
        self._expanded = expanded
        self.setObjectName('shellNavItem_' + key)
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        # 透明底：胶囊位于项之下且必须可见；自绘 hover/press，不依赖 Fusion 按下块。
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(px(SHELL_WIDTH['nav_row']))
        # U1-4：FluentIcon 的 ``.icon()`` 在构造期按当时的主题把 SVG 固化成黑色
        # pixmap，之后切主题不会自己重取色（深色下图标与侧栏底色对比仅 1.17:1）。
        # 保留图标源，交给 ``_tint_icon()`` 按当前 palette 重取色。
        self._icon_source = icon
        self._icon_color = None
        if icon is not None:
            # FluentIcon 枚举与 QIcon 都接受：qfluentwidgets 的枚举需 .icon() 转换。
            self.setIcon(icon.icon() if hasattr(icon, 'icon') else icon)
        self.setText(text)
        self.setToolTip(text)
        self.setAccessibleName(text)
        self._selected = False
        self._hover_level = 0.0
        self._press_level = 0.0
        self._group_title = None
        self._draggable = key not in FIXED_NAV_KEYS
        self._drag_origin = QPoint()
        self._drag_timer = QTimer(self)
        self._drag_timer.setSingleShot(True)
        self._drag_timer.setInterval(300)
        self._drag_timer.timeout.connect(self._on_drag_timeout)
        self.keyMoveRequested = None
        self._hover_anim = QPropertyAnimation(self, b'hoverLevel', self)
        self._hover_anim.setDuration(SHELL_MOTION['hover'])
        self._hover_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._press_anim = QPropertyAnimation(self, b'pressLevel', self)
        self._press_anim.setDuration(SHELL_MOTION['press'])
        self._press_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._apply_font()
        self._tint_icon()
        # T3：逻辑展开 != 当前行宽够画字。侧栏 260ms 宽度动画期间行宽仍
        # 只有 48px，先按折叠态只画图标，等 resize 到够宽再出文字。
        self._show_text = False

    # ---- 动画属性（R14） ----
    @pyqtProperty(float)
    def hoverLevel(self):
        return self._hover_level

    @hoverLevel.setter
    def hoverLevel(self, value):
        self._hover_level = float(value)
        self.update()

    @pyqtProperty(float)
    def pressLevel(self):
        return self._press_level

    @pressLevel.setter
    def pressLevel(self, value):
        self._press_level = float(value)
        self.update()

    def _animate_level(self, anim, prop: str, target: float):
        anim.stop()
        if reduced_motion():
            setattr(self, prop, target)
            return
        anim.setStartValue(getattr(self, prop))
        anim.setEndValue(target)
        anim.start()

    def enterEvent(self, event):
        self._animate_level(self._hover_anim, 'hoverLevel', 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._animate_level(self._hover_anim, 'hoverLevel', 0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._animate_level(self._press_anim, 'pressLevel', 1.0)
        if event.button() == Qt.LeftButton and self._draggable:
            self._drag_origin = QPoint(event.pos())
            self._drag_timer.start()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self._drag_timer.isActive()
                and (event.pos() - self._drag_origin).manhattanLength() > px(8)):
            self._drag_timer.stop()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_timer.stop()
        self._animate_level(self._press_anim, 'pressLevel', 0.0)
        super().mouseReleaseEvent(event)

    def _on_drag_timeout(self):
        self.dragRequested.emit(self)

    def keyPressEvent(self, event):
        if (event.modifiers() & Qt.ControlModifier
                and event.key() in (Qt.Key_Up, Qt.Key_Down)):
            if callable(self.keyMoveRequested):
                self.keyMoveRequested(self, -1 if event.key() == Qt.Key_Up else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    # ---- 状态与绘制 ----
    def _apply_font(self):
        """选中态字重 600 + text1，未选中 Normal(400) + text2（R09，不只靠颜色）。"""
        font = QFont(self.font())
        font.setPixelSize(px(SHELL_FONT['body'][0]))
        font.setWeight(QFont.DemiBold if self._selected else QFont.Normal)
        self.setFont(font)

    def _tint_icon(self):
        """U1-4：按当前 palette 重取图标色（选中 text1 / 未选中 text2）。

        图标源是 FluentIcon 时，每次 ``.icon(color=...)`` 都会重新解析 SVG 并造一个
        新 QIcon；因此按目标色做一次缓存，主题与选中态都没变时不重复构造。
        图标源已经是 QIcon（例如浮出菜单转交的）时保持原样，不崩。
        """
        src = self._icon_source
        if src is None or not hasattr(src, 'icon'):
            return
        th = materials.palette()
        color = th['text1'] if self._selected else th['text2']
        if color == self._icon_color:
            return
        try:
            self.setIcon(src.icon(color=color))
        except (TypeError, RuntimeError):
            return
        self._icon_color = color

    def setChecked(self, checked):
        self._selected = bool(checked)
        self._apply_font()
        self._tint_icon()
        super().setChecked(checked)
        self.update()

    def paintEvent(self, event):
        """完全自绘：透明底 + hover/press 覆盖 + 图标 + 文字 + 焦点环。"""
        if self.width() <= 0 or self.height() <= 0:
            return
        th = materials.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect()
        radius = min(rect.height() / 2.0, px(SHELL_RADIUS['control']))

        # hover/press 反馈色：ink 叠加低 alpha（hover 12 / press 额外 10）。
        ink = th.get('ink', (255, 255, 255))
        level = max(self._hover_level, 0.0) * 12 + max(self._press_level, 0.0) * 10
        alpha = int(round(level))
        if alpha > 0:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(ink[0], ink[1], ink[2], alpha))
            painter.drawRoundedRect(rect, radius, radius)

        # 焦点环：1px DashLine accent，内缩 1px，圆角 px(10)（G14）。
        if self.hasFocus():
            focus = QColor(th['accent'])
            pen = QPen(focus, 1, Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)

        # 文字色：选中 text1，未选中 text2。
        fg = QColor(th['text1'] if self._selected else th['text2'])
        painter.setPen(fg)
        painter.setFont(self.font())
        icon = self.icon()
        if self._show_text:
            margin = px(SHELL_SPACE['xs'])
            if not icon.isNull():
                side = px(SHELL_WIDTH['nav_row']) - margin * 2
                pm = icon.pixmap(side, side)
                painter.drawPixmap(margin, (self.height() - pm.height()) // 2, pm)
                text_x = margin + side + px(SHELL_SPACE['xxs'])
            else:
                text_x = margin
            fm = QFontMetrics(self.font())
            text_rect = QRect(text_x, 0, max(0, self.width() - text_x - margin), self.height())
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft,
                             fm.elidedText(self._text, Qt.ElideRight, text_rect.width()))
            # 拖拽手柄：hover 时绘制 3 点 grip，纯视觉不抢整行点击热区。
            if self._draggable and self._hover_level > 0.2:
                gx = self.width() - px(SHELL_SPACE['xs'])
                gy = self.height() / 2.0
                grip = QColor(th['text3'])
                grip.setAlphaF(min(1.0, self._hover_level))
                painter.setPen(Qt.NoPen)
                painter.setBrush(grip)
                for offset in (-px(3), 0, px(3)):
                    painter.drawEllipse(QRectF(gx + offset - px(1), gy - px(1), px(2), px(2)))
        else:
            if not icon.isNull():
                side = px(SHELL_WIDTH['nav_row']) - px(SHELL_SPACE['sm']) * 2
                pm = icon.pixmap(side, side)
                painter.drawPixmap((self.width() - pm.width()) // 2,
                                   (self.height() - pm.height()) // 2, pm)

    def _text_min_width(self) -> int:
        """展开态完整绘制一行文字所需的最小行宽（图标 + 间距 + 文字 + 留白）。"""
        margin = px(SHELL_SPACE['xs'])
        icon_w = 0 if self.icon().isNull() else px(SHELL_WIDTH['nav_row']) - margin * 2
        fm = QFontMetrics(self.font())
        text_w = fm.horizontalAdvance(self._text)
        return margin + icon_w + px(SHELL_SPACE['xxs']) + text_w + margin

    def _sync_text_style(self, keep_text: bool = False):
        """按「逻辑展开 + 当前可用宽度」决定是否绘制文字。

        侧栏展开是 260ms 宽度动画：动画途中行宽仍只有 48px，此时画文字
        会被压扁/截断（运行期几何探针报 button-or-combo-truncated）。
        宽度不够时先按折叠态只画居中图标，resize 到够宽后再出字。
        """
        show = self._expanded and self.width() >= self._text_min_width()
        self._show_text = show
        if not keep_text:
            self.setText(self._text if self._expanded else '')
        self.setToolTip(self._text)
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if show
                                else Qt.ToolButtonIconOnly)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._expanded and self._show_text != (self.width() >= self._text_min_width()):
            self._sync_text_style()

    def set_expanded(self, expanded: bool):
        self._expanded = bool(expanded)
        self._apply_font()
        self._sync_text_style()
        self.updateGeometry()
        self.update()

    def refresh_theme(self):
        self._apply_font()
        self._tint_icon()
        self._animate_level(self._hover_anim, 'hoverLevel', 0.0)
        self._animate_level(self._press_anim, 'pressLevel', 0.0)
        self.update()


class ShellFooterItem(ShellNavItem):
    """侧栏底部非关键入口：不参与选中胶囊/路由，折叠时仅隐藏绘制文字。

    ``text()`` 始终保留完整文案：读屏与语言切换断言（含 ``_about_item.text()``）
    不依赖侧栏双态；视觉上折叠态仍只画图标（``paintEvent`` 看 ``_expanded``）。
    """

    def set_expanded(self, expanded: bool):
        self._expanded = bool(expanded)
        self.setText(self._text)
        self.setAccessibleName(self._text)
        # T3：文案常驻（读屏/语言切换契约），但只有行宽够时才切到带字样式，
        # 否则 260ms 展开动画途中会画出被压扁的“关于”。
        self._apply_font()
        self._sync_text_style(keep_text=True)
        self.updateGeometry()
        self.update()


class ShellCapsule(QWidget):
    """选中滑动胶囊：纯视觉覆盖层，不接收鼠标事件。"""

    def __init__(self, parent=None, duration: int = SHELL_MOTION['indicator']):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setObjectName('shellNavCapsule')
        self._anim = QPropertyAnimation(self, b'geometry', self)
        self._base_duration = max(220, min(260, int(duration)))
        self._anim.setDuration(self._base_duration)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self.update)
        self.hide()

    def move_to(self, rect: QRect, animate: bool = True):
        """移动到 rect；快速连点先 stop 旧动画并从当前几何续接，不闪断。"""
        if rect.width() <= 0 or rect.height() <= 0:
            self.hide()
            return
        self._anim.stop()
        # 与 SlidingIndicator 同构：减弱动效时动画对象本身也是 0ms，
        # 关闭减弱动效后 _base_duration 自动恢复，不会残留 0ms。
        self._anim.setDuration(0 if reduced_motion() else self._base_duration)
        first = (not self.isVisible()) or self.geometry().isNull() or self.geometry().width() == 0
        # R10：reduce_motion 或显式 animate=False 时直接到位（0ms 位移）。
        if not animate or reduced_motion() or first:
            self.setGeometry(rect)
            self.show()
            return
        self._anim.setStartValue(self.geometry())
        self._anim.setEndValue(rect)
        self._anim.start()
        self.show()

    def paintEvent(self, event):
        if self.width() <= 0 or self.height() <= 0:
            return
        th = materials.palette()
        ar, ag, ab = th['accent_rgb']
        # 项背景已全透明，胶囊提到 dark 84 / light 96 仍不糊字（正文 text1 对比度实测达标）。
        alpha = 96 if th.get('light') else 84
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(ar, ag, ab, alpha))
        radius = min(self.height() / 2.0, px(SHELL_RADIUS['capsule']))
        painter.drawRoundedRect(self.rect(), radius, radius)
        # 1px 高光描边（R02）：只画上缘，不整圈霓虹。
        hi = QColor(255, 255, 255, int(th.get('highlight', 30)))
        painter.setPen(hi)
        painter.drawLine(0, 1, self.width(), 1)


class ShellSideBar(QWidget):
    """整壳侧栏。外部通过 add_item 注册导航项，切换时调用 set_current。"""

    routeRequested = pyqtSignal(str)
    toggleRequested = pyqtSignal()

    def __init__(self, parent=None, config_manager=None):
        super().__init__(parent)
        self.setObjectName('shellSideBar')
        self.setMinimumWidth(px(SHELL_WIDTH['collapsed']))
        self.setAcceptDrops(True)
        self._expanded = False
        self._items: list[ShellNavItem] = []
        self._bottom_items: list[ShellFooterItem] = []
        self._groups: list[tuple[str, QWidget]] = []
        self._config_manager = config_manager or getattr(parent, 'config_manager', None)
        self._local_config: dict = {}
        self._nav_width = self._read_nav_width()
        # E1-03：分组标题 / 子项容器 / 展开态；E1-04：折叠态浮出入口。
        self._group_items: dict[str, list[ShellNavItem]] = {}
        self._group_stacks: dict[str, ShellGroupStack] = {}
        # v3.8.8 F7：分组展开态只在当前进程内存保留，不读写 config/磁盘；
        # add_group() 一律从全展开开始，重启/新会话自然复位。
        self._group_state: dict[str, bool] = {}
        self._group_triggers: dict[str, ShellFlyoutTrigger] = {}
        self._flyout = None
        # E1-05 / E1-06：调宽手柄与拖拽事务。
        self._resize_handle = None
        self._drag_item = None
        self._drag_placeholder = None
        self._drag_shadow = None
        self._drag_original_items: list[ShellNavItem] = []
        self._drag_animations: list[QPropertyAnimation] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # W1.7 品牌区：顶部 h=56，折叠按钮与标题栏入口共用 toggleRequested 状态链。
        self._brand = ShellBrandRow(expanded=False, parent=self)
        self._brand.toggleRequested.connect(self.toggleRequested)
        root.addWidget(self._brand, 0)
        self._rows = QWidget(self)
        self._rows.setObjectName('shellNavRows')
        self._rows_layout = QVBoxLayout(self._rows)
        self._rows_layout.setContentsMargins(px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']))
        self._rows_layout.setSpacing(px(SHELL_SPACE['xxs']))
        self._rows_layout.setAlignment(Qt.AlignTop)
        root.addWidget(self._rows, 1)
        # 底部非关键区（HIG sidebars.md）：关于等入口贴底，不进入路由/胶囊。
        self._footer = QWidget(self)
        self._footer.setObjectName('shellNavFooter')
        self._footer_layout = QVBoxLayout(self._footer)
        self._footer_layout.setContentsMargins(px(SHELL_SPACE['xs']), px(SHELL_SPACE['xxs']),
                                               px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']))
        self._footer_layout.setSpacing(px(SHELL_SPACE['xxs']))
        self._footer_layout.setAlignment(Qt.AlignBottom)
        root.addWidget(self._footer, 0)

        self._capsule = ShellCapsule(self._rows)
        self._capsule.lower()
        self._current_key = None
        # W1.2：双 QPropertyAnimation 驱动宽度折叠，minimum/maximum 同步到位，
        # 让 hBoxLayout 按 widget 宽度自动联动主内容，无需额外动画。
        self._width_min_anim = QPropertyAnimation(self, b'minimumWidth', self)
        self._width_max_anim = QPropertyAnimation(self, b'maximumWidth', self)
        for anim in (self._width_min_anim, self._width_max_anim):
            anim.setDuration(SHELL_MOTION['sidebar'])
            anim.setEasingCurve(QEasingCurve.OutCubic)
        self._resize_handle = ShellResizeHandle(self)
        self._resize_handle.raise_()

    # ---- E1 配置与分组内部工具 ----
    def _appearance(self) -> dict:
        manager = self._config_manager
        if manager is not None:
            try:
                return manager.config.setdefault('appearance', {})
            except (RuntimeError, AttributeError):
                pass
        return self._local_config.setdefault('appearance', {})

    def _read_nav_width(self):
        value = self._appearance().get('nav_width')
        try:
            return max(NAV_WIDTH_MIN, min(NAV_WIDTH_MAX, int(value)))
        except (TypeError, ValueError):
            return None

    def _write_config(self, key: str, value):
        manager = self._config_manager
        if manager is not None:
            try:
                manager.update(('appearance', key), value)
                manager.save_config()
                return True
            except (OSError, RuntimeError, AttributeError):
                pass
        self._appearance()[key] = value
        return False

    def _group_title_of_item(self, item) -> str | None:
        return getattr(item, '_group_title', None)

    def _group_for_key(self, key: str) -> str | None:
        item = next((it for it in self._items if it._key == key), None)
        return self._group_title_of_item(item) if item is not None else None

    def _sync_group_heights(self):
        for title, stack in self._group_stacks.items():
            try:
                stack.refresh_content_height()
            except RuntimeError:
                continue

    def _sync_flyout_triggers(self):
        """R2-2：仅折叠态且组内 >=2 项时暴露浮出入口。

        T6：单项目分组（如「主工作台」）不显示 ≡——三组节奏不齐容易被当成缺陷，
        所以缺失的触发器必须在可见处给出解释：由分组标题的 tooltip 写明
        「本组仅一项，无需折叠」。多项目分组保持原 tooltip（仅组名）。
        """
        for title, trigger in self._group_triggers.items():
            count = len(self._group_items.get(title, ()))
            trigger.setVisible(not self._expanded and count >= 2)
            label = next((widget for name, widget in self._groups if name == title), None)
            if label is None:
                continue
            label.setToolTip(title if count >= 2
                             else title + ' · ' + tr('本组仅一项，无需折叠'))

    # ---- 构建 ----
    def add_group(self, title: str):
        """分组标题 + 可动画子项容器；返回标题句柄供 add_item(group=...) 归属。"""
        trigger = ShellFlyoutTrigger(self._rows)
        trigger.setObjectName('shellFlyoutTrigger_' + title)
        # R2-2：单项目分组不暴露浮出入口；名称保留分组标题以便检索，同时说明用途。
        trigger.set_group_title(title)
        trigger.clicked.connect(lambda _checked=False, t=title: self._open_group_flyout(t))
        trigger.entered.connect(lambda t=title: self._cancel_flyout_close(t))
        trigger.left.connect(lambda t=title: self._schedule_flyout_close(t))
        label = ShellGroupHeader(title, on_clicked=lambda t=title: self.toggle_group(t),
                                 parent=self._rows)
        stack = ShellGroupStack(self._rows)
        self._rows_layout.addWidget(trigger)
        self._rows_layout.addWidget(label)
        self._rows_layout.addWidget(stack)
        self._groups.append((title, label))
        self._group_items[title] = []
        self._group_stacks[title] = stack
        self._group_state[title] = True
        self._group_triggers[title] = trigger
        self._sync_flyout_triggers()
        label.setVisible(self._expanded)
        label.set_expanded(True, animate=False)
        return label

    def add_item(self, key: str, text: str, icon=None, group=None) -> ShellNavItem:
        """新增导航项。

        ``group`` 可传 ``add_group`` 返回的标题句柄或标题字符串；不传时保持
        旧的直接行布局，不参与手风琴（既有调用零改动）。
        """
        title = None
        if group is not None:
            title = next((t for t, widget in self._groups if widget is group), None)
            if title is None and isinstance(group, str):
                title = group if group in self._group_items else None
        item = ShellNavItem(key, text, icon, expanded=self._expanded, parent=self._rows)
        item._group_title = title
        item.dragRequested.connect(self._begin_drag)
        item.keyMoveRequested = lambda target, step: self._move_item_by_key(target._key, step)
        item.clicked.connect(lambda _checked=False, k=key: self._on_item_clicked(k))
        self._items.append(item)
        if title is not None:
            self._group_items[title].append(item)
            stack = self._group_stacks[title]
            stack.layout().addWidget(item)
            self._sync_group_heights()
            self._sync_flyout_triggers()
        else:
            self._rows_layout.addWidget(item)
        return item

    def add_bottom_item(self, key: str, text: str, icon=None, on_clicked=None) -> ShellFooterItem:
        """底部非关键入口：绝不参与 set_current 的路由选择与选中胶囊。"""
        item = ShellFooterItem(key, text, icon, expanded=self._expanded, parent=self._footer)
        item.setCheckable(False)
        if callable(on_clicked):
            item.clicked.connect(lambda _checked=False: on_clicked())
        self._bottom_items.append(item)
        self._footer_layout.addWidget(item)
        return item

    def _on_item_clicked(self, key: str):
        self.set_current(key)
        self.routeRequested.emit(key)

    # ---- E1-03 手风琴 ----
    def group_expanded(self, title: str) -> bool:
        return bool(self._group_state.get(title, True))

    def toggle_group(self, title: str) -> bool:
        """点击标题切换展开态；单组展开，但始终保留当前路由所在分组。"""
        if title not in self._group_state:
            return False
        target = not self.group_expanded(title)
        self._set_group_expanded(title, target, animate=True)
        if target:
            current_group = self._group_for_key(self._current_key)
            for other in tuple(self._group_state):
                if other != title and other != current_group:
                    self._set_group_expanded(other, False, animate=True)
        return target

    def _set_group_expanded(self, title: str, expanded: bool, animate: bool = True):
        if title not in self._group_state:
            return
        self._group_state[title] = bool(expanded)
        stack = self._group_stacks[title]
        header = dict(self._groups).get(title)
        stack.set_revealed(expanded, animate=animate)
        if header is not None and hasattr(header, 'set_expanded'):
            header.set_expanded(expanded, animate=animate)
        if reduced_motion() or not animate:
            self._sync_group_heights()
            self._sync_capsule(animate=False)
        else:
            QTimer.singleShot(SHELL_MOTION['accordion'] + 20, self._sync_group_heights)
            QTimer.singleShot(SHELL_MOTION['accordion'] + 20,
                              lambda: self._sync_capsule(animate=False))

    def _ensure_group_for_key(self, key: str):
        """当前路由所属分组永远可见，避免收起后找不到当前页。"""
        title = self._group_for_key(key)
        if title and not self.group_expanded(title):
            self._set_group_expanded(title, True, animate=True)

    # ---- E1-04 浮出菜单 ----
    def _open_group_flyout(self, title: str, trigger=None):
        if self._expanded or title not in self._group_items:
            return None
        trigger = trigger or self._group_triggers.get(title)
        entries = self._group_items[title]
        if trigger is None or not entries:
            return None
        self._close_flyout(immediate=True)
        flyout = ShellFlyout(
            trigger,
            # U1-4：传图标源而不是已取色的 QIcon——浮出项无选中态，须按自身规则
            # 取 text2；沿用 QIcon 会把「当前路由项」的 text1 带进浮出菜单。
            [(it._key, it._text, getattr(it, '_icon_source', None)) for it in entries],
            lambda key: self._on_item_clicked(key),
            owner=self,
        )
        self._flyout = flyout
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        flyout.destroyed.connect(self._on_flyout_destroyed)
        flyout.show_at_anchor()
        trigger.setFocus()
        return flyout

    def _cancel_flyout_close(self, title: str | None = None):
        flyout = self._flyout
        if flyout is None:
            return
        if title is not None and self._group_triggers.get(title) is not flyout._trigger:
            return
        try:
            flyout.cancel_close()
        except RuntimeError:
            self._flyout = None

    def _schedule_flyout_close(self, title: str | None = None):
        flyout = self._flyout
        if flyout is None:
            return
        if title is not None and self._group_triggers.get(title) is not flyout._trigger:
            return
        try:
            flyout.schedule_close()
        except RuntimeError:
            self._flyout = None

    def _close_flyout(self, immediate: bool = False):
        flyout = self._flyout
        if flyout is None:
            return
        self._flyout = None
        try:
            flyout.close_flyout(immediate=immediate)
        except RuntimeError:
            pass
        app = QApplication.instance()
        if app is not None:
            try:
                app.removeEventFilter(self)
            except RuntimeError:
                pass
        if not immediate and flyout._trigger is not None:
            flyout._trigger.setFocus()

    def _on_flyout_closed(self, flyout):
        if self._flyout is flyout:
            self._flyout = None
        app = QApplication.instance()
        if app is not None:
            try:
                app.removeEventFilter(self)
            except RuntimeError:
                pass

    def _on_flyout_destroyed(self):
        self._flyout = None

    # ---- E1-05 可调宽度 ----
    def apply_nav_width_px(self, target_px: int, persist: bool = True):
        if not self._expanded:
            return
        logical = round(ui_tokens.logical_width(target_px))
        logical = max(NAV_WIDTH_MIN, min(NAV_WIDTH_MAX, logical))
        self._nav_width = logical
        self._width_min_anim.stop()
        self._width_max_anim.stop()
        self.setFixedWidth(px(logical))
        self.updateGeometry()
        parent = self.parentWidget()
        if parent is not None and parent.layout() is not None:
            parent.layout().activate()
        self._sync_capsule(animate=False)
        if persist:
            self._write_config('nav_width', logical)

    def persist_nav_width(self):
        if self._nav_width is not None:
            self._write_config('nav_width', self._nav_width)

    # ---- E1-06 拖拽排序 ----
    def _begin_drag(self, item: ShellNavItem):
        if self._drag_item is not None or not getattr(item, '_draggable', True):
            return None
        layout = item.parentWidget().layout()
        index = layout.indexOf(item)
        if index < 0:
            return None
        pixmap = item.grab()
        placeholder = ShellDragPlaceholder(item.height(), item.parentWidget())
        self._drag_original_items = list(self._items)
        layout.removeWidget(item)
        layout.insertWidget(index, placeholder)
        item.hide()
        th = materials.palette()
        ar, ag, ab = th['accent_rgb']
        shadow = QGraphicsDropShadowEffect(item)
        shadow.setBlurRadius(px(12))
        shadow.setColor(QColor(ar, ag, ab, 120))
        shadow.setOffset(0, px(2))
        item.setGraphicsEffect(shadow)
        mime = QMimeData()
        mime.setData(NAV_MIME, item._key.encode('utf-8'))
        drag = QDrag(item)
        drag.setMimeData(mime)
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(item.width() // 2, item.height() // 2))
        self._drag_item = item
        self._drag_placeholder = placeholder
        self._drag_shadow = shadow
        return drag

    def _clear_drag_animations(self):
        for anim in self._drag_animations:
            try:
                anim.stop()
            except RuntimeError:
                pass
        self._drag_animations = []

    def _placeholder_target(self):
        placeholder = self._drag_placeholder
        if placeholder is None:
            return None
        layout = placeholder.parentWidget().layout()
        index = layout.indexOf(placeholder)
        for pos in range(index + 1, layout.count()):
            widget = layout.itemAt(pos).widget()
            if isinstance(widget, ShellNavItem) and widget is not self._drag_item:
                return widget
        return None

    def _move_placeholder(self, global_pos: QPoint):
        item = self._drag_item
        placeholder = self._drag_placeholder
        if item is None or placeholder is None:
            return
        layout = placeholder.parentWidget().layout()
        siblings = [layout.itemAt(i).widget() for i in range(layout.count())]
        siblings = [w for w in siblings
                    if isinstance(w, ShellNavItem) and w is not item]
        centers = [(w.mapToGlobal(QPoint(0, w.height() // 2)).y(), w) for w in siblings]
        target = next((w for y, w in centers if global_pos.y() < y), None)
        target_index = layout.indexOf(target) if target is not None else layout.count()
        if target_index == layout.indexOf(placeholder):
            return
        before = {id(w): w.pos() for w in siblings}
        self._clear_drag_animations()
        layout.removeWidget(placeholder)
        layout.insertWidget(target_index, placeholder)
        layout.activate()
        if reduced_motion():
            return
        for widget in siblings:
            old = before.get(id(widget))
            new = widget.pos()
            if old is None or old == new:
                continue
            widget.move(old)
            anim = QPropertyAnimation(widget, b'pos', widget)
            anim.setDuration(SHELL_MOTION['reorder'])
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.setStartValue(old)
            anim.setEndValue(new)
            anim.start()
            self._drag_animations.append(anim)

    def _commit_drag(self, accepted: bool):
        item = self._drag_item
        placeholder = self._drag_placeholder
        if item is None or placeholder is None:
            return
        layout = placeholder.parentWidget().layout()
        index = layout.indexOf(placeholder)
        target = self._placeholder_target()
        target_key = target._key if target is not None else None
        target_group = self._group_title_of_item(target) if target is not None else None
        if (accepted and target_key and target_key != item._key
                and target_group == self._group_title_of_item(item)):
            new_items = [it for it in self._items if it is not item]
            insert_at = next((i for i, it in enumerate(new_items)
                              if it._key == target_key), len(new_items))
            new_items.insert(insert_at, item)
            self._items = new_items
        else:
            self._items = list(self._drag_original_items)
        layout.removeWidget(placeholder)
        layout.insertWidget(index, item)
        item.show()
        item.setGraphicsEffect(None)
        placeholder.deleteLater()
        self._clear_drag_animations()
        self._drag_item = None
        self._drag_placeholder = None
        self._drag_shadow = None
        self._sync_group_heights()
        self._sync_capsule(animate=False)
        self._write_config('nav_order', [it._key for it in self._items])

    def _move_item_by_key(self, key: str, step: int):
        """Ctrl+↑/↓ 键盘替代：固定项不可越过，成功写回 nav_order。"""
        item = next((it for it in self._items if it._key == key), None)
        if item is None or not getattr(item, '_draggable', True):
            return False
        group = self._group_title_of_item(item)
        peers = [it for it in self._items if self._group_title_of_item(it) == group]
        index = peers.index(item)
        cursor = index + step
        other = None
        while 0 <= cursor < len(peers):
            candidate = peers[cursor]
            if not getattr(candidate, '_draggable', True):
                return False
            other = candidate
            break
        if other is None:
            return False
        layout = item.parentWidget().layout()
        item_index = layout.indexOf(item)
        other_index = layout.indexOf(other)
        layout.removeWidget(item)
        layout.insertWidget(other_index if step < 0 else other_index + 1, item)
        self._items.remove(item)
        at = next((i for i, it in enumerate(self._items) if it is other), len(self._items))
        self._items.insert(at if step < 0 else at + 1, item)
        self._sync_group_heights()
        self._sync_capsule(animate=False)
        self._write_config('nav_order', [it._key for it in self._items])
        return True

    def restore_order(self, order):
        """启动时按 appearance.nav_order 回读，只调整视觉顺序，不动路由表。"""
        if not isinstance(order, list):
            return False
        by_key = {it._key: it for it in self._items}
        ordered = [by_key[key] for key in order if key in by_key]
        ordered += [it for it in self._items if it not in ordered]
        if [it._key for it in ordered] == [it._key for it in self._items]:
            return False
        self._items = ordered
        for title, stack in self._group_stacks.items():
            group_items = [it for it in ordered if self._group_title_of_item(it) == title]
            layout = stack.layout()
            for item in group_items:
                layout.removeWidget(item)
            for item in group_items:
                layout.addWidget(item)
        self._sync_group_heights()
        self._sync_capsule(animate=False)
        return True

    # ---- 状态 ----
    def set_current(self, key: str, animate: bool = True):
        self._current_key = key
        self._ensure_group_for_key(key)
        for item in self._items:
            item.setChecked(item._key == key)
        QTimer.singleShot(0, lambda: self._sync_capsule(animate=animate))

    def set_expanded(self, expanded: bool, animate: bool = True):
        """双态切换（W1.2）。

        展开 240 / 收起 64：minimumWidth 与 maximumWidth 走双
        ``QPropertyAnimation``（260ms OutCubic），hBoxLayout 按被夹住的
        widget 宽度自动联动主内容，无需额外动画。动画期间宽度严格落在
        (64, 240) 开区间内；reduced_motion 或未 show 的控件直接到位
        （保住"立即到位"的既有功能契约）。
        """
        self._expanded = bool(expanded)
        for item in self._items:
            item.set_expanded(self._expanded)
        for item in self._bottom_items:
            item.set_expanded(self._expanded)
        for _title, label in self._groups:
            label.setVisible(self._expanded)
        self._sync_flyout_triggers()
        if self._resize_handle is not None:
            self._resize_handle.setVisible(self._expanded)
            self._resize_handle.raise_()
        if getattr(self, '_brand', None) is not None:
            self._brand.set_expanded(self._expanded)
        target = self.width_hint()
        self._width_min_anim.stop()
        self._width_max_anim.stop()
        instant = reduced_motion() or not animate or not self.isVisible()
        if instant:
            # setFixedWidth 同时压住 min/max，真实宽度严格等于双态 token。
            self.setFixedWidth(target)
        else:
            start = self.width()
            for anim, end in ((self._width_min_anim, target), (self._width_max_anim, target)):
                anim.setDuration(0 if reduced_motion() else SHELL_MOTION['sidebar'])
                anim.setStartValue(start)
                anim.setEndValue(end)
                anim.start()
        self._sync_capsule(animate=False)
        self.updateGeometry()

    def is_expanded(self) -> bool:
        return self._expanded

    def width_hint(self) -> int:
        # ui.tokens.set_interface_scale 会把 NAV_EXPAND_WIDTH/NAV_COLLAPSED_WIDTH
        # 更新为已缩放值；这里直接读模块属性，避免 SHELL_WIDTH 在 import 时固化
        # 基准值后，125%/150% 缩放联动失效。
        # E1-05：展开态若用户拖过手柄（或配置里有 nav_width），按 px() 语义接管。
        if self._expanded and getattr(self, '_nav_width', None):
            return px(self._nav_width)
        return int(ui_tokens.NAV_EXPAND_WIDTH if self._expanded else ui_tokens.NAV_COLLAPSED_WIDTH)

    def sizeHint(self):
        """布局分配宽度必须取双态宽度，而非 QWidget 默认 sizeHint（实测只有 136px）。"""
        rows = getattr(self, '_rows', None)
        height = rows.sizeHint().height() if rows is not None else 0
        return QSize(self.width_hint(), height)

    def minimumSizeHint(self):
        """折叠态也必须压住子布局的隐式最小宽度（实测回落 122px），否则收起不到 64px。"""
        rows = getattr(self, '_rows', None)
        height = rows.minimumSizeHint().height() if rows is not None else 0
        return QSize(self.width_hint(), height)

    def _sync_capsule(self, animate: bool = True):
        target = next((it for it in self._items if it._key == self._current_key), None)
        if target is None:
            self._capsule.hide()
            return
        try:
            top_left = target.mapTo(self._rows, target.rect().topLeft())
        except (RuntimeError, AttributeError):
            return
        inset = px(SHELL_SPACE['xs'])
        # 左右内缩统一 inset(8px)：x=8，w=rows.width()-16，高=目标项高(40)。
        # 旧实现左右各外扩 inset//2(4px) 并兜底 collapsed 宽度，导致胶囊压到分组标题列。
        rect = QRect(
            inset,
            top_left.y(),
            max(inset, self._rows.width() - inset * 2),
            target.height(),
        )
        self._capsule.move_to(rect, animate=animate)

    # ---- 事件 ----
    def showEvent(self, event):
        super().showEvent(event)
        # 首帧显示后 rows 才拿到真实几何：补同步胶囊，避免 set_current 的
        # QTimer.singleShot(0) 在窗口未 show 时丢首帧导致启动无选中（G01）。
        self._sync_capsule(animate=False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 宽度变化（窗口缩放 / 双态切换）时指示器立即跟随新几何，避免错位。
        self._sync_capsule(animate=False)
        if self._resize_handle is not None:
            self._resize_handle.setGeometry(self.width() - px(4), 0, px(4), self.height())
            self._resize_handle.raise_()

    def eventFilter(self, obj, event):
        flyout = getattr(self, '_flyout', None)
        if flyout is not None and event.type() in (QEvent.MouseButtonPress,
                                                   QEvent.ApplicationDeactivate):
            try:
                if event.type() == QEvent.ApplicationDeactivate:
                    self._close_flyout(immediate=True)
                elif (not flyout.isAncestorOf(obj)
                      and obj is not flyout._trigger
                      and not flyout._trigger.isAncestorOf(obj)):
                    self._close_flyout(immediate=True)
            except RuntimeError:
                self._flyout = None
        return super().eventFilter(obj, event)

    def dragEnterEvent(self, event):
        if self._drag_item is not None and event.mimeData().hasFormat(NAV_MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._drag_item is None or not event.mimeData().hasFormat(NAV_MIME):
            event.ignore()
            return
        self._move_placeholder(QCursor.pos())
        event.acceptProposedAction()

    def dropEvent(self, event):
        data = event.mimeData().data(NAV_MIME)
        key = bytes(data).decode('utf-8', 'ignore') if data else ''
        accepted = (self._drag_item is not None and key == self._drag_item._key)
        self._commit_drag(accepted)
        event.acceptProposedAction() if accepted else event.ignore()

    def dragLeaveEvent(self, event):
        event.ignore()

    def refresh_theme(self):
        self._capsule.update()
        for item in self._items:
            item.refresh_theme()
        for item in self._bottom_items:
            item.refresh_theme()
        for _title, header in self._groups:
            if hasattr(header, 'refresh_theme'):
                header.refresh_theme()
            else:
                header.style().polish(header)
                header.update()
        if getattr(self, '_brand', None) is not None:
            self._brand.refresh_theme()
        self.style().polish(self)
        self.update()
