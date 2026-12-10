"""W4.6 设置页子导航：左侧纵向 / 窄屏横向，复用玻璃组件的滑动胶囊。

设计来源：DESIGN_EXTRACT.md R16 与 settings.md › Desktop (macOS)。
- 纵向固定 200px 宽；横向固定 56px 高、宽度不固定；
- 选中项字重 600 + text1，未选中 text2；
- 选中胶囊由 ``ui.components.glass_surface.SlidingIndicator`` 提供，
  240ms OutCubic、reduced_motion 0ms、快速连点自动 stop 旧动画；
- **容器透明（P4）**：旧实现自带 surface.card.subtle 白卡（r=12），与外层内容
  大卡片（r=16）叠成两层白卡、且内层半径小于外层形成半径断层。现在容器不画
  底与描边，只保留条目 + 滑动胶囊；层级收敛为「外层容器 + 行卡」两级；
- 条目 hover/press/焦点环由 ``_SubNavButton`` 自绘，不依赖容器底；
- 颜色全部取 ``ui.materials.palette()`` / ``is_light()``，零硬编码色值。
"""
from __future__ import annotations

from PyQt5.QtCore import QEvent, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PyQt5.QtWidgets import (
    QBoxLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget, QWIDGETSIZE_MAX,
)

from .. import materials
from ..components.glass_surface import SlidingIndicator
from ..tokens import px
from .tokens import HIT_MIN, SHELL_FONT, SHELL_MOTION, SHELL_RADIUS, SHELL_SPACE, SHELL_WIDTH

from qfluentwidgets import CaptionLabel


class _SubNavButton(QPushButton):
    """无边框透明导航项：自绘 hover/press、焦点环与文字，避免全局 QSS 方块。"""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName('settingsSubNavItem')
        self.setCheckable(True)
        self.setAutoExclusive(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(px(max(SHELL_WIDTH['nav_row'], HIT_MIN)))
        self._hovered = False
        self._pressed = False
        self._horizontal = False
        self._refresh_rail_property(False)
        self._apply_font()

    def _refresh_rail_property(self, active: bool):
        """兼容既有 rail QSS 与测试：bool 值 + 强制 unpolish/polish。"""
        self.setProperty('railActive', bool(active))
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def _apply_font(self):
        font = QFont(self.font())
        font.setPixelSize(px(SHELL_FONT['body'][0]))
        font.setWeight(QFont.DemiBold if self.isChecked() else QFont.Normal)
        self.setFont(font)

    def setChecked(self, checked):  # noqa: N802 - Qt slot 名保持原样
        super().setChecked(bool(checked))
        self._refresh_rail_property(bool(checked))
        self._apply_font()
        self.update()

    def set_horizontal(self, horizontal: bool):
        self._horizontal = bool(horizontal)
        # D4：横向模式下条目保持自然宽度（不 Elide/不压缩），由外层 QScrollArea
        # 提供横向滚动；末项「定时执行」因此不会被裁切。纵向仍 Expanding 贴左。
        if self._horizontal:
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        else:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.updateGeometry()
        self.update()

    def enterEvent(self, event: QEvent):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent):
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._pressed = True
        self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        if self.width() <= 0 or self.height() <= 0:
            return
        th = materials.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect()
        radius = min(rect.height() / 2.0, px(SHELL_RADIUS['control']))

        ink = th['ink']
        level = (12 if self._hovered else 0) + (10 if self._pressed else 0)
        if level:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(ink[0], ink[1], ink[2], level))
            painter.drawRoundedRect(rect, radius, radius)

        if self.hasFocus():
            painter.setPen(QPen(QColor(th['accent']), 1, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)

        fg = QColor(th['text1'] if self.isChecked() else th['text2'])
        painter.setPen(fg)
        painter.setFont(self.font())
        margin = px(SHELL_SPACE['sm'] if self._horizontal else SHELL_SPACE['xs'])
        text_rect = rect.adjusted(margin, 0, -margin, 0)
        flags = Qt.AlignCenter if self._horizontal else (Qt.AlignLeft | Qt.AlignVCenter)
        if self._horizontal:
            # D4：横向模式整项完整绘制，不因父容器收缩而 Elide 掉末项文字。
            painter.drawText(text_rect, flags, self.text())
        else:
            text = QFontMetrics(self.font()).elidedText(self.text(), Qt.ElideRight, text_rect.width())
            painter.drawText(text_rect, flags, text)


class SettingsSubNav(QWidget):
    """设置页子导航。公开接口见各方法 docstring。"""

    itemChecked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('settingsSubNav')
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAutoFillBackground(False)

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        # 尾部弹性空间：条目保持自然尺寸、贴顶/贴左，不被额外空间拉开。
        self._layout.addStretch(1)
        self._buttons: dict[str, _SubNavButton] = {}
        self._headers: list[CaptionLabel] = []
        self._checked_key = ''
        self._orientation = 'vertical'

        # 视觉覆盖层：复用共享组件，不自行实现指示器动画与圆角。
        self._indicator = SlidingIndicator(self, duration=SHELL_MOTION['indicator'])
        self._indicator.hide()
        self._apply_style()

    # ---- 条目管理 ----
    def add_entry(self, key: str, text: str):
        """新增一项；key 唯一，text 由调用方 tr() 后传入。"""
        if key in self._buttons:
            return self._buttons[key]
        button = _SubNavButton(text, self)
        button.setObjectName('subnav_' + key)
        button.setText(text)
        button.setToolTip(text)
        button.setAccessibleName(text)
        button.clicked.connect(lambda _checked=False, k=key: self.set_checked(k, True))
        self._buttons[key] = button
        self._layout.insertWidget(max(0, self._layout.count() - 1), button)
        self._apply_style()
        return button

    def add_header(self, text: str):
        """新增 CaptionLabel 分组标题；宽屏显示、窄屏（horizontal）隐藏。"""
        header = CaptionLabel(self)
        header.setObjectName('subnavHeader_%d' % len(self._headers))
        header.setText(text or '')
        self._headers.append(header)
        self._layout.insertWidget(max(0, self._layout.count() - 1), header)
        self._apply_style()
        return header

    def set_checked(self, key: str, animate: bool = True):
        """选中 key（其余取消）、刷新字重与胶囊，并发射 itemChecked。"""
        button = self._buttons.get(key)
        if button is None:
            return
        for item_key, item in self._buttons.items():
            item.setChecked(item_key == key)
        self._checked_key = key
        # R1：胶囊只认 entry key，header 从不参与定位；先落 key 再定位，
        # 保证 _move_indicator 读到的目标与 checked 项严格一致。
        self._move_indicator(bool(animate))
        self.itemChecked.emit(key)

    def indicator_target_key(self) -> str:
        """胶囊当前应定位到的 entry key（= _checked_key）；header 不会返回。"""
        return self._checked_key

    def indicator_geometry(self):
        """胶囊在父坐标系下的几何，供「checked 项 == 指示器目标」断言。"""
        return self._indicator.geometry()

    def checked_key(self) -> str:
        """当前选中 key；无选中时返回空串。"""
        return self._checked_key

    def button(self, key: str):
        """按 key 取按钮，供外部读属性。"""
        return self._buttons.get(key)

    def buttons(self) -> dict:
        """返回 key → 按钮映射（key 即中文显示文本）。"""
        return self._buttons

    def entries(self) -> dict:
        """兼容 _rail_buttons：返回按显示文本索引的有序按钮映射。"""
        return {button.text(): button for button in self._buttons.values()}

    def button_by_key(self, key: str):
        """按英文/内部 key 取按钮（兼容旧调用）。"""
        return self._buttons.get(key)

    def set_entry_text(self, key: str, text: str):
        """语言切换时更新条目文本。"""
        button = self._buttons.get(key)
        if button is None:
            return
        button.setText(text)
        button.setToolTip(text)
        button.setAccessibleName(text)

    # ---- 方向 ----
    def horizontal_content_width(self) -> int:
        """D4：横向模式全部条目的自然宽度之和（含间距与内边距）。

        用于给外层 QScrollArea 提供真实的横向滚动范围，保证末项可达。
        """
        margins = self._layout.contentsMargins()
        spacing = max(0, self._layout.spacing())
        widths = [b.sizeHint().width() for b in self._buttons.values()]
        if not widths:
            return 0
        return int(sum(widths) + spacing * (len(widths) - 1)
                   + margins.left() + margins.right())

    def set_orientation(self, orientation: str):
        """'vertical' 固定 200px 宽，'horizontal' 固定 56px 高、内容宽触发滚动。"""
        if orientation not in ('vertical', 'horizontal'):
            return
        self._orientation = orientation
        if orientation == 'vertical':
            self._layout.setDirection(QBoxLayout.TopToBottom)
            width = px(200)
            self.setMinimumWidth(width)
            self.setMaximumWidth(width)
            self.setMinimumHeight(0)
            self.setMaximumHeight(QWIDGETSIZE_MAX)
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        else:
            self._layout.setDirection(QBoxLayout.LeftToRight)
            height = px(56)
            self.setMinimumHeight(height)
            self.setMaximumHeight(height)
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            self.setMaximumWidth(QWIDGETSIZE_MAX)
        # D4：先把条目切到横向（Fixed 策略/不 Elide），再据此计算内容总宽。
        self._apply_style()
        if orientation == 'horizontal':
            # minimumWidth=内容总宽，撑出滚动范围（末项「定时执行」可达）。
            self.setMinimumWidth(self.horizontal_content_width())
        checked = self._buttons.get(self._checked_key)
        if checked is not None:
            self._move_indicator(False)

    def orientation(self) -> str:
        """当前方向：'vertical' 或 'horizontal'。"""
        return self._orientation

    # ---- 外观与几何 ----
    def _apply_style(self):
        """按当前主题与方向刷新容器/条目外观；构造与方向切换都会调用。"""
        margin = px(SHELL_SPACE['xs'])
        self._layout.setContentsMargins(margin, margin, margin, margin)
        self._layout.setSpacing(px(SHELL_SPACE['xxs']))
        horizontal = self._orientation == 'horizontal'
        for button in self._buttons.values():
            button.set_horizontal(horizontal)
        for header in self._headers:
            header.setVisible(not horizontal)
        if horizontal and self._buttons:
            # D4：字体/语言/缩放导致 sizeHint 变化后同步刷新内容总宽。
            content_width = self.horizontal_content_width()
            if content_width > 0:
                self.setMinimumWidth(content_width)
        self.update()

    def _move_indicator(self, animate: bool = True):
        """只按 ``_checked_key`` 取 entry 定位；分组标题永不作为胶囊目标。"""
        button = self._buttons.get(self._checked_key)
        if button is None:
            self._indicator.hide()
            return
        self._layout.activate()
        rect = button.geometry()
        if rect.width() <= 0 or rect.height() <= 0:
            self.adjustSize()
            self._layout.activate()
            rect = button.geometry()
        if rect.width() > 0 and rect.height() > 0:
            self._indicator.move_to(rect, animate)
            self._indicator.raise_()

    def showEvent(self, event):
        super().showEvent(event)
        # 构造期布局可能尚未定型：首帧显示后按 key 重新对齐一次，
        # 避免胶囊停在分组标题上（R1 修正 2）。
        self._move_indicator(False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._move_indicator(False)

    def paintEvent(self, event):
        """P4：容器透明——不画白卡底与描边，避免与外层内容大卡片叠成两层。

        选中态由 ``SlidingIndicator`` 胶囊提供、hover/press 由条目自绘，
        因此容器不再需要任何底。保留方法体为空实现，方便后续按需加分隔线。
        """
        return
