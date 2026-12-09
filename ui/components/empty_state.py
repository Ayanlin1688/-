"""Shared empty-state widget: icon, title, caption and one primary action.

The widget never owns a business action: callers pass translated text and an
optional slot. Colors come from ``ui.materials`` so light/dark themes stay in
sync; no literal color values are stored here.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import CaptionLabel, FluentIcon as FIF, IconWidget, PushButton, StrongBodyLabel

from .. import materials
from ..tokens import px


class EmptyStateWidget(QWidget):
    """Four-piece empty state (icon / title / caption / primary action)."""

    def __init__(self, icon=FIF.INFO, title='', caption='', action='',
                 parent=None, icon_size=40, action_slot=None,
                 orientation=Qt.Vertical, anchor='center'):
        super().__init__(parent)
        self.setObjectName('emptyStateWidget')
        self._icon_size = icon_size
        if isinstance(icon, QWidget):
            self.icon_widget = icon
            self.icon_widget.setParent(self)
        else:
            self.icon_widget = IconWidget(icon or FIF.INFO, self)
            self.icon_widget.setObjectName('emptyStateIcon')
            self.icon_widget.setFixedSize(px(icon_size), px(icon_size))
        self.icon_widget.setObjectName('emptyStateIcon')

        self.title_label = StrongBodyLabel(title, self)
        self.title_label.setObjectName('emptyStateTitle')
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setWordWrap(True)

        self.caption_label = CaptionLabel(caption, self)
        self.caption_label.setObjectName('emptyStateCaption')
        self.caption_label.setAlignment(Qt.AlignCenter)
        self.caption_label.setWordWrap(True)
        # V18：说明文字限宽，避免宽面板下换行只剩单字"孤儿行"；标题与按钮不限宽。
        self.caption_label.setMaximumWidth(px(360))

        if isinstance(action, QWidget):
            self.action_button = action
            self.action_button.setParent(self)
            self.action_button.setMinimumHeight(max(self.action_button.minimumHeight(), px(32)))
        else:
            self.action_button = PushButton(action, self)
            self.action_button.setObjectName('emptyStateAction')
            self.action_button.setMinimumHeight(px(32))
        if action_slot is not None:
            self.action_button.clicked.connect(action_slot)
        self.clicked = self.action_button.clicked

        if orientation == Qt.Horizontal:
            layout = QHBoxLayout(self)
            layout.setAlignment(Qt.AlignCenter)
        else:
            layout = QVBoxLayout(self)
            layout.setAlignment(Qt.AlignCenter)
            # anchor='top'：宿主面板很高（工作台队列面板）时把四件套贴顶，
            # 否则内容被居中到视口之外，用户只看得到半截图标（V12/D5）。
            if anchor != 'top':
                layout.addStretch(1)
        layout.setContentsMargins(px(12), px(10), px(12), px(10))
        layout.setSpacing(px(8))
        layout.addWidget(self.icon_widget, 0, Qt.AlignCenter)
        layout.addWidget(self.title_label, 0, Qt.AlignCenter)
        layout.addWidget(self.caption_label, 0, Qt.AlignCenter)
        layout.addWidget(self.action_button, 0, Qt.AlignCenter)
        if orientation != Qt.Horizontal:
            layout.addStretch(1)
        self._layout = layout
        self.refresh_colors()
        materials.register_theme_callback(self.refresh_colors)

    def set_texts(self, title=None, caption=None, action=None):
        if title is not None:
            self.title_label.setText(str(title))
        if caption is not None:
            self.caption_label.setText(str(caption))
        if action is not None:
            self.action_button.setText(str(action))

    def refresh_interface_scale(self):
        if isinstance(self.icon_widget, IconWidget):
            self.icon_widget.setFixedSize(px(self._icon_size), px(self._icon_size))
        self.action_button.setMinimumHeight(max(self.action_button.minimumHeight(), px(32)))

    def refresh_colors(self):
        colors = materials.palette()
        self.title_label.setStyleSheet(
            'color:%s; background:transparent;' % colors['text1'])
        self.caption_label.setStyleSheet(
            'color:%s; background:transparent;' % colors['text2'])
        if isinstance(self.icon_widget, IconWidget):
            self.icon_widget.setStyleSheet(
                'color:%s; background:transparent;' % colors['accent'])
