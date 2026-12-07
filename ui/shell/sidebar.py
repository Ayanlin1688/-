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

from PyQt5.QtCore import Qt, QRect, QSize, QEasingCurve, QPropertyAnimation, pyqtProperty, pyqtSignal, QTimer
from PyQt5.QtGui import QColor, QPainter, QFont, QPen, QFontMetrics
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QToolButton, QSizePolicy

from .. import materials, tokens as ui_tokens
from ..motion import reduced_motion
from ..tokens import px
from .tokens import SHELL_SPACE, SHELL_RADIUS, SHELL_FONT, SHELL_MOTION, SHELL_WIDTH
from .brand import ShellBrandRow


class ShellNavItem(QToolButton):
    """单个导航行：图标 + 文字，折叠态只留图标并居中。

    自绘三态（R09/R14）：hover 提亮 / press 下沉 / 选中字重 600 + 焦点环（G14）。
    不调用 ``super().paintEvent``——QFluentWidgets 全局 QSS 会把 QToolButton
    画成带边框的方块；这里需要的是无边框、透明底、胶囊之上的行为。
    """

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
        if icon is not None:
            # FluentIcon 枚举与 QIcon 都接受：qfluentwidgets 的枚举需 .icon() 转换。
            self.setIcon(icon.icon() if hasattr(icon, 'icon') else icon)
        self.setText(text)
        self.setToolTip(text)
        self.setAccessibleName(text)
        self._selected = False
        self._hover_level = 0.0
        self._press_level = 0.0
        self._hover_anim = QPropertyAnimation(self, b'hoverLevel', self)
        self._hover_anim.setDuration(SHELL_MOTION['hover'])
        self._hover_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._press_anim = QPropertyAnimation(self, b'pressLevel', self)
        self._press_anim.setDuration(SHELL_MOTION['press'])
        self._press_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._apply_font()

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
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._animate_level(self._press_anim, 'pressLevel', 0.0)
        super().mouseReleaseEvent(event)

    # ---- 状态与绘制 ----
    def _apply_font(self):
        """选中态字重 600 + text1，未选中 Normal(400) + text2（R09，不只靠颜色）。"""
        font = QFont(self.font())
        font.setPixelSize(px(SHELL_FONT['body'][0]))
        font.setWeight(QFont.DemiBold if self._selected else QFont.Normal)
        self.setFont(font)

    def setChecked(self, checked):
        self._selected = bool(checked)
        self._apply_font()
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
        if self._expanded:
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
        else:
            if not icon.isNull():
                side = px(SHELL_WIDTH['nav_row']) - px(SHELL_SPACE['sm']) * 2
                pm = icon.pixmap(side, side)
                painter.drawPixmap((self.width() - pm.width()) // 2,
                                   (self.height() - pm.height()) // 2, pm)

    def set_expanded(self, expanded: bool):
        self._expanded = bool(expanded)
        if expanded:
            self.setText(self._text)
            self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        else:
            self.setText('')
            self.setToolTip(self._text)
            self.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self._apply_font()
        self.updateGeometry()
        self.update()

    def refresh_theme(self):
        self._apply_font()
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
        self.setToolTip(self._text)
        self.setAccessibleName(self._text)
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if self._expanded
                                else Qt.ToolButtonIconOnly)
        self._apply_font()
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

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('shellSideBar')
        self.setMinimumWidth(px(SHELL_WIDTH['collapsed']))
        self._expanded = False
        self._items: list[ShellNavItem] = []
        self._bottom_items: list[ShellFooterItem] = []
        self._groups: list[tuple[str, QWidget]] = []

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

    # ---- 构建 ----
    def add_group(self, title: str):
        """分组标题：展开态显示，折叠态隐藏。"""
        label = QWidget(self._rows)
        label.setObjectName('shellNavGroup_' + title)
        label.setProperty('shellGroup', True)
        lay = QHBoxLayout(label)
        lay.setContentsMargins(px(SHELL_SPACE['sm']), 0, px(SHELL_SPACE['xs']), 0)
        lay.setSpacing(0)
        from PyQt5.QtWidgets import QLabel
        text = QLabel(title, label)
        text.setObjectName('shellNavGroupLabel')
        font = QFont(text.font())
        font.setPixelSize(px(SHELL_FONT['overline'][0]))
        font.setBold(True)
        text.setFont(font)
        lay.addWidget(text, 1)
        label.setFixedHeight(px(SHELL_WIDTH['group_header']))
        label.setVisible(self._expanded)
        self._rows_layout.addWidget(label)
        self._groups.append((title, label))
        return label

    def add_item(self, key: str, text: str, icon=None) -> ShellNavItem:
        item = ShellNavItem(key, text, icon, expanded=self._expanded, parent=self._rows)
        item.clicked.connect(lambda _checked=False, k=key: self._on_item_clicked(k))
        self._items.append(item)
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

    # ---- 状态 ----
    def set_current(self, key: str, animate: bool = True):
        self._current_key = key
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

    def refresh_theme(self):
        self._capsule.update()
        for item in self._items:
            item.refresh_theme()
        for item in self._bottom_items:
            item.refresh_theme()
        if getattr(self, '_brand', None) is not None:
            self._brand.refresh_theme()
        self.style().polish(self)
        self.update()
