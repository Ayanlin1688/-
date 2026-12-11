"""整壳标题栏：品牌 + 当前页标题 + 折叠切换 + 窗口控制占位。

只负责视觉与信号，不接管 nativeEvent / 最大化校验等窗口逻辑——
这些仍由 MainWindow 的业务宿主负责，避免破坏窗口相关测试。
颜色取自当前主题调色板，零硬编码色值。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, QSize, pyqtSignal
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import QWidget, QHBoxLayout, QLabel, QToolButton, QSizePolicy
from qfluentwidgets import FluentIcon as FIF

from .. import materials
from ..tokens import px
from .tokens import SHELL_SPACE, SHELL_FONT, SHELL_WIDTH, HIT_MIN


class ShellTitleBar(QWidget):
    """轻量标题栏：语义化标题 + 折叠按钮，窗口按钮由宿主覆盖。"""

    toggleRequested = pyqtSignal()

    def __init__(self, title: str = '', parent=None):
        super().__init__(parent)
        self.setObjectName('shellTitleBar')
        self.setFixedHeight(px(SHELL_WIDTH['titlebar']))
        self.setAttribute(Qt.WA_StyledBackground, False)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(SHELL_SPACE['md']), 0, px(SHELL_SPACE['md']), 0)
        lay.setSpacing(px(SHELL_SPACE['sm']))

        self.menu_button = QToolButton(self)
        self.menu_button.setObjectName('shellMenuButton')
        # v3.8.9 F10：字符 '☰' 字形随字体变化，改用矢量 FIF.MENU；热区 32、
        # 图标 16px，取色走 palette text2（随主题刷新）。
        self.menu_button.setToolTip('展开 / 收起导航')
        self.menu_button.setAccessibleName('展开或收起导航')
        self.menu_button.setCursor(Qt.PointingHandCursor)
        self.menu_button.setMinimumSize(px(max(HIT_MIN, 32)), px(max(HIT_MIN, 32)))
        self.menu_button.setIconSize(QSize(px(16), px(16)))
        self._refresh_menu_icon()
        materials.register_theme_callback(self._refresh_menu_icon)
        self.menu_button.clicked.connect(self.toggleRequested)
        # W1.7 补齐 12-07：折叠入口只留侧栏品牌区一个；标题栏按钮保留对象
        # （测试契约与 tooltip），默认隐藏，避免展开态出现两个折叠入口。
        self.menu_button.hide()
        lay.addWidget(self.menu_button)

        self.title_label = QLabel(title, self)
        self.title_label.setObjectName('shellTitleLabel')
        font = QFont(self.title_label.font())
        font.setPixelSize(px(SHELL_FONT['subtitle'][0]))
        font.setWeight(QFont.DemiBold)
        self.title_label.setFont(font)
        self.title_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        lay.addWidget(self.title_label, 1)

        # W2：全局状态占位（右侧），由宿主按需注入状态文案；默认空串不占视觉。
        self.status_label = QLabel('', self)
        self.status_label.setObjectName('shellStatusLabel')
        status_font = QFont(self.status_label.font())
        status_font.setPixelSize(px(SHELL_FONT['caption'][0]))
        self.status_label.setFont(status_font)
        self.status_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.status_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # T2：空串标签仍会被判为可见控件，几何宽度 0 在运行期探针里报
        # zero-size-visible-widget。默认隐藏，等宿主真正写入文案再显示。
        self.status_label.setVisible(False)
        lay.addWidget(self.status_label, 0)

    def _refresh_menu_icon(self):
        """矢量菜单图标：按 palette text2 取色，深浅主题取色不同。"""
        self.menu_button.setIcon(FIF.MENU.icon(color=QColor(materials.palette()['text2'])))

    def set_title(self, title: str):
        self.title_label.setText(title)

    def set_status(self, text: str):
        """写入全局状态占位：空串隐藏（零宽标签不参与布局与命中测试）。"""
        text = text or ''
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def refresh_theme(self):
        for widget in (self.menu_button, self.title_label, self.status_label):
            font = QFont(widget.font())
            if widget is self.title_label:
                font.setPixelSize(px(SHELL_FONT['subtitle'][0]))
                font.setWeight(QFont.DemiBold)
            elif widget is self.status_label:
                font.setPixelSize(px(SHELL_FONT['caption'][0]))
            else:
                font.setPixelSize(px(SHELL_FONT['body'][0]))
            widget.setFont(font)
        self.style().polish(self)
        self.update()
