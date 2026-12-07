"""Recently downloaded files from persisted history."""
from pathlib import Path
from ..file_actions import open_local
from core.i18n import tr

from PyQt5.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout, QWidget, QHBoxLayout, QSizePolicy
from PyQt5.QtCore import Qt, pyqtSignal

from qfluentwidgets import FluentIcon as FIF, TransparentToolButton, IconWidget, PushButton
from ..components.custom_widgets import CaptionLabel, StrongBodyLabel
from ..tokens import px


class RecentCompletedRow(QWidget):
    def __init__(self, filename: str, size: str, time: str, log_callback, path='', parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 8, 6)
        layout.setSpacing(8)
        text = QVBoxLayout()
        text.setSpacing(2)
        title = StrongBodyLabel(filename)
        title.setMinimumWidth(0); title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred); title.setToolTip(filename)
        text.addWidget(title)
        detail = CaptionLabel(f"{size}\n{time}")
        detail.setMinimumWidth(0); detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        text.addWidget(detail)
        layout.addLayout(text, 1)
        self.open_button = TransparentToolButton(FIF.FOLDER)
        self.open_button.setToolTip(tr("打开"))
        self.open_button.clicked.connect(lambda: open_local(path, log_callback))
        layout.addWidget(self.open_button)

    def retranslate_ui(self):
        try:
            self.open_button.setToolTip(tr("打开"))
        except RuntimeError:
            pass


class RecentCompletedPanel(QWidget):
    action_requested = pyqtSignal()

    def __init__(self, log_callback, parent=None) -> None:
        super().__init__(parent)
        self.log_callback = log_callback
        root = QVBoxLayout(self); root.setContentsMargins(8, 0, 0, 0); root.setSpacing(10)
        self.heading = StrongBodyLabel(tr("最近完成")); root.addWidget(self.heading)
        self.list = QListWidget()
        self.list.setSpacing(2)
        self._apply_list_style()
        from ..materials import register_theme_callback
        register_theme_callback(self._refresh_list_style)
        root.addWidget(self.list, 1)
        self.empty_state = QWidget()
        self.empty_state.setObjectName('recentEmptyState')
        empty = QVBoxLayout(self.empty_state)
        empty.setContentsMargins(0, 0, 0, 0)
        empty.setSpacing(10)
        empty.addStretch(1)
        icon = IconWidget(FIF.VIDEO); icon.setObjectName('recentEmptyIcon'); icon.setFixedSize(38, 38)
        self.empty_icon = icon
        empty.addWidget(icon, 0, Qt.AlignHCenter)
        # W4 空态四件套：图标 + 中文标题 + 中文说明 + ≥32px 主操作按钮。
        self.empty_label = StrongBodyLabel(tr('暂无完成的视频'))
        self.empty_label.setAlignment(Qt.AlignCenter); self.empty_label.setWordWrap(True)
        empty.addWidget(self.empty_label)
        self.empty_hint = CaptionLabel(tr('完成的任务会显示在这里，可选择目录开始新的生成'))
        self.empty_hint.setAlignment(Qt.AlignCenter); self.empty_hint.setWordWrap(True)
        empty.addWidget(self.empty_hint)
        self.empty_action = PushButton(FIF.FOLDER, tr('选择目录开始生成'))
        self.empty_action.setMinimumHeight(px(32))
        self.empty_action.clicked.connect(lambda: self.action_requested.emit())
        empty.addWidget(self.empty_action, 0, Qt.AlignHCenter)
        empty.addStretch(1)
        root.addWidget(self.empty_state, 1)
        self.update_history([])

    def _apply_list_style(self):
        from ..materials import is_light, palette, rgba
        from ..tokens import RADIUS
        th = palette()
        bg = 'rgba(15,26,52,0.04)' if is_light() else 'rgba(0,0,0,0.15)'
        border = rgba(th['border'])
        ar, ag, ab = th['accent_rgb']
        self.list.setStyleSheet(
            f"QListWidget {{ background: {bg}; border: 1px solid {border}; border-radius: {RADIUS['container']}px; }}"
            f"QListWidget::item {{ background: transparent; border-radius: {RADIUS['control']}px; }}"
            f"QListWidget::item:selected {{ background: rgba({ar},{ag},{ab},0.22); }}"
        )

    def _refresh_list_style(self):
        try:
            self._apply_list_style()
        except RuntimeError:
            pass

    def update_history(self, records):
        records = sorted((r for r in records if r.get('status') == 'completed' and r.get('result_path')),
                         key=lambda r: r.get('finished_at', ''), reverse=True)[:20]
        keys = [(r.get('local_id'), r.get('finished_at'), r.get('size_bytes')) for r in records]
        if keys == getattr(self, '_keys', None):
            return  # 数据未变化：跳过重建，避免反复重挂行控件
        self._keys = keys
        # 显式销毁旧行控件：list.clear() 只删条目，setItemWidget 挂载的部件不会随之释放。
        for index in range(self.list.count()):
            widget = self.list.itemWidget(self.list.item(index))
            if widget is not None:
                widget.setParent(None); widget.deleteLater()
        self.list.clear()
        self.list.setVisible(bool(records))
        self.empty_state.setVisible(not records)
        for task in records:
            item = QListWidgetItem(self.list)
            path = task['result_path']
            row = RecentCompletedRow(Path(path).name, f"{task.get('size_bytes', 0)/1024/1024:.1f} MB",
                                     task.get('finished_at', '').replace('T', ' '), self.log_callback, path)
            item.setSizeHint(row.sizeHint())
            self.list.setItemWidget(item, row)
        from ..theme import style_controls
        style_controls(self.list)

    def retranslate_ui(self):
        """语言切换后重建最近完成区文案；已完成记录行保持不变。"""
        try:
            self.heading.setText(tr("最近完成"))
            self.empty_label.setText(tr('暂无完成的视频'))
            self.empty_hint.setText(tr('完成的任务会显示在这里，可选择目录开始新的生成'))
            self.empty_action.setText(tr('选择目录开始生成'))
            for index in range(self.list.count()):
                row = self.list.itemWidget(self.list.item(index))
                if row is not None and hasattr(row, 'retranslate_ui'):
                    row.retranslate_ui()
        except RuntimeError:
            pass
