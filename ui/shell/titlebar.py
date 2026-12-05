"""整壳标题行：页面标题 + 全局状态占位（嵌入内容宿主，不是独立的 48px 条）。

W2 裁定（2026-12-05）：
- 原生 Fluent titleBar 只保留窗口按钮与拖动热区，**文本清空**（文本由本组件承担）；
- 本组件作为 ``ShellContentHost`` 的头部行嵌在内容区里，与 24px 内容边距对齐，
  不再单独占一条 48px 横带（旧实现 = 原生条 48 + 壳条 48 = 96px 双条，G08 视觉重影）；
- 品牌区归侧栏顶部（DESIGN_EXTRACT 3.1），这里不再重复品牌名（D8）。

只负责视觉与信号，不接管 nativeEvent / 最大化校验等窗口逻辑——
这些仍由 MainWindow 的业务宿主负责，避免破坏窗口相关测试。
颜色取自当前主题调色板，零硬编码色值。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QWidget, QHBoxLayout, QLabel, QToolButton, QSizePolicy

from .. import materials
from ..tokens import px
from .tokens import SHELL_SPACE, SHELL_FONT, SHELL_WIDTH, HIT_MIN


class ShellTitleBar(QWidget):
    """内容区头部行：折叠入口（可选）+ 页面标题 + 全局状态。"""

    toggleRequested = pyqtSignal()

    def __init__(self, title: str = '', parent=None):
        super().__init__(parent)
        self.setObjectName('shellTitleBar')
        self.setFixedHeight(px(SHELL_WIDTH['header']))
        self.setAttribute(Qt.WA_StyledBackground, False)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(SHELL_SPACE['sm']))

        # 折叠入口保留对象（兼容既有信号接线与测试契约），默认隐藏：
        # 折叠按钮归侧栏品牌区（W1.7 / DESIGN_EXTRACT 3.1）。
        self.menu_button = QToolButton(self)
        self.menu_button.setObjectName('shellMenuButton')
        self.menu_button.setText('☰')
        self.menu_button.setToolTip('展开 / 收起导航')
        self.menu_button.setAccessibleName('展开或收起导航')
        self.menu_button.setCursor(Qt.PointingHandCursor)
        self.menu_button.setMinimumSize(px(HIT_MIN), px(HIT_MIN))
        self.menu_button.clicked.connect(self.toggleRequested)
        self.menu_button.hide()
        lay.addWidget(self.menu_button)

        self.title_label = QLabel(title, self)
        self.title_label.setObjectName('shellTitleLabel')
        font = QFont(self.title_label.font())
        font.setPixelSize(px(SHELL_FONT['subtitle'][0]))
        font.setWeight(QFont.DemiBold)
        self.title_label.setFont(font)
        self.title_label.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        lay.addWidget(self.title_label)

        lay.addStretch(1)

        self.status_label = QLabel('', self)
        self.status_label.setObjectName('shellStatusLabel')
        status_font = QFont(self.status_label.font())
        status_font.setPixelSize(px(SHELL_FONT['caption'][0]))
        self.status_label.setFont(status_font)
        self.status_label.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        lay.addWidget(self.status_label)

        self._title = title
        self.refresh_theme()

    def set_title(self, title: str):
        self._title = title or ''
        self.title_label.setText(self._title)

    def title(self) -> str:
        return self._title

    def set_status(self, text: str):
        self.status_label.setText(text or '')

    def refresh_theme(self):
        th = materials.palette()
        self.title_label.setStyleSheet('color:%s; background:transparent;' % th['text1'])
        self.status_label.setStyleSheet('color:%s; background:transparent;' % th['text3'])
        for widget in (self.title_label, self.status_label):
            font = QFont(widget.font())
            font.setPixelSize(px(SHELL_FONT['subtitle'][0] if widget is self.title_label
                                 else SHELL_FONT['caption'][0]))
            if widget is self.title_label:
                font.setWeight(QFont.DemiBold)
            widget.setFont(font)
        self.update()
