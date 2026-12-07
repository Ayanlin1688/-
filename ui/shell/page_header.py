"""W4 页面层统一页头：title 18/26 + caption 12/18 + 可选面包屑/右侧操作。

来自 ``DESIGN_EXTRACT.md`` R06 字号阶梯与 HIG ``layout.md`` 的页面标题层级。
本组件只承载「页内」标题语义；窗口级标题归 ShellTitleBar（W2/G08），
二者不重复。

颜色全部取 ``ui.materials.palette()`` 或由调用方传入（调用方在 ui/pages，
不受 ui/shell 的 no-hex 护栏约束），本文件零硬编码色值。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout

from .. import materials
from ..tokens import px
from ..widgets.workspace_surface import label
from .tokens import SHELL_FONT


class PageHeader(QWidget):
    """页内标题行：18px 主标题 + 12px 说明 + 面包屑 + 右侧操作。"""

    def __init__(self, title='', caption='', title_color=None, caption_color=None, parent=None):
        super().__init__(parent)
        self.setObjectName('shellPageHeader')
        self.setAttribute(Qt.WA_StyledBackground, False)
        th = materials.palette()
        tc = title_color or th['text1']
        cc = caption_color or th['text2']

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(px(2))

        # 面包屑行（可选，默认隐藏）：由 set_breadcrumb() 注入。
        self._crumb_row = QHBoxLayout()
        self._crumb_row.setContentsMargins(0, 0, 0, 0)
        self._crumb_row.setSpacing(px(6))
        self._crumb_label = label('', SHELL_FONT['caption'][0], cc)
        self._crumb_label.setObjectName('shellPageCrumb')
        self._crumb_row.addWidget(self._crumb_label)
        self._crumb_label.hide()
        root.addLayout(self._crumb_row)

        # 主行：标题（左，扩展） + 右侧操作槽。
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(px(12))
        self.title_label = label(title, SHELL_FONT['title'][0], tc, True)
        self.title_label.setObjectName('shellPageTitle')
        line.addWidget(self.title_label, 1)
        self._actions = QHBoxLayout()
        self._actions.setContentsMargins(0, 0, 0, 0)
        self._actions.setSpacing(px(8))
        line.addLayout(self._actions, 0)
        root.addLayout(line)

        # 说明行：caption 12/18。
        self.caption_label = label(caption, SHELL_FONT['caption'][0], cc)
        self.caption_label.setObjectName('shellPageCaption')
        self.caption_label.setWordWrap(True)
        if not caption:
            self.caption_label.hide()
        root.addWidget(self.caption_label)

    def set_title(self, text):
        self.title_label.setText(text)

    def set_caption(self, text):
        self.caption_label.setText(text or '')
        self.caption_label.setVisible(bool(text))

    def set_breadcrumb(self, text):
        self._crumb_label.setText(text or '')
        self._crumb_label.setVisible(bool(text))

    def add_action(self, widget):
        self._actions.addWidget(widget)
