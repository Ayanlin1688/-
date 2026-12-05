"""整壳内容宿主：承载 QStackedWidget 页面栈 + 页面外框 + 悬浮玻璃操作条。

不替换既有 stackedWidget（8 个页面实例与 core 信号绑定其上），
只提供包裹层与统一的卡片/悬浮岛视觉，供 MainWindow 采用。

R13 / G09：悬浮岛**默认隐藏**，只有 ``set_actions()`` 传入动作时才显示并占位；
无动作时不占 56px，也不计入玻璃面预算。
R03：内容外边距 24px（<1200px 宽时 16px），随 px() 缩放。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QSizePolicy

from ..components.glass_surface import GlassActionBar, GlassSurface
from ..tokens import logical_width, px
from .tokens import SHELL_SPACE, SHELL_RADIUS, SHELL_WIDTH

HOST_BREAKPOINT = 1200  # R04：可用宽度 <1200 时内容外边距收窄到 16


class ShellContentHost(QWidget):
    """内容外框：顶部套一个玻璃卡片容器，底部挂独立悬浮岛（有动作才出现）。"""

    def __init__(self, stacked_widget=None, parent=None):
        super().__init__(parent)
        self.setObjectName('shellContentHost')
        root = QVBoxLayout(self)
        root.setContentsMargins(px(SHELL_SPACE['xl']), px(SHELL_SPACE['xl']),
                                px(SHELL_SPACE['xl']), px(SHELL_SPACE['xl']))
        root.setSpacing(px(SHELL_SPACE['md']))
        self._root = root

        self.card = GlassSurface(self, radius=SHELL_RADIUS['card'], elevated=True)
        self.card.setObjectName('shellContentCard')
        self.card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._card_layout = QVBoxLayout(self.card)
        self._card_layout.setContentsMargins(px(SHELL_SPACE['lg']), px(SHELL_SPACE['lg']),
                                             px(SHELL_SPACE['lg']), px(SHELL_SPACE['lg']))
        self._card_layout.setSpacing(px(SHELL_SPACE['md']))
        if stacked_widget is not None:
            self._card_layout.addWidget(stacked_widget, 1)
        root.addWidget(self.card, 1)

        self.action_bar = GlassActionBar(self, radius=SHELL_RADIUS['floating'])
        self.action_bar.setObjectName('shellActionBar')
        self._action_layout = QHBoxLayout(self.action_bar)
        self._action_layout.setContentsMargins(px(SHELL_SPACE['sm']), px(SHELL_SPACE['xs']),
                                               px(SHELL_SPACE['sm']), px(SHELL_SPACE['xs']))
        self._action_layout.setSpacing(px(SHELL_SPACE['sm']))
        self._action_layout.setAlignment(Qt.AlignRight)
        self.action_bar.setFixedHeight(px(SHELL_WIDTH['action_bar']))
        root.addWidget(self.action_bar, 0, Qt.AlignBottom)
        # G09：默认没有动作 → 不显示、不占位。
        self.action_bar.hide()
        self.action_bar.setFixedHeight(0)
        self._apply_margins()

    # ---- 悬浮岛动作 ----
    def set_actions(self, widgets):
        """设置悬浮岛动作列表；空列表即隐藏并让出高度（G09）。"""
        while self._action_layout.count():
            item = self._action_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        for widget in widgets or []:
            self._action_layout.addWidget(widget)
        has_actions = bool(widgets)
        self.action_bar.setVisible(has_actions)
        self.action_bar.setFixedHeight(px(SHELL_WIDTH['action_bar']) if has_actions else 0)
        self.updateGeometry()

    def add_action(self, widget):
        widget.setParent(self.action_bar)
        self._action_layout.addWidget(widget)
        self.action_bar.show()
        self.action_bar.setFixedHeight(px(SHELL_WIDTH['action_bar']))
        self.updateGeometry()

    # ---- 头部行（W2：页面标题嵌在内容区，不另占 48px 横带） ----
    def set_header(self, widget):
        """把头部行插到内容外边距之内、卡片之上。"""
        self._header = widget
        widget.setParent(self)
        self._root.insertWidget(0, widget, 0)
        self.updateGeometry()

    def action_count(self) -> int:
        return self._action_layout.count()

    # ---- 响应式外边距（R03 / R04） ----
    def _apply_margins(self):
        # 断点判据统一按「窗口可用宽度」（R04 / D5），不按宿主自身宽度：
        # 宿主宽度已扣掉侧栏，用它会把 1400 宽窗口误判成窄档。
        window = self.window()
        reference = window.width() if window is not None else self.width()
        edge = SHELL_SPACE['md'] if logical_width(reference) < HOST_BREAKPOINT else SHELL_SPACE['xl']
        self._root.setContentsMargins(px(edge), px(edge), px(edge), px(edge))
        self._card_layout.setContentsMargins(px(SHELL_SPACE['lg']), px(SHELL_SPACE['lg']),
                                             px(SHELL_SPACE['lg']), px(SHELL_SPACE['lg']))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_margins()

    def refresh_theme(self):
        self.card.update()
        self.action_bar.update()
