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

from PyQt5.QtCore import Qt, QRect, QSize, QEasingCurve, QPropertyAnimation, pyqtSignal, QTimer
from PyQt5.QtGui import QColor, QPainter, QFont
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QToolButton, QSizePolicy

from .. import materials, tokens as ui_tokens
from ..motion import reduced_motion
from ..tokens import px
from .tokens import SHELL_SPACE, SHELL_RADIUS, SHELL_FONT, SHELL_MOTION, SHELL_WIDTH


class ShellNavItem(QToolButton):
    """单个导航行：图标 + 文字，折叠态只留图标并居中。"""

    def __init__(self, key: str, text: str, icon=None, expanded: bool = True, parent=None):
        super().__init__(parent)
        self._key = key
        self._text = text
        self._expanded = expanded
        self.setObjectName('shellNavItem_' + key)
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(px(SHELL_WIDTH['nav_row']))
        if icon is not None:
            # FluentIcon 枚举与 QIcon 都接受：qfluentwidgets 的枚举需 .icon() 转换。
            self.setIcon(icon.icon() if hasattr(icon, 'icon') else icon)
        self.setText(text)
        self.setToolTip(text)
        self.setAccessibleName(text)
        self._apply_font()

    def _apply_font(self):
        font = QFont(self.font())
        font.setPixelSize(px(SHELL_FONT['body'][0]))
        self.setFont(font)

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

    def refresh_theme(self):
        self._apply_font()
        self.style().polish(self)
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
            self.raise_()
            return
        self._anim.setStartValue(self.geometry())
        self._anim.setEndValue(rect)
        self._anim.start()
        self.show()
        self.raise_()

    def paintEvent(self, event):
        if self.width() <= 0 or self.height() <= 0:
            return
        th = materials.palette()
        ar, ag, ab = th['accent_rgb']
        alpha = 58 if th.get('light') else 74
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

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('shellSideBar')
        self.setMinimumWidth(px(SHELL_WIDTH['collapsed']))
        self._expanded = False
        self._items: list[ShellNavItem] = []
        self._groups: list[tuple[str, QWidget]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._rows = QWidget(self)
        self._rows.setObjectName('shellNavRows')
        self._rows_layout = QVBoxLayout(self._rows)
        self._rows_layout.setContentsMargins(px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']), px(SHELL_SPACE['xs']))
        self._rows_layout.setSpacing(px(SHELL_SPACE['xxs']))
        self._rows_layout.setAlignment(Qt.AlignTop)
        root.addWidget(self._rows, 1)

        self._capsule = ShellCapsule(self._rows)
        self._capsule.lower()
        self._current_key = None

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

    def _on_item_clicked(self, key: str):
        self.set_current(key)
        self.routeRequested.emit(key)

    # ---- 状态 ----
    def set_current(self, key: str, animate: bool = True):
        self._current_key = key
        for item in self._items:
            item.setChecked(item._key == key)
        QTimer.singleShot(0, lambda: self._sync_capsule(animate=animate))

    def set_expanded(self, expanded: bool):
        """双态切换；显式把 width_hint() 固定到 widget 实际宽度，布局才会尊重该宽度。"""
        self._expanded = bool(expanded)
        for item in self._items:
            item.set_expanded(self._expanded)
        for _title, label in self._groups:
            label.setVisible(self._expanded)
        # setMinimumWidth 不足以让 hBoxLayout 按 hint 分配：展开态会被 item 文字撑到
        # ~136px。setFixedWidth 同时压住 minimum/maximum，真实宽度严格等于双态 token。
        self.setFixedWidth(self.width_hint())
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
        rect = QRect(
            max(0, top_left.x() - inset // 2),
            top_left.y(),
            max(px(SHELL_WIDTH['collapsed']) - inset, self._rows.width() - inset * 2),
            target.height(),
        )
        self._capsule.move_to(rect, animate=animate)

    # ---- 事件 ----
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 宽度变化（窗口缩放 / 双态切换）时指示器立即跟随新几何，避免错位。
        self._sync_capsule(animate=False)

    def refresh_theme(self):
        self._capsule.update()
        for item in self._items:
            item.refresh_theme()
        self.style().polish(self)
        self.update()
