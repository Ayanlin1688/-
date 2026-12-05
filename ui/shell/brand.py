"""整壳侧栏品牌区（DESIGN_EXTRACT 3.1 / W1.7）。

- 展开态：logo + 品牌名（body 13/20 600，一行放不下则省略号）+ 折叠按钮；
- 折叠态：64px 内竖排 logo 与折叠按钮（箭头翻转，tooltip 在展开/收起间切换）；
- HIG sidebars.md › Desktop (macOS)：关键操作不能放侧栏底部，故「折叠」在顶部，
  底部只留非关键入口。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QFont, QPixmap
from PyQt5.QtWidgets import (QWidget, QGridLayout, QLabel, QToolButton, QSizePolicy)

from .. import materials
from ..components.brand_widgets import logo_pixmap
from ..tokens import px
from .tokens import SHELL_SPACE, SHELL_FONT, SHELL_WIDTH, HIT_MIN


class ShellBrandRow(QWidget):
    """侧栏顶部品牌行：logo + 品牌名 + 折叠按钮。"""

    collapseRequested = pyqtSignal()

    def __init__(self, brand: str = '', parent=None):
        super().__init__(parent)
        self.setObjectName('shellBrandRow')
        self.setFixedHeight(px(SHELL_WIDTH['brand_row']))
        self._brand = brand
        self._expanded = True

        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(px(SHELL_SPACE['xs']), px(SHELL_SPACE['xxs']),
                                      px(SHELL_SPACE['xs']), px(SHELL_SPACE['xxs']))
        self._grid.setSpacing(px(SHELL_SPACE['xxs']))

        self.logo = QLabel(self)
        self.logo.setObjectName('shellBrandLogo')
        self.logo.setFixedSize(px(24), px(24))
        self.logo.setAlignment(Qt.AlignCenter)
        self.logo.setAccessibleName(brand)
        self._update_logo()

        self.name_label = QLabel(brand, self)
        self.name_label.setObjectName('shellBrandName')
        self.name_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.name_label.setMinimumWidth(0)

        self.toggle = QToolButton(self)
        self.toggle.setObjectName('shellCollapseButton')
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.setFixedSize(px(HIT_MIN), px(HIT_MIN))
        self.toggle.setAccessibleName('收起侧栏')
        self.toggle.clicked.connect(self.collapseRequested)

        self._apply_layout()
        self.set_expanded(True)

    # ---- 布局（展开：横排；折叠：竖排） ----
    def _apply_layout(self):
        for widget in (self.logo, self.name_label, self.toggle):
            self._grid.removeWidget(widget)
        if self._expanded:
            self._grid.addWidget(self.logo, 0, 0, Qt.AlignLeft | Qt.AlignVCenter)
            self._grid.addWidget(self.name_label, 0, 1, Qt.AlignLeft | Qt.AlignVCenter)
            self._grid.addWidget(self.toggle, 0, 2, Qt.AlignRight | Qt.AlignVCenter)
            self._grid.setColumnStretch(1, 1)
            self._grid.setColumnStretch(2, 0)
        else:
            self._grid.addWidget(self.logo, 0, 0, Qt.AlignHCenter | Qt.AlignVCenter)
            self._grid.addWidget(self.toggle, 1, 0, Qt.AlignHCenter | Qt.AlignVCenter)
            self._grid.setColumnStretch(0, 1)

    def _update_logo(self):
        pixmap = logo_pixmap(px(24), compact=True)
        if isinstance(pixmap, QPixmap) and not pixmap.isNull():
            self.logo.setPixmap(pixmap)
        else:
            self.logo.setText('LIN')

    # ---- 状态 ----
    def set_brand(self, brand: str):
        self._brand = brand
        self.name_label.setText(brand)
        self.logo.setAccessibleName(brand)
        self.setToolTip(brand)

    def set_expanded(self, expanded: bool):
        expanded = bool(expanded)
        changed = expanded != self._expanded
        self._expanded = expanded
        self.name_label.setVisible(expanded)
        self.toggle.setText('‹' if expanded else '›')
        self.toggle.setToolTip('收起侧栏' if expanded else '展开侧栏')
        self.toggle.setAccessibleName('收起侧栏' if expanded else '展开侧栏')
        if changed or self._grid.count() == 0:
            self._apply_layout()
        self._update_logo()
        self.update()

    def refresh_theme(self):
        th = materials.palette()
        font = QFont(self.name_label.font())
        font.setPixelSize(px(SHELL_FONT['body'][0]))
        font.setWeight(QFont.DemiBold)
        self.name_label.setFont(font)
        self.name_label.setStyleSheet('color:%s; background:transparent;' % th['text1'])
        self.toggle.setStyleSheet(
            'QToolButton{background:transparent;border:0;color:%s;font-size:%dpx;padding:0;}'
            'QToolButton:hover{background:transparent;}' % (th['text2'], px(16)))
        self.update()
