"""W4 页面层统一页头：title 18/26 + caption 12/18 + 可选面包屑/右侧操作。

来自 ``DESIGN_EXTRACT.md`` R06 字号阶梯与 HIG ``layout.md`` 的页面标题层级。
本组件只承载「页内」标题语义；窗口级标题归 ShellTitleBar（W2/G08），
二者不重复。

颜色全部取 ``ui.materials.palette()`` 或由调用方传入（调用方在 ui/pages，
不受 ui/shell 的 no-hex 护栏约束），本文件零硬编码色值。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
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
        # U1-2：文字色只允许两种来源——
        # 1) 语义色槽：默认走 palette 的 text1（标题）/ text2（说明、面包屑），
        #    双色对直接取「浅色主题表 / 深色主题表」的同一色槽；
        # 2) 调用方显式传入的 title_color / caption_color：按 TEXT_COLOR_MAP /
        #    DARK_TEXT_MAP 映射成双色对（老接口兼容，见 workspace_page）。
        # 两种来源都由 refresh_theme() 在切主题时重刷，绝不残留构造期固定色
        # ——固定色正是 V2「深色下标题消失」的根因。
        self._title_slot, self._title_base = self._resolve_color(title_color, 'text1')
        self._caption_slot, self._caption_base = self._resolve_color(caption_color, 'text2')

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(px(2))

        # 面包屑行（可选，默认隐藏）：由 set_breadcrumb() 注入。
        self._crumb_row = QHBoxLayout()
        self._crumb_row.setContentsMargins(0, 0, 0, 0)
        self._crumb_row.setSpacing(px(6))
        self._crumb_label = label('', SHELL_FONT['caption'][0], self._current(self._caption_slot,
                                                                            self._caption_base))
        self._crumb_label.setObjectName('shellPageCrumb')
        self._crumb_row.addWidget(self._crumb_label)
        self._crumb_label.hide()
        root.addLayout(self._crumb_row)

        # 主行：标题（左，扩展） + 右侧操作槽。
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(px(12))
        self.title_label = label(title, SHELL_FONT['title'][0],
                                 self._current(self._title_slot, self._title_base), True)
        self.title_label.setObjectName('shellPageTitle')
        line.addWidget(self.title_label, 1)
        self._actions = QHBoxLayout()
        self._actions.setContentsMargins(0, 0, 0, 0)
        self._actions.setSpacing(px(8))
        line.addLayout(self._actions, 0)
        root.addLayout(line)

        # 说明行：caption 12/18。
        self.caption_label = label(caption, SHELL_FONT['caption'][0],
                                   self._current(self._caption_slot, self._caption_base))
        self.caption_label.setObjectName('shellPageCaption')
        self.caption_label.setWordWrap(True)
        if not caption:
            self.caption_label.hide()
        root.addWidget(self.caption_label)

        self._themed_labels = ((self._crumb_label, self._caption_slot, self._caption_base),
                               (self.title_label, self._title_slot, self._title_base),
                               (self.caption_label, self._caption_slot, self._caption_base))
        # 先进 materials 的文字注册表（与全站 label() 同口径），再按双色对校准。
        for widget, slot, base in self._themed_labels:
            materials.register_label(widget, self._current(slot, base))
        self.refresh_theme()
        materials.register_theme_callback(self.refresh_theme)

    # —— 颜色解析 ——
    @staticmethod
    def _resolve_color(color, slot):
        """返回 (语义色槽, 固定色)。两者互斥：给了固定色就不走色槽。"""
        return (None, color) if color else (slot, None)

    @staticmethod
    def _current(slot, base):
        """当前主题下应显示的色值。"""
        return materials.palette()[slot] if slot else materials.map_text_color(base)

    @staticmethod
    def _pair(slot, base):
        """light/dark 双色对：色槽取主题表，固定色走历史映射表。"""
        if slot:
            return (QColor(materials.THEMES['light'][slot]),
                    QColor(materials.THEMES['dark'][slot]))
        return (QColor(materials.TEXT_COLOR_MAP.get(base, base)),
                QColor(materials.DARK_TEXT_MAP.get(base, base)))

    def refresh_theme(self):
        """按当前 palette 重刷页头三处文字色（U1-2）。

        ``label()`` 会给控件留一条固定色 QSS；Fluent 的懒加载重刷只对可见页生效
        （隐藏页标记 dirty-qss 后等下次 paint），固定色因此会跨主题残留，深色下
        标题与背景同色。这里同时写两份：
        * ``setTextColor(light, dark)``：给 Fluent StyleSheetManager 的双色对；
        * 控件级 QSS：Qt 里优先级最高的一条，取当前主题色。
        两者语义一致，任一机制生效都能读到正确颜色。
        """
        for widget, slot, base in self._themed_labels:
            light, dark = self._pair(slot, base)
            widget.setTextColor(light, dark)
            widget.setStyleSheet('background:transparent; color:%s;' % self._current(slot, base))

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
