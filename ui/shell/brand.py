"""W1.7 侧栏品牌区：logo + 短名 + 折叠入口。

展开态（240px）h=56：logo 24 + 「LIN AIGC」短名 + 折叠箭头（‹）；
折叠态（64px）竖排 logo 与箭头（›）。折叠按钮热区 ≥ HIT_MIN(28)，
tooltip / accessibleName 在「收起侧栏 / 展开侧栏」间切换（走 tr，R11）。

按 HIG `sidebars.md › Desktop (macOS)`：底部只放非关键入口——本行位于
侧栏顶部，只承载品牌与折叠控件，不承载任何关键操作。logo 与短名自绘，
唯一的真实子控件是折叠按钮，避免 Fluent 全局 QSS 干扰。

颜色全部取 ``ui.materials.palette()``，零硬编码色值（test_no_hex_literals）。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QFontMetrics
from PyQt5.QtWidgets import QWidget, QToolButton

from .. import materials
from ..tokens import px
from .tokens import SHELL_SPACE, SHELL_FONT, SHELL_WIDTH, HIT_MIN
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
        self._logo_size = px(24)

        self._toggle = QToolButton(self)
        self._toggle.setObjectName('shellBrandToggle')
        self._toggle.setCursor(Qt.PointingHandCursor)
        # 热区 ≥ HIT_MIN(28)；用 32 留出呼吸空间，随 px() 缩放。
        self._hit = px(max(HIT_MIN, 32))
        self._toggle.setFixedSize(self._hit, self._hit)
        self._toggle.clicked.connect(self.toggleRequested)

        self._name_font = QFont(self.font())
        self._name_font.setPixelSize(px(SHELL_FONT['body'][0]))
        self._name_font.setWeight(QFont.DemiBold)

        self.set_expanded(self._expanded)

    def set_expanded(self, expanded: bool):
        """切换横排/竖排：仅重定位折叠按钮与箭头、文案，布局自绘。"""
        self._expanded = bool(expanded)
        if self._expanded:
            arrow, tip = '‹', tr('收起侧栏')
            x = self.width() - self._hit - px(SHELL_SPACE['xs'])
            y = (self.height() - self._hit) // 2
        else:
            arrow, tip = '›', tr('展开侧栏')
            x = (self.width() - self._hit) // 2
            y = self.height() - self._hit
        self._toggle.setGeometry(max(0, x), max(0, y), self._hit, self._hit)
        self._toggle.setText(arrow)
        self._toggle.setToolTip(tip)
        self._toggle.setAccessibleName(tip)
        self.updateGeometry()
        self.update()

    def is_expanded(self) -> bool:
        return self._expanded

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.set_expanded(self._expanded)

    def paintEvent(self, event):
        """自绘 logo（accent 圆角方块）与短名；全部取自当前主题调色板。"""
        if self.width() <= 0 or self.height() <= 0:
            return
        th = materials.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        ar, ag, ab = th['accent_rgb']
        if self._expanded:
            lx = px(SHELL_SPACE['xs'])
            ly = (self.height() - self._logo_size) // 2
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(ar, ag, ab, 255))
            painter.drawRoundedRect(lx, ly, self._logo_size, self._logo_size,
                                    self._logo_size / 2.0, self._logo_size / 2.0)
            text_x = lx + self._logo_size + px(SHELL_SPACE['sm'])
            painter.setFont(self._name_font)
            painter.setPen(QColor(th['text1']))
            fm = QFontMetrics(self._name_font)
            text_w = max(0, self.width() - text_x - self._hit - px(SHELL_SPACE['sm']))
            painter.drawText(text_x, 0, text_w, self.height(), Qt.AlignVCenter | Qt.AlignLeft,
                             fm.elidedText('LIN AIGC', Qt.ElideRight, text_w))
        else:
            lx = (self.width() - self._logo_size) // 2
            ly = px(SHELL_SPACE['xxs'])
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(ar, ag, ab, 255))
            painter.drawRoundedRect(lx, ly, self._logo_size, self._logo_size,
                                    self._logo_size / 2.0, self._logo_size / 2.0)

    def refresh_theme(self):
        fg = QColor(materials.palette()['text1'])
        self._toggle.setStyleSheet('color: %s; border: 0; background: transparent;' % fg.name())
        self.update()
