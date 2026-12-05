"""整壳内容宿主：承载 QStackedWidget 页面栈 + 页面外框 + 悬浮玻璃操作条。

不替换既有 stackedWidget（8 个页面实例与 core 信号绑定其上），
只提供包裹层与统一的卡片/悬浮岛视觉，供 MainWindow 采用。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QSizePolicy

from ..components.glass_surface import GlassActionBar, GlassSurface
from ..tokens import px
from .tokens import SHELL_SPACE, SHELL_RADIUS, SHELL_WIDTH


class ShellContentHost(QWidget):
    """内容外框：顶部套一个玻璃卡片容器，底部挂独立悬浮岛。"""

    def __init__(self, stacked_widget=None, parent=None):
        super().__init__(parent)
        self.setObjectName('shellContentHost')
        root = QVBoxLayout(self)
        root.setContentsMargins(px(SHELL_SPACE['lg']), px(SHELL_SPACE['lg']),
                                px(SHELL_SPACE['lg']), px(SHELL_SPACE['lg']))
        root.setSpacing(px(SHELL_SPACE['md']))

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
        self.action_bar.setFixedHeight(px(56))
        root.addWidget(self.action_bar, 0, Qt.AlignBottom)

    def add_action(self, widget):
        self._action_layout.addWidget(widget)

    def refresh_theme(self):
        self.card.update()
        self.action_bar.update()
