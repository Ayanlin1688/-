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
        # 内容区内边距用 sm(12) 而非 lg(20)：最小窗口 1000×680 下，20px 会把
        # 表格/列表底部行挤出内层 QScrollArea 视口，使 widgetAt 命中落到玻璃卡
        # 而非行内控件（A3 点击坐标回归）。12px 仍在 8px 栅格内且留足热区。
        self._card_layout.setContentsMargins(px(SHELL_SPACE['sm']), px(SHELL_SPACE['sm']),
                                             px(SHELL_SPACE['sm']), px(SHELL_SPACE['sm']))
        self._card_layout.setSpacing(px(SHELL_SPACE['md']))
        if stacked_widget is not None:
            self._card_layout.addWidget(stacked_widget, 1)

        # W2：内容区头部行（页面标题 + 全局状态占位），嵌在卡片之上、
        # 24px 内容边距内。默认空槽，set_header() 注入真实 ShellTitleBar。
        self._header_slot = QWidget(self)
        self._header_slot.setObjectName('shellHeaderSlot')
        self._header_slot.setFixedHeight(0)
        self._header_layout = QVBoxLayout(self._header_slot)
        self._header_layout.setContentsMargins(0, 0, 0, 0)
        self._header_layout.setSpacing(0)
        root.addWidget(self._header_slot, 0)
        # 头部槽先于卡片入列：标题语义行在卡片之上（G08 单一标题位）。
        root.addWidget(self.card, 1)

        # W3：悬浮玻璃岛默认隐藏且 0 高，set_actions() 有动作才恢复 56px 显示。
        self.action_bar = GlassActionBar(self, radius=SHELL_RADIUS['floating'])
        self.action_bar.setObjectName('shellActionBar')
        self._action_layout = QHBoxLayout(self.action_bar)
        self._action_layout.setContentsMargins(px(SHELL_SPACE['sm']), px(SHELL_SPACE['xs']),
                                               px(SHELL_SPACE['sm']), px(SHELL_SPACE['xs']))
        self._action_layout.setSpacing(px(SHELL_SPACE['sm']))
        self._action_layout.setAlignment(Qt.AlignRight)
        self.action_bar.setFixedHeight(0)
        self.action_bar.hide()
        root.addWidget(self.action_bar, 0, Qt.AlignBottom)

    def set_header(self, widget):
        """把标题语义行嵌入卡片之上的头部槽（W2/G08）。"""
        self._header_slot.setFixedHeight(widget.height())
        layout = self._header_layout
        for i in range(layout.count()):
            existing = layout.itemAt(i).widget()
            if existing is not None and existing is not widget:
                existing.setParent(None)
        if layout.count() == 0:
            layout.addWidget(widget, 0)
        else:
            layout.itemAt(0).widget().raise_()
        self._header_slot.setVisible(True)
        self.updateGeometry()

    def set_actions(self, actions):
        """有动作才显示悬浮岛并恢复 56px，无动作保持隐藏 0 高（W3/G09）。"""
        layout = self._action_layout
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
        actions = list(actions or [])
        for widget in actions:
            layout.addWidget(widget)
        if actions:
            self.action_bar.setFixedHeight(px(56))
            self.action_bar.show()
        else:
            self.action_bar.setFixedHeight(0)
            self.action_bar.hide()
        self.updateGeometry()

    def add_action(self, widget):
        self._action_layout.addWidget(widget)
        if self._action_layout.count() > 0:
            self.action_bar.setFixedHeight(px(56))
            self.action_bar.show()

    def refresh_theme(self):
        self.card.update()
        self.action_bar.update()
