"""W1.7 侧栏品牌区：logo + 短名 + 折叠入口。

展开态（240px）h=56：logo 24 + 「LIN AIGC」短名 + 矢量 chevron（向左）；
折叠态（64px）竖排 logo 与 chevron（向右）。折叠按钮热区恒为 32×32，
tooltip / accessibleName 在「收起侧栏 / 展开侧栏」间切换（走 tr，R11）。
v3.8.5 R2：chevron 由字符改为 QPainterPath 矢量绘制，与分组箭头共用
``components.brand_widgets.draw_chevron``，零字符渲染。

按 HIG `sidebars.md › Desktop (macOS)`：底部只放非关键入口——本行位于
侧栏顶部，只承载品牌与折叠控件，不承载任何关键操作。logo 用真实品牌图
``components.brand_widgets.logo_pixmap(px(24))``，短名以 QLabel 承载并给
品牌行本体 setAccessibleName('LIN AIGC')，读屏可达（R11）。

颜色全部取 ``ui.materials.palette()``，零硬编码色值（test_no_hex_literals）。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, QRect, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QFontMetrics
from PyQt5.QtWidgets import QWidget, QLabel

from .. import materials
from ..tokens import px
from .tokens import SHELL_SPACE, SHELL_FONT, SHELL_METRIC
from core.i18n import tr


class ShellBrandRow(QWidget):
    """侧栏品牌行：展开横排 logo+短名+折叠箭头，折叠竖排 logo+箭头。"""

    toggleRequested = pyqtSignal()

    def __init__(self, expanded: bool = True, parent=None):
        super().__init__(parent)
        self.setObjectName('shellBrandRow')
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setFixedHeight(px(56))
        self._expanded = bool(expanded)
        # 审核 12-07：logo 用真实品牌图（R2：512px 源，2× DPR），不再画纯色圆占位。
        from ..components.brand_widgets import ChevronToggleButton, logo_pixmap
        self._logo = logo_pixmap(px(24))
        self._logo_size = px(24)
        # 折叠态 logo 高 20（y=4..24），按钮高 28（y=28..56），两者不重叠。
        self._logo_h_collapsed = px(20)

        # 品牌短名用真实 QLabel 承载，读屏可达；自绘文本拿不到 accessibleName。
        self._name = QLabel('LIN AIGC', self)
        self._name.setObjectName('shellBrandName')
        self.setAccessibleName('LIN AIGC')
        self._name_font = QFont(self._name.font())
        self._name_font.setPixelSize(px(SHELL_FONT['body'][0]))
        self._name_font.setWeight(QFont.DemiBold)
        self._name.setFont(self._name_font)

        # R2：自绘矢量 chevron 按钮，热区恒 32×32（含折叠态），没有字符文本。
        self._toggle = ChevronToggleButton(self)
        self._toggle.setObjectName('shellBrandToggle')
        self._hit = px(SHELL_METRIC['chevron_hit'])
        self._toggle.clicked.connect(self.toggleRequested)

        self.set_expanded(self._expanded)

    def set_expanded(self, expanded: bool):
        """切换横排/竖排：logo、短名、折叠按钮几何与文案随态更新。"""
        self._expanded = bool(expanded)
        if self._expanded:
            tip = tr('收起侧栏')
            lx = px(SHELL_SPACE['xs'])
            ly = (self.height() - self._logo_size) // 2
            self._name.show()
            name_x = lx + self._logo_size + px(SHELL_METRIC['icon_text_gap'])
            name_w = max(0, self.width() - name_x - self._hit - px(SHELL_SPACE['sm']))
            self._name.setGeometry(name_x, 0, name_w, self.height())
            self._name.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            # T3：展开动画途中品牌行仍只有 64px，name_w 会是 0；此时先不显示，
            # 等 resize 到够宽再出字（resizeEvent 会重跑本方法）。
            self._name.setVisible(name_w >= self._name.sizeHint().width())
            x = self.width() - self._hit - px(SHELL_SPACE['xs'])
            y = (self.height() - self._hit) // 2
        else:
            tip = tr('展开侧栏')
            lx = (self.width() - self._logo_h_collapsed) // 2
            ly = px(SHELL_SPACE['xxs'])
            self._name.hide()
            x = (self.width() - self._hit) // 2
            y = self.height() - self._hit
        self._logo_geometry = (lx, ly)
        self._toggle.setFixedSize(self._hit, self._hit)
        self._toggle.setGeometry(max(0, x), max(0, y), self._hit, self._hit)
        # 0° 向下：+90° 左向（收起侧栏），-90° 右向（展开侧栏）。
        # 字符渲染已删除；绘制统一走 brand_widgets.draw_chevron。
        self._toggle.set_rotation(90.0 if self._expanded else -90.0)
        self._toggle.setToolTip(tip)
        self._toggle.setAccessibleName(tip)
        self.updateGeometry()
        self.update()

    def logo_geometry(self) -> QRect:
        """logo 在品牌行父坐标系下的几何，供双态不重叠断言。"""
        lx, ly = getattr(self, '_logo_geometry', (0, 0))
        size = self._logo_size if self._expanded else self._logo_h_collapsed
        return QRect(lx, ly, size, size)

    def toggle_geometry(self) -> QRect:
        """折叠按钮几何；与 logo_geometry() 同坐标系。"""
        return self._toggle.geometry()

    def is_expanded(self) -> bool:
        return self._expanded

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.set_expanded(self._expanded)

    def paintEvent(self, event):
        """绘制真实 logo 位图；短名由 QLabel 承载，不再自绘文字。"""
        if self.width() <= 0 or self.height() <= 0 or self._logo.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = self.logo_geometry()
        if rect.width() <= 0 or rect.height() <= 0:
            return
        painter.drawPixmap(rect, self._logo)

    def refresh_theme(self):
        fg = QColor(materials.palette()['text1'])
        # chevron 按钮自绘取 palette，不能再铺 QSS 底色/边框（会盖住 hover 圆角底）。
        self._toggle.update()
        self._name.setStyleSheet('color: %s; background: transparent;' % fg.name())
        self.update()
