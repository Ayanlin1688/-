"""Compact workspace directory strip; the detailed cards remain in the tool dialog."""
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QSizePolicy
from qfluentwidgets import IconWidget, TransparentPushButton, FluentIcon as FIF
from core.i18n import tr
from .workspace_surface import ElidedLabel, WorkspaceCard, label
from .status_dot import Dot
from ..responsive import WrapLayout
from ..tokens import px


# 匹配状态语义色：单一来源，声明与渲染必须是同一个值（C2a）。
# 12px 粗体不是 WCAG 大字号，对 #f5f7fa 需 >= 4.5：灰 5.01 / 绿 4.63 / 琥珀 5.52。
_MATCH_TONES = {
    'empty': ('#626B7A', '#A9B2C0'),     # 无任务：中性灰
    'all': ('#17804A', '#22C55E'),       # 全匹配：绿
    'partial': ('#8A5A00', '#E5B94E'),   # 部分匹配：琥珀
}


def match_tone(kind, light):
    light_tone, dark_tone = _MATCH_TONES[kind]
    return light_tone if light else dark_tone


class DirectoryCard(WorkspaceCard):
    """单个目录信息卡：图标方块 + 两行文字 + 下拉指示（点击整卡选择目录）。"""

    choose_requested = pyqtSignal()

    def __init__(self, title_key, icon=FIF.FOLDER, parent=None):
        super().__init__(parent)
        # 与页头共用一条垂直基准线：页头工具条（workspace_page.toolbar）基准高 56，
        # 这里下限同样是 56；仅当说明文案需要折成两行时由内容抬高卡片（F2），
        # 其余档位仍保持 56，与页头中心线对齐。
        self.setMinimumHeight(px(56))
        self.setMinimumWidth(px(190))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(px(10), px(8), px(10), px(8))
        row.setSpacing(px(10))
        self.glyph_host = QWidget(); self.glyph_host.setFixedSize(px(30), px(30))
        g = QVBoxLayout(self.glyph_host); g.setContentsMargins(0, 0, 0, 0)
        glyph = IconWidget(icon); glyph.setFixedSize(px(16), px(16))
        g.addWidget(glyph, 0, Qt.AlignCenter)
        row.addWidget(self.glyph_host, 0, Qt.AlignVCenter)
        # 文字块按内容自适应高度（下限 34）并显式垂直居中：与图标方块、下拉箭头
        # 共用同一条水平基准线，而不是让 QHBoxLayout 各自拉伸。
        text_host = QWidget(); text_host.setMinimumHeight(px(34))
        col = QVBoxLayout(text_host); col.setContentsMargins(0, 0, 0, 0); col.setSpacing(px(1))
        self._title_key = title_key
        self.title = label(tr(title_key), 11, '#9CA3AF')
        col.addWidget(self.title)
        self.path = ElidedLabel(tr('未选择'))
        col.addWidget(self.path)
        row.addWidget(text_host, 1, Qt.AlignVCenter)
        chevron = IconWidget(FIF.CHEVRON_DOWN_MED, self)
        chevron.setFixedSize(px(12), px(12))
        row.addWidget(chevron, 0, Qt.AlignVCenter)

    def mouseReleaseEvent(self, event):
        try:
            self.choose_requested.emit()
        except RuntimeError:
            pass
        super().mouseReleaseEvent(event)

    def set_value(self, text, suffix=''):
        self.path.setFullText(str(text) if text else tr('未选择'), suffix)

    def retranslate_ui(self):
        try:
            self.title.setText(tr(self._title_key))
        except RuntimeError:
            pass


class WorkspaceDirectoryBar(QWidget):
    choose_requested = pyqtSignal(str)
    match_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        row = WrapLayout(self, spacing=px(10))
        self._tints = {'prompts': '74,141,255', 'images': '139,92,246', 'output': '52,199,89'}
        self.fields = {}
        self._titles = {'prompts': '提示词', 'images': '参考图', 'output': '保存至'}
        for key, icon in [('prompts', FIF.DOCUMENT), ('images', FIF.PHOTO), ('output', FIF.VIDEO)]:
            field = DirectoryCard(self._titles[key], icon)
            field.choose_requested.connect(lambda k=key: self.choose_requested.emit(k))
            self.fields[key] = field
            row.addWidget(field, 1)
        match_host = QWidget()
        match_row = QHBoxLayout(match_host)
        match_row.setContentsMargins(0, 0, 0, 0)
        self.match_dot = Dot(8, '#22C55E')
        match_row.addWidget(self.match_dot)
        from ..materials import is_light
        # 初始态就是「0/0 = 无任务」，声明色必须等于首帧渲染色，否则探针读到的是
        # 一个永远不会被绘制的绿（#22C55E 对 #f5f7fa 只有 2.12，本身也不达标）。
        self.match_status = label(f"{tr('已匹配')} 0/0", 12, match_tone('empty', is_light()), True)
        match_row.addWidget(self.match_status)
        self.match_button = TransparentPushButton(FIF.SEARCH, tr('匹配详情'))
        # 28px 紧凑控件档：与页头 / 目录卡的 56px 行高共用同一节奏。
        self.match_button.setFixedHeight(px(28))
        self.match_button.setMinimumWidth(px(118))
        self.match_button.setToolTip(tr('查看每个提示词绑定的参考图'))
        self.match_button.clicked.connect(self.match_requested)
        match_row.addWidget(self.match_button)
        row.addWidget(match_host)
        self._last = ({}, [], {})
        self._busy = False
        from ..materials import register_theme_callback
        register_theme_callback(self._apply_mode_style)
        self._apply_mode_style()

    def _apply_mode_style(self):
        try:
            from PyQt5.QtGui import QColor
            from ..materials import is_light, map_text_color
            light = is_light()
            alpha = 0.18 if light else 0.26
            for key, field in self.fields.items():
                rgb = self._tints.get(key, '74,141,255')
                field.glyph_host.setStyleSheet(f'background:rgba({rgb},{alpha}); border-radius:{px(9)}px;')
                tone = map_text_color('#9ca3af')
                name = tone.name() if isinstance(tone, QColor) else str(tone)
                field.path.setTextColor(QColor(name), QColor(name))
        except RuntimeError:
            pass

    def refresh(self, paths, tasks, metrics=None):
        metrics = metrics or {}
        self._last = (dict(paths), list(tasks), dict(metrics))
        self.fields['prompts'].set_value(
            paths.get('prompts'), f"  · {tr('{count} 条提示词').format(count=len(tasks))}")
        self.fields['images'].set_value(
            paths.get('images'), f"  · {tr('{count} 张图片').format(count=metrics.get('images', 0))}")
        self.fields['output'].set_value(
            paths.get('output'), f"  · {tr('{count} 个视频 · {size:.1f}GB').format(count=metrics.get('videos', 0), size=metrics.get('bytes', 0)/1024**3)}")
        matched = sum(bool(t.get('images')) for t in tasks)
        self.match_status.setText(f"{tr('已匹配')} {matched}/{len(tasks)}")
        from PyQt5.QtGui import QColor
        from ..materials import is_light
        # 整行统一一种语义色：全匹配=绿、部分匹配=琥珀、无任务=灰。
        # 三档都走 match_tone()，与 __init__ 的声明共用同一张表（C2a 覆盖链路断点）。
        if not tasks:
            kind = 'empty'
        elif matched == len(tasks):
            kind = 'all'
        else:
            kind = 'partial'
        tone = match_tone(kind, is_light())
        self.match_status.setTextColor(QColor(tone), QColor(tone))

    def set_busy(self, busy):
        self._busy = bool(busy)
        busy = bool(busy)
        reason = tr('队列、匹配扫描或下载进行中，完成后可选择目录或查看匹配详情')
        for field in self.fields.values():
            field.setEnabled(not busy)
            field.setToolTip(reason if busy else tr('选择目录'))
        self.match_button.setEnabled(not busy)
        self.match_button.setToolTip(reason if busy else tr('查看每个提示词绑定的参考图'))

    def retranslate_ui(self):
        """语言切换后重建目录条文案；目录路径与匹配数字保持不变。"""
        try:
            for key, field in self.fields.items():
                field.retranslate_ui()
            self.match_button.setText(tr('匹配详情'))
            paths, tasks, metrics = self._last
            self.refresh(paths, tasks, metrics)
            self.set_busy(self._busy)
        except RuntimeError:
            pass
