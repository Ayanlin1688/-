"""Image/video reverse-analysis workspace powered by Gemini multimodal chat."""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
import threading
import time
from pathlib import Path

import requests
from PyQt5.QtCore import QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFrame, QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect, QHBoxLayout, QLabel,
    QListView, QListWidget, QListWidgetItem, QPlainTextEdit,
    QRadioButton, QButtonGroup, QToolButton, QVBoxLayout, QWidget,
)
from PyQt5.QtGui import QColor, QFont, QIcon, QPixmap
from qfluentwidgets import ComboBox, FluentIcon as FIF, IconWidget, LineEdit, PrimaryPushButton, PushButton

from core.ecommerce.analysis import analyze_stream
from core.i18n import register_retranslate, tr
from core.line_routing import resolve_line
from core.replica_director import extract_frame, plan_shots, probe_duration
from core.skill_registry import SkillRegistry, SkillRegistryError
from .. import materials
from ..components.glass_surface import GlassSurface
from ..components.empty_state import EmptyStateWidget
from ..responsive import WrapLayout, scrollable_body
from ..tokens import px
from ui import tokens as _tokens


def _metric(name, base):
    """Resolve a Phase-1 metric token. The px(base) branch is only a
    pre-landing fallback for the parallel foundation change; once the token
    exists it is already interface-scaled and used verbatim."""
    value = getattr(_tokens, name, None)
    return px(base) if value is None else value


def _font_px(name, base):
    value = _tokens.FONT.get(name) if isinstance(getattr(_tokens, 'FONT', None), dict) else None
    return px(base) if value is None else value


_SYSTEM = (
    '你是短视频与电商视觉拆解专家。只描述画面中可验证的事实，禁止编造品牌、价格、'
    '尺寸或功效。中文分析，图片必须覆盖主体、环境、动作动态、构图、光影、色彩调色、'
    '材质纹理、VFX、氛围、相机设定十个维度；视频按镜头输出镜头类型、相机动作、'
    '主体与动作、环境细节。每段最后给出可直接复用的英文 Image/Video Generation Prompt。'
)
_USER = (
    '请反推参考素材。图片：按十个维度逐项分析，最后输出英文 Image Generation Prompt；'
    '视频：逐镜【镜头 01】输出镜头类型、相机动作、主体与动作、环境细节，并在每镜后输出'
    '英文 Video Generation Prompt。用清晰分段，不要输出 JSON。'
)
# 兜底列表：只在 set_catalog() 拿不到目录时用。正常路径是 model_catalog 从
# 中转站 /v1/models 实时拉取 → changed 信号 → set_catalog() 按 gemini- 前缀
# 过滤后填充下拉框（见下方 set_catalog / main_window 的接线），也就是
# 「上游有什么 Gemini 就上什么」。
# 这里只留上游确实存在的名字：4-argon / 3.8-flash / 3.1-pro-preview /
# 3.5-flash-lite 在中转站并不存在（2026-12-16 复测 /v1/models 的 gemini 系
# 只有 gemini-4-neon / gemini-4-hydrogen / gemini-4-carbon），留着会让
# 首次打开时默认选中一个请求必然失败的模型。
_GEMINI_FALLBACK = ('gemini-4-neon', 'gemini-4-hydrogen', 'gemini-4-carbon')
_EXT = {'video': ('.mp4', '.webm', '.mov'), 'image': ('.png', '.jpg', '.jpeg', '.webp')}


class _AnalysisWorker(QThread):
    success = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, config, model, mode, source, skill_text='', parent=None):
        super().__init__(parent)
        self.config = config
        self.model = model
        self.mode = mode
        self.source = source
        self.skill_text = skill_text

    def _download(self, url):
        response = requests.get(url, stream=True, timeout=(10, 60))
        response.raise_for_status()
        suffix = Path(url.split('?', 1)[0]).suffix.lower()
        if suffix not in _EXT[self.mode]:
            suffix = _EXT[self.mode][0]
        handle, path = tempfile.mkstemp(prefix='reverse-source-', suffix=suffix)
        size = 0
        with open(handle, 'wb') as stream:
            for chunk in response.iter_content(256 * 1024):
                if not chunk:
                    continue
                size += len(chunk)
                if size > 200 * 1024 * 1024:
                    raise ValueError('URL 文件超过 200MB')
                stream.write(chunk)
        return Path(path)

    def run(self):
        temp = []
        try:
            line = resolve_line(self.config, 'chat')
            key = line.get('api_key', '')
            if not key:
                raise ValueError('请先在设置中配置 API 密钥')
            if str(self.source).startswith(('http://', 'https://')):
                source = self._download(self.source)
                temp.append(source)
            else:
                source = Path(self.source)
            if not source.is_file():
                raise ValueError('文件不存在，请重新选择')
            references = []
            if self.mode == 'video':
                duration = probe_duration(source)
                shots = plan_shots(duration) if duration > 0 else [dict(index=1, start=0, duration=0)]
                for shot in shots[:6]:
                    frame = Path(tempfile.mkstemp(prefix='reverse-frame-', suffix='.jpg')[1])
                    temp.append(frame)
                    if extract_frame(source, shot['start'], frame):
                        references.append(str(frame))
                if not references:
                    raise ValueError('无法读取参考视频，请换一个 MP4/WEBM/MOV')
                prompt = _USER + f'\n参考视频共 {len(shots)} 段，已抽取 {len(references)} 帧。'
            else:
                references = [str(source)]
                prompt = _USER
            if self.skill_text:
                prompt += '\n\n' + self.skill_text
            content, _reasoning = analyze_stream(
                line['base_url'], key, self.model, _SYSTEM, prompt,
                reference_paths=references, timeout=(15, 180))
            self.success.emit(content.strip())
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            for path in temp:
                try:
                    Path(path).unlink()
                except OSError:
                    pass


class _ProbeWorker(QThread):
    success = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config

    def run(self):
        try:
            line = resolve_line(self.config, 'chat')
            key = line.get('api_key', '')
            if not key:
                raise ValueError('请先在设置中配置 API 密钥')
            response = requests.get(line['base_url'].rstrip('/') + '/models',
                                    headers={'Authorization': f'Bearer {key}'}, timeout=(8, 20))
            response.raise_for_status()
            self.success.emit('连接正常')
        except Exception as error:
            self.failed.emit(str(error))


class _MediaDropZone(GlassSurface):
    files_dropped = pyqtSignal(list)
    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent, radius=12, elevated=False)
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(px(110))
        self.setProperty('dragOver', False)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            self.setProperty('dragOver', True)
            self.style().unpolish(self)
            self.style().polish(self)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.setProperty('dragOver', False)
        self.style().unpolish(self)
        self.style().polish(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.setProperty('dragOver', False)
        self.style().unpolish(self)
        self.style().polish(self)
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class _MediaThumbCard(QFrame):
    """缩略图卡片：左上角浮雕序号徽章，右上角悬停红色删除圆点。"""
    remove_requested = pyqtSignal(str)

    def __init__(self, path, index, icon, name, parent=None):
        super().__init__(parent)
        self.path = path
        self.setObjectName('mediaReverseThumbCard')
        self.setFixedSize(px(108), px(124))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(6), px(6), px(6), px(6))
        layout.setSpacing(px(4))

        preview_wrap = QFrame(self)
        preview_wrap.setObjectName('mediaReverseThumbPreview')
        preview_wrap.setFixedSize(px(96), px(88))
        self.thumb_label = QLabel(preview_wrap)
        self.thumb_label.setGeometry(0, 0, px(96), px(88))
        self.thumb_label.setAlignment(Qt.AlignCenter)
        pixmap = icon.pixmap(px(92), px(84))
        if not pixmap.isNull():
            self.thumb_label.setPixmap(
                pixmap.scaled(px(92), px(84), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )

        self.index_badge = QLabel(f'{index}', preview_wrap)
        self.index_badge.setObjectName('mediaReverseThumbIndex')
        self.index_badge.setAlignment(Qt.AlignCenter)
        self.index_badge.setGeometry(px(4), px(4), px(22), px(18))

        self.remove_btn = QToolButton(preview_wrap)
        self.remove_btn.setObjectName('mediaReverseThumbDelete')
        self.remove_btn.setText('×')
        self.remove_btn.setCursor(Qt.PointingHandCursor)
        self.remove_btn.setGeometry(px(72), px(4), px(20), px(20))
        self.remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.path))
        self._remove_fx = QGraphicsOpacityEffect(self.remove_btn)
        self._remove_fx.setOpacity(0.0)
        self.remove_btn.setGraphicsEffect(self._remove_fx)
        layout.addWidget(preview_wrap)

        self.name_label = QLabel(name, self)
        self.name_label.setObjectName('mediaReverseThumbName')
        self.name_label.setAlignment(Qt.AlignCenter)
        self.name_label.setToolTip(str(path))
        layout.addWidget(self.name_label)

    def enterEvent(self, event):
        super().enterEvent(event)
        self._remove_fx.setOpacity(1.0)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._remove_fx.setOpacity(0.0)


class MediaReversePage(QWidget):
    history_changed = pyqtSignal()

    def __init__(self, config_manager, parent=None):
        super().__init__(parent)
        self.config_manager = config_manager
        self._worker = None
        self._queue = []
        self._files = []
        self._history = []
        self._selected_history_entry = None
        self._history_path = Path(config_manager.path).with_name('media_reverse_history.json')
        self.artifact_dir = Path(config_manager.path).with_name('media_reverse')
        self.skill_registry = SkillRegistry(Path(config_manager.path).with_name('skills.json'))
        self.selected_skill_id = None
        self._ensure_default_skill()
        self._load_history()
        self.setObjectName('mediaReversePage')
        self._build_ui()
        self.refresh_appearance()
        register_retranslate(self)
        self.retranslate_ui()

    def _ensure_default_skill(self):
        if any(skill.name == 'visual-analysis' for skill in self.skill_registry.skills.values()):
            return
        source = Path(__file__).resolve().parents[2] / 'skills' / 'visual-analysis' / 'SKILL.md'
        try:
            self.skill_registry.import_skill_md_file(source)
        except (OSError, SkillRegistryError, ValueError):
            pass

    def _enabled_skills(self):
        return [skill for skill in self.skill_registry.list_skills() if skill.enabled]

    def _refresh_skill_combo(self):
        enabled_skills = self._enabled_skills()
        self.skill_combo.blockSignals(True)
        self.skill_combo.clear()
        if not enabled_skills:
            self.skill_combo.addItem(tr('暂无技能'), userData=None)
            self.skill_combo.setEnabled(False)
            self.selected_skill_id = None
            self.skill_combo.blockSignals(False)
            return
        self.skill_combo.setEnabled(True)
        self.skill_combo.addItem(tr('默认 visual-analysis'), userData=None)
        for skill in enabled_skills:
            self.skill_combo.addItem(skill.name or skill.id, userData=skill.id)
        index = self.skill_combo.findData(self.selected_skill_id) if self.selected_skill_id else 0
        self.skill_combo.setCurrentIndex(index if index >= 0 else 0)
        if self.skill_combo.currentIndex() <= 0:
            self.selected_skill_id = None
        self.skill_combo.blockSignals(False)

    def _on_skill_changed(self, index):
        self.selected_skill_id = self.skill_combo.itemData(index)

    def _skill_instructions_for_worker(self):
        skill_id = self.selected_skill_id
        if skill_id:
            skill = self.skill_registry.get(skill_id)
            if skill is not None and skill.enabled:
                return skill.instructions
        for skill in self.skill_registry.list_skills():
            if skill.name == 'visual-analysis' and skill.enabled:
                return skill.instructions
        return ''

    def _load_history(self):
        try:
            value = json.loads(self._history_path.read_text(encoding='utf-8'))
            self._history = value if isinstance(value, list) else []
        except (OSError, ValueError):
            self._history = []

    def _save_history(self):
        try:
            self._history_path.parent.mkdir(parents=True, exist_ok=True)
            self._history_path.write_text(json.dumps(self._history[-50:], ensure_ascii=False, indent=2),
                                          encoding='utf-8')
        except OSError:
            pass

    # ---- C1：可注入二次确认的清空历史接口（spec-v3811-ux §2/§6.1） ----
    def _build_clear_confirm_dialog(self, record_count):
        """只构造确认框，不进入 exec_()；测试可直接断言默认焦点与文案。"""
        dialog = QDialog(self)
        dialog.setObjectName('mediaReverseClearConfirmDialog')
        dialog.setWindowTitle(tr('清空历史记录？'))
        dialog.setMinimumWidth(px(360))
        inset = _metric('CONTENT_INSET', 16)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(inset, inset, inset, inset)
        layout.setSpacing(_tokens.SPACE['md'] if isinstance(getattr(_tokens, 'SPACE', None), dict) else px(12))

        title = QLabel(tr('清空历史记录？'), dialog)
        title.setObjectName('mediaReverseClearConfirmTitle')
        title_font = title.font()
        title_font.setPixelSize(_font_px('subtitle', 15))
        title_font.setBold(True)
        title.setFont(title_font)
        layout.addWidget(title)

        body = QLabel(tr('将删除全部 {count} 条历史记录。此操作不可撤销；如有输出文件，'
                         '可选择一并移入回收站或仅删除记录。').format(count=record_count), dialog)
        body.setObjectName('mediaReverseClearConfirmBody')
        body.setWordWrap(True)
        layout.addWidget(body)

        # 有产出文件时才提供「可逆删除」选项；沿用项目 recycle_file，
        # 无回收站能力时自动退化为「仅清空记录」，不永久删文件。
        artifacts = [entry.get('artifact_path') for entry in self._history
                     if entry.get('artifact_path')]
        recycle = None
        if artifacts:
            try:
                from ..history_cleanup import recycle_file  # noqa: F401
            except ImportError:
                pass
            else:
                keep = QRadioButton(tr('仅清空记录，保留结果文件'), dialog)
                keep.setChecked(True)
                recycle = QRadioButton(tr('清空记录并将结果文件移入回收站'), dialog)
                layout.addWidget(keep)
                layout.addWidget(recycle)

        footer = QHBoxLayout()
        footer.setSpacing(_tokens.SPACE['lg'] if isinstance(getattr(_tokens, 'SPACE', None), dict) else px(16))
        footer.addStretch(1)
        cancel = PushButton(tr('取消'), dialog)
        cancel.setObjectName('mediaReverseClearCancel')
        clear = PushButton(tr('清空记录'), dialog)
        clear.setObjectName('mediaReverseClearConfirmBtn')
        cancel.clicked.connect(dialog.reject)
        clear.clicked.connect(dialog.accept)
        footer.addWidget(cancel)
        footer.addWidget(clear)
        layout.addLayout(footer)
        dialog.cancelButton = cancel
        dialog.clearButton = clear
        # 误触防护：默认焦点/Enter 落在「取消」，危险按钮文案是具体动作。
        cancel.setDefault(True)
        cancel.setFocus()
        dialog._clear_recycle_option = recycle
        return dialog

    def _default_clear_confirm(self, record_count):
        """生产默认确认框：标题「清空历史记录？」、危险按钮、默认焦点「取消」。

        Esc / 取消 / 关闭按钮均走 QDialog.reject()，状态零改变。
        offscreen 测试不要调用它——注入 confirm_fn 即可，避免 exec_() 阻塞。
        """
        dialog = self._build_clear_confirm_dialog(record_count)
        result = dialog.exec_()
        recycle = getattr(dialog, '_clear_recycle_option', None)
        self._clear_recycle_files = bool(
            result == QDialog.Accepted and recycle is not None and recycle.isChecked())
        dialog.deleteLater()
        return result

    def _do_clear_history(self):
        """真正执行清空：可逆删除（可选）→ 清记录 → 写回 → 空态 → 广播。"""
        if getattr(self, '_clear_recycle_files', False):
            try:
                from ..history_cleanup import recycle_file
            except ImportError:
                recycle_file = None
            if recycle_file is not None:
                for entry in list(self._history):
                    artifact = str(entry.get('artifact_path') or '')
                    if not artifact:
                        continue
                    try:
                        recycle_file(artifact)
                    except (OSError, ValueError):
                        pass
        self._clear_recycle_files = False
        self._history = []
        self._save_history()
        self._selected_history_entry = None
        self.history_list.clear()
        self.analysis_edit.clear()
        self.prompt_result_edit.clear()
        self.retry_button.setEnabled(False)
        self._refresh_history()
        self.history_changed.emit()

    def clear_history(self, record_count=None, confirm_fn=None, on_clear=None):
        """C1 清空入口的可注入接口。

        confirm_fn(count) -> QDialog.Accepted | QDialog.Rejected；
        生产默认 self._default_clear_confirm（真实二次确认框），
        测试注入回调避免 exec_() 阻塞；on_clear 可替换为 spy。
        返回 True=已清空，False=取消/空历史（状态零改变）。
        """
        count = len(self._history) if record_count is None else int(record_count)
        if count <= 0 or not self._history:
            return False
        confirm_fn = confirm_fn or self._default_clear_confirm
        if confirm_fn(count) != QDialog.Accepted:
            return False
        (on_clear or self._do_clear_history)()
        return True

    def _on_clear_history_clicked(self):
        self.clear_history(len(self._history))

    def _build_ui(self):
        body = scrollable_body(self)
        body.setContentsMargins(px(22), px(20), px(22), px(22))
        body.setSpacing(px(14))

        header_row = QHBoxLayout()
        header_row.setSpacing(px(12))
        from ..shell.page_header import PageHeader
        self.page_header = PageHeader(
            title=tr('图片/视频反推'),
            caption=tr('上传图片或视频，AI 自动拆解视觉维度并生成可用提示词'))
        self.title_label = self.page_header.title_label
        self.subtitle = self.page_header.caption_label
        self.mediaReverseTitle = self.title_label
        self.mediaReverseSubtitle = self.subtitle
        header_row.addWidget(self.page_header, 1)
        body.addLayout(header_row)

        columns = QHBoxLayout()
        columns.setSpacing(px(16))

        self.history_rail = GlassSurface(self, radius=16, refraction=False)
        self.history_rail.setObjectName('mediaReverseHistoryCard')
        self.history_rail.setMinimumWidth(px(268))
        self.history_rail.setMaximumWidth(px(308))
        left = QVBoxLayout(self.history_rail)
        # C1：右内距统一 CONTENT_INSET(16)，左右差 ≤2px。
        left.setContentsMargins(px(14), px(16), _metric('CONTENT_INSET', 16), px(14))
        left.setSpacing(px(10))
        rail_top = QHBoxLayout()
        rail_top.setSpacing(px(8))
        history_label = QLabel(tr('历史记录'), self.history_rail)
        history_label.setObjectName('mediaReverseSection')
        rail_top.addWidget(history_label, 1, Qt.AlignBaseline)
        self.new_analysis_button = PushButton(tr('+ 新建分析'), self.history_rail)
        self.new_analysis_button.setObjectName('mediaReverseNewBtn')
        self.new_analysis_button.clicked.connect(self._new_analysis)
        rail_top.addWidget(self.new_analysis_button, 0, Qt.AlignBaseline)
        # C1：标题行右侧文字按钮（FONT.caption/text2、hover→text1），
        # 命中高 ≥CONTROL_H，与标题同 QHBoxLayout 且 AlignBaseline。
        self.clear_history_button = QToolButton(self.history_rail)
        self.clear_history_button.setObjectName('mediaReverseClearHistory')
        self.clear_history_button.setText(tr('清空记录'))
        self.clear_history_button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.clear_history_button.setCursor(Qt.PointingHandCursor)
        self.clear_history_button.setAccessibleName(tr('清空全部历史记录'))
        self.clear_history_button.setToolTip(tr('暂无记录可清空'))
        self.clear_history_button.setMinimumHeight(_metric('CONTROL_H', 32))
        self.clear_history_button.clicked.connect(self._on_clear_history_clicked)
        rail_top.addWidget(self.clear_history_button, 0, Qt.AlignBaseline)
        left.addLayout(rail_top)
        self.history_list = QListWidget(self.history_rail)
        self.history_list.setObjectName('mediaReverseHistoryList')
        self.history_list.setSpacing(px(3))
        self.history_list.itemClicked.connect(self._show_history)
        left.addWidget(self.history_list, 1)
        # C1 空态：ICON.lg(24) + FONT.caption/text3「暂无历史记录」，间距 EMPTY_GAP(12)。
        icon_size = _tokens.ICON['lg'] if isinstance(getattr(_tokens, 'ICON', None), dict) else 24
        self.history_empty = EmptyStateWidget(
            FIF.HISTORY, tr('暂无历史记录'),
            tr('上传图片或视频后，解析记录会显示在这里'),
            self.new_analysis_button.text(), parent=None, icon_size=icon_size,
            action_slot=self._new_analysis)
        self.history_empty.setObjectName('mediaReverseHistoryEmpty')
        self.history_empty_title = self.history_empty.title_label
        self.history_empty_title.setObjectName('mediaReverseHistoryEmptyTitle')
        # 规范断言用的通用别名（spec-v3811-ux §5 C1 占位名 history.empty_label）。
        self.empty_label = self.history_empty_title
        self.history_empty_hint = self.history_empty.caption_label
        self.history_empty_hint.setObjectName('mediaReverseHistoryEmptyHint')
        self.history_empty_action = self.history_empty.action_button
        left.addWidget(self.history_empty, 1)
        self.history_empty.hide()
        columns.addWidget(self.history_rail, 0)

        right = QVBoxLayout()
        right.setSpacing(px(14))

        self.toolbar_card = GlassSurface(self, radius=16, refraction=False)
        self.toolbar_card.setObjectName('mediaReverseToolbarCard')
        toolbar_layout = QVBoxLayout(self.toolbar_card)
        toolbar_layout.setContentsMargins(px(16), px(14), px(16), px(14))
        toolbar_layout.setSpacing(px(10))

        tools = WrapLayout(spacing=px(8))
        self.mode_combo = ComboBox(self.toolbar_card)
        self.mode_combo.addItem(tr('视频反推'), userData='video')
        self.mode_combo.addItem(tr('图片反推'), userData='image')
        self.mode_combo.hide()
        self._mode = 'video'
        self.mode_video_button = PushButton(tr('视频反推'), self.toolbar_card)
        self.mode_video_button.setCheckable(True)
        self.mode_video_button.setChecked(True)
        self.mode_video_button.setObjectName('mediaReverseTabActive')
        self.mode_video_button.clicked.connect(lambda: self._set_mode('video'))
        tools.addWidget(self.mode_video_button)
        self.mode_image_button = PushButton(tr('图片反推'), self.toolbar_card)
        self.mode_image_button.setCheckable(True)
        self.mode_image_button.setObjectName('mediaReverseTab')
        self.mode_image_button.clicked.connect(lambda: self._set_mode('image'))
        tools.addWidget(self.mode_image_button)
        self.model_combo = ComboBox(self.toolbar_card)
        self._set_model_names(_GEMINI_FALLBACK)
        tools.addWidget(self.model_combo)
        self.skill_combo = ComboBox(self.toolbar_card)
        self.skill_combo.currentIndexChanged.connect(self._on_skill_changed)
        tools.addWidget(self.skill_combo)
        self._refresh_skill_combo()
        self.test_button = PushButton(tr('测试连通性'), self.toolbar_card)
        self.test_button.clicked.connect(self._test_connection)
        tools.addWidget(self.test_button)
        toolbar_layout.addLayout(tools)

        radio_row = QHBoxLayout()
        radio_row.setSpacing(px(16))
        self.radio_group = QButtonGroup(self.toolbar_card)
        self.radio_file = QRadioButton(tr('上传文件'), self.toolbar_card)
        self.radio_file.setChecked(True)
        self.radio_url = QRadioButton(tr('填写URL'), self.toolbar_card)
        self.radio_group.addButton(self.radio_file, 0)
        self.radio_group.addButton(self.radio_url, 1)
        radio_row.addWidget(self.radio_file)
        radio_row.addWidget(self.radio_url)
        radio_row.addStretch(1)
        self.status_label = QLabel(self.toolbar_card)
        self.status_label.setObjectName('mediaReverseStatusPill')
        self.status_label.setWordWrap(False)
        radio_row.addWidget(self.status_label)
        toolbar_layout.addLayout(radio_row)

        upload = QHBoxLayout()
        upload.setSpacing(px(8))
        self.path_edit = LineEdit(self.toolbar_card)
        self.path_edit.setPlaceholderText(tr('输入图片或视频公开直链 URL'))
        upload.addWidget(self.path_edit, 1)
        self.add_url_button = PushButton(tr('添加 URL'), self.toolbar_card)
        self.add_url_button.clicked.connect(self._add_url)
        upload.addWidget(self.add_url_button)
        self.pick_button = PushButton(tr('选择文件'), self.toolbar_card)
        self.pick_button.clicked.connect(self._pick)
        upload.addWidget(self.pick_button)
        self.analyze_button = PrimaryPushButton(tr('分析全部'), self.toolbar_card)
        self.analyze_button.setObjectName('mediaReverseAnalyzeBtn')
        self.analyze_button.clicked.connect(self._analyze)
        upload.addWidget(self.analyze_button)
        self.upload_container = QWidget(self.toolbar_card)
        self.upload_container.setLayout(upload)
        self.upload_container.hide()
        toolbar_layout.addWidget(self.upload_container)
        self.radio_file.toggled.connect(self._on_source_type_toggled)

        self.drop_zone = _MediaDropZone(self.toolbar_card)
        self.drop_zone.setObjectName('mediaReverseDropZone')
        drop_layout = QVBoxLayout(self.drop_zone)
        drop_layout.setContentsMargins(px(16), px(14), px(16), px(14))
        self.drop_hint = QLabel(tr('＋\n点我或拖拽上传（支持多选）'), self.drop_zone)
        self.drop_hint.setObjectName('mediaReverseDropHint')
        self.drop_hint.setAlignment(Qt.AlignCenter)
        self.drop_hint.setWordWrap(True)
        drop_layout.addWidget(self.drop_hint)
        self.drop_zone.files_dropped.connect(self._add_paths)
        self.drop_zone.clicked.connect(self._pick)
        toolbar_layout.addWidget(self.drop_zone)

        self.files_list = QListWidget(self.toolbar_card)
        self.files_list.setObjectName('mediaReverseFilesList')
        self.files_list.setViewMode(QListView.IconMode)
        self.files_list.setIconSize(QSize(px(88), px(88)))
        self.files_list.setGridSize(QSize(px(104), px(124)))
        self.files_list.setResizeMode(QListView.Adjust)
        self.files_list.setWrapping(True)
        self.files_list.setSpacing(px(8))
        self.files_list.setMaximumHeight(px(142))
        self.files_list.itemClicked.connect(self._on_file_item_clicked)
        toolbar_layout.addWidget(self.files_list)

        self.progress_bar_widget = QWidget(self.toolbar_card)
        self.progress_bar_widget.setObjectName('mediaReverseProgressDock')
        progress_layout = QVBoxLayout(self.progress_bar_widget)
        progress_layout.setContentsMargins(px(12), px(10), px(12), px(10))
        progress_layout.setSpacing(px(8))
        chips_row = QHBoxLayout()
        chips_row.setSpacing(px(8))
        self.queue_pills_container = QWidget(self.progress_bar_widget)
        self.queue_pills_layout = QHBoxLayout(self.queue_pills_container)
        self.queue_pills_layout.setContentsMargins(0, 0, 0, 0)
        self.queue_pills_layout.setSpacing(px(6))
        chips_row.addWidget(self.queue_pills_container)
        self.stop_button = PushButton(tr('停止'), self.progress_bar_widget)
        self.stop_button.setObjectName('mediaReverseStopButton')
        self.stop_button.clicked.connect(self._stop_analysis)
        chips_row.addWidget(self.stop_button)
        chips_row.addStretch(1)
        progress_layout.addLayout(chips_row)
        self.loading_indicator = QLabel(tr('正在分析，请稍候...'), self.progress_bar_widget)
        self.loading_indicator.setObjectName('mediaReverseLoadingIndicator')
        self.loading_indicator.setAlignment(Qt.AlignCenter)
        progress_layout.addWidget(self.loading_indicator)
        self._pulse_step = 0
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(380)
        self._pulse_timer.timeout.connect(self._tick_loading_pulse)
        self.progress_bar_widget.hide()
        toolbar_layout.addWidget(self.progress_bar_widget)

        right.addWidget(self.toolbar_card)

        results_header = QHBoxLayout()
        self.results_title = QLabel(tr('分析结果'), self)
        self.results_title.setObjectName('mediaReverseResultsTitle')
        results_header.addWidget(self.results_title)
        results_header.addStretch(1)
        self.retry_button = PushButton(tr('重试'), self)
        self.retry_button.setEnabled(False)
        self.retry_button.clicked.connect(self._retry_selected)
        results_header.addWidget(self.retry_button)
        right.addLayout(results_header)

        result_columns = QHBoxLayout()
        result_columns.setSpacing(px(14))

        self.analysis_card = GlassSurface(self, radius=16, refraction=False)
        self.analysis_card.setObjectName('mediaReverseEditorCard')
        analysis_box = QVBoxLayout(self.analysis_card)
        analysis_box.setContentsMargins(0, 0, 0, 0)
        analysis_box.setSpacing(0)
        analysis_head = QFrame(self.analysis_card)
        analysis_head.setObjectName('mediaReverseEditorHead')
        analysis_head_layout = QHBoxLayout(analysis_head)
        analysis_head_layout.setContentsMargins(px(14), px(10), px(14), px(10))
        self.analysis_title = QLabel(tr('拆解分析'), analysis_head)
        self.analysis_title.setObjectName('mediaReverseEditorHeadTitle')
        analysis_head_layout.addWidget(self.analysis_title, 1)
        self.copy_analysis_button = PushButton(tr('复制'), analysis_head)
        self.copy_analysis_button.setObjectName('mediaReverseCopyBtn')
        self.copy_analysis_button.clicked.connect(
            lambda: QApplication.clipboard().setText(self.analysis_edit.toPlainText()))
        analysis_head_layout.addWidget(self.copy_analysis_button, 0, Qt.AlignRight)
        analysis_box.addWidget(analysis_head)
        self.analysis_edit = QPlainTextEdit(self.analysis_card)
        self.analysis_edit.setObjectName('mediaReverseCodeViewport')
        self.analysis_edit.setReadOnly(True)
        self.analysis_edit.setMinimumHeight(px(360))
        analysis_box.addWidget(self.analysis_edit, 1)

        self.prompt_card = GlassSurface(self, radius=16, refraction=False)
        self.prompt_card.setObjectName('mediaReverseEditorCard')
        prompt_box = QVBoxLayout(self.prompt_card)
        prompt_box.setContentsMargins(0, 0, 0, 0)
        prompt_box.setSpacing(0)
        prompt_head = QFrame(self.prompt_card)
        prompt_head.setObjectName('mediaReverseEditorHead')
        prompt_head_layout = QHBoxLayout(prompt_head)
        prompt_head_layout.setContentsMargins(px(14), px(10), px(14), px(10))
        self.prompt_title = QLabel(tr('生成提示词'), prompt_head)
        self.prompt_title.setObjectName('mediaReverseEditorHeadTitle')
        prompt_head_layout.addWidget(self.prompt_title, 1)
        self.copy_prompt_button = PushButton(tr('复制'), prompt_head)
        self.copy_prompt_button.setObjectName('mediaReverseCopyBtn')
        self.copy_prompt_button.clicked.connect(
            lambda: QApplication.clipboard().setText(self.prompt_result_edit.toPlainText()))
        prompt_head_layout.addWidget(self.copy_prompt_button, 0, Qt.AlignRight)
        prompt_box.addWidget(prompt_head)
        self.prompt_result_edit = QPlainTextEdit(self.prompt_card)
        self.prompt_result_edit.setObjectName('mediaReverseCodeViewport')
        self.prompt_result_edit.setReadOnly(True)
        self.prompt_result_edit.setMinimumHeight(px(360))
        prompt_box.addWidget(self.prompt_result_edit, 1)

        result_columns.addWidget(self.analysis_card, 1)
        result_columns.addWidget(self.prompt_card, 1)
        right.addLayout(result_columns, 1)
        columns.addLayout(right, 1)
        body.addLayout(columns)
        self._refresh_history()

    def _set_model_names(self, names):
        self.model_combo.clear()
        for name in names:
            self.model_combo.addItem(name, userData=name)

    def set_catalog(self, catalog):
        snapshot = catalog.snapshot() if hasattr(catalog, 'snapshot') else catalog
        names = []
        for name in snapshot if isinstance(snapshot, dict) else ():
            if isinstance(name, str) and name.casefold().startswith('gemini-'):
                record = snapshot.get(name, {})
                if isinstance(record, dict) and record.get('available', True) is False:
                    continue
                names.append(name)
        self._set_model_names(names or _GEMINI_FALLBACK)

    def _set_mode(self, mode):
        self._mode = mode
        self.mode_video_button.setChecked(mode == 'video')
        self.mode_image_button.setChecked(mode == 'image')
        self.mode_video_button.setObjectName('mediaReverseTabActive' if mode == 'video' else 'mediaReverseTab')
        self.mode_image_button.setObjectName('mediaReverseTabActive' if mode == 'image' else 'mediaReverseTab')
        for button in (self.mode_video_button, self.mode_image_button):
            button.style().unpolish(button)
            button.style().polish(button)
        index = self.mode_combo.findData(mode)
        if index >= 0:
            self.mode_combo.setCurrentIndex(index)

    def _on_source_type_toggled(self):
        is_file = self.radio_file.isChecked()
        self.upload_container.setVisible(not is_file)
        self.drop_zone.setVisible(is_file)

    def _ensure_add_more_item(self):
        count = self.files_list.count()
        if count > 0 and self.files_list.item(count - 1).data(Qt.UserRole) == '__add_more__':
            if len(self._files) >= 8:
                self.files_list.takeItem(count - 1)
            return
        if len(self._files) < 8 and self._files:
            more_item = QListWidgetItem(tr('+ 继续添加'))
            more_item.setIcon(FIF.ADD.icon())
            more_item.setTextAlignment(Qt.AlignHCenter | Qt.AlignBottom)
            more_item.setData(Qt.UserRole, '__add_more__')
            self.files_list.addItem(more_item)

    def _on_file_item_clicked(self, item):
        if item.data(Qt.UserRole) == '__add_more__':
            self._pick()

    def _pick(self):
        mode = self._mode
        if mode == 'video':
            paths, _ = QFileDialog.getOpenFileNames(self, tr('选择视频'), '', 'Video (*.mp4 *.webm *.mov)')
        else:
            paths, _ = QFileDialog.getOpenFileNames(self, tr('选择图片'), '', 'Image (*.png *.jpg *.jpeg *.webp)')
        self._add_paths(paths)

    def _add_paths(self, paths):
        for path in paths or ():
            self._add_file(path)

    def _new_analysis(self):
        self._files.clear()
        self.files_list.clear()
        self.analysis_edit.clear()
        self.prompt_result_edit.clear()
        self.status_label.setText(tr('已添加 0/8'))
        self._selected_history_entry = None
        self.retry_button.setEnabled(False)

    @staticmethod
    def _file_display_name(path):
        value = str(path)
        if value.startswith(('http://', 'https://')):
            name = Path(value.split('?', 1)[0]).name
            return name or value
        return Path(value).name

    def _file_icon(self, path):
        value = str(path)
        if value.startswith(('http://', 'https://')):
            return FIF.LINK.icon()
        suffix = Path(value).suffix.lower()
        if suffix in _EXT['video']:
            try:
                frame = Path(tempfile.mkstemp(prefix='reverse-thumb-', suffix='.jpg')[1])
            except OSError:
                return FIF.VIDEO.icon()
            try:
                if extract_frame(value, 0, frame):
                    pixmap = QPixmap(str(frame))
                    if not pixmap.isNull():
                        return QIcon(pixmap)
            finally:
                try:
                    frame.unlink()
                except OSError:
                    pass
            return FIF.VIDEO.icon()
        pixmap = QPixmap(value)
        if not pixmap.isNull():
            return QIcon(pixmap)
        return FIF.PHOTO.icon()

    def _rebuild_files_list(self):
        self.files_list.clear()
        for idx, path in enumerate(self._files, start=1):
            item = QListWidgetItem()
            item.setSizeHint(QSize(px(110), px(126)))
            item.setData(Qt.UserRole, path)
            self.files_list.addItem(item)
            card = _MediaThumbCard(
                path,
                idx,
                self._file_icon(path),
                self._file_display_name(path),
                self.files_list,
            )
            card.remove_requested.connect(self._remove_file)
            self.files_list.setItemWidget(item, card)
        self._ensure_add_more_item()
        self.status_label.setText(tr('已添加 {count}/8').format(count=len(self._files)))

    def _remove_file(self, path):
        if path in self._files:
            self._files.remove(path)
            self._rebuild_files_list()

    def _add_file(self, path):
        if len(self._files) >= 8:
            self.status_label.setText(tr('最多添加 8 个文件'))
            return
        if path in self._files:
            return
        self._files.append(path)
        self._rebuild_files_list()

    def _add_url(self):
        value = self.path_edit.text().strip()
        if not value.startswith(('http://', 'https://')):
            self.status_label.setText(tr('请输入有效的 HTTP/HTTPS URL'))
            return
        self._add_file(value)
        self.path_edit.clear()

    def _tick_loading_pulse(self):
        dots = ['●  ○  ○', '○  ●  ○', '○  ○  ●']
        self._pulse_step = (self._pulse_step + 1) % len(dots)
        self.loading_indicator.setText(f"{dots[self._pulse_step]}\n{tr('正在分析，请稍候...')}")

    def _stop_analysis(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.terminate()
            self._worker = None
        self._queue.clear()
        self._pulse_timer.stop()
        self.progress_bar_widget.hide()
        self.analyze_button.setEnabled(True)
        self.status_label.setText(tr('分析已停止'))

    def _update_queue_pills(self, total_count, current_idx, failed_idx=None):
        while self.queue_pills_layout.count() > 0:
            item = self.queue_pills_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for i in range(1, total_count + 1):
            lbl = QLabel(self.queue_pills_container)
            lbl.setObjectName('mediaReverseQueuePill')
            if failed_idx and i in failed_idx:
                lbl.setText(f'{i} ×')
                lbl.setProperty('pillState', 'error')
            elif i < current_idx:
                lbl.setText(f'{i} √')
                lbl.setProperty('pillState', 'done')
            else:
                lbl.setText(f'{i} …')
                lbl.setProperty('pillState', 'active')
            self.queue_pills_layout.addWidget(lbl)

    def _analyze(self):
        if self._worker is not None and self._worker.isRunning():
            return
        if not self._files:
            self.status_label.setText(tr('请先选择文件或添加 URL'))
            return
        self._queue = list(self._files)
        self._total_queue_count = len(self._queue)
        self._processed_count = 0
        self._failed_indices = set()
        self.progress_bar_widget.show()
        self._pulse_timer.start()
        self._start_next()

    def _start_next(self):
        if not self._queue:
            self.analyze_button.setEnabled(True)
            self._pulse_timer.stop()
            self.progress_bar_widget.hide()
            self.status_label.setText(tr('分析完成'))
            return
        self._processed_count += 1
        self._update_queue_pills(self._total_queue_count, self._processed_count, self._failed_indices)
        source = self._queue.pop(0)
        self._current_source = source
        self.status_label.setText(tr('正在分析：{name}').format(name=Path(source).name))
        self.analyze_button.setEnabled(False)
        worker = _AnalysisWorker(self.config_manager.config,
                                 self.model_combo.currentData(), self._mode,
                                 source, self._skill_instructions_for_worker(), self)
        self._worker = worker
        worker.success.connect(self._done)
        worker.failed.connect(self._failed)
        worker.success.connect(lambda: self._release(worker))
        worker.failed.connect(lambda: self._release(worker))
        worker.start()

    def _release(self, worker):
        if self._worker is worker:
            self._worker = None
        self._start_next()
        worker.deleteLater()

    def _done(self, text):
        source = getattr(self, '_current_source', '')
        analysis, prompt = self._split_result(text)
        self.analysis_edit.setPlainText(analysis)
        self.prompt_result_edit.setPlainText(prompt)
        artifact = self._save_artifact(source, analysis, prompt)
        self._history.append({'time': time.strftime('%Y-%m-%d %H:%M:%S'),
                              'mode': self._mode,
                              'source': source, 'text': text, 'artifact_path': artifact})
        self._save_history()
        self._refresh_history()
        self.history_changed.emit()

    def _failed(self, message):
        self._failed_indices.add(self._processed_count)
        self.status_label.setText(tr('分析失败：{message}').format(message=message))
        self._history.append({'time': time.strftime('%Y-%m-%d %H:%M:%S'),
                              'mode': self._mode,
                              'source': '', 'text': '', 'status': 'failed', 'error': message})
        self._save_history()
        self._refresh_history()

    def _save_artifact(self, source, analysis, prompt):
        try:
            self.artifact_dir.mkdir(parents=True, exist_ok=True)
            suffix = '.json'
            digest = hashlib.sha1(str(source).encode('utf-8')).hexdigest()[:20]
            target = self.artifact_dir / (digest + suffix)
            target.write_text(json.dumps({'source': source, 'analysis': analysis,
                                          'prompt': prompt}, ensure_ascii=False, indent=2),
                              encoding='utf-8')
            return str(target)
        except OSError:
            return ''

    def _refresh_history(self):
        self.history_list.clear()
        rows = list(reversed(self._history[-50:]))
        self.history_list.setVisible(bool(rows))
        self.history_empty.setVisible(not rows)
        # C1 空历史兜底：按钮 disabled + tooltip 说明原因（X2 防错 / a11y）。
        self.clear_history_button.setEnabled(bool(rows))
        self.clear_history_button.setToolTip('' if rows else tr('暂无记录可清空'))
        current_date = None
        mode_labels = {'video': tr('视频反推'), 'image': tr('图片反推')}
        pal = materials.palette()
        muted = QColor(pal['text3'])
        for index, entry in enumerate(rows):
            time_value = str(entry.get('time') or '')
            date = time_value[:10]
            if date != current_date:
                current_date = date
                header = QListWidgetItem(f"—  {date or tr('未知日期')}")
                header.setFlags(Qt.ItemIsEnabled)
                header.setData(Qt.UserRole, None)
                header.setForeground(muted)
                font = header.font()
                font.setPointSize(max(9, font.pointSize() - 1))
                font.setBold(True)
                header.setFont(font)
                self.history_list.addItem(header)
            mode_label = mode_labels.get(entry.get('mode'), entry.get('mode') or '')
            time_label = time_value[11:16] if len(time_value) >= 16 else time_value
            is_failed = entry.get('status') == 'failed'
            dot = '×' if is_failed else '·'
            status_label = tr('失败') if is_failed else tr('成功')
            row_item = QListWidgetItem(f"  {dot}  {mode_label} · {time_label} · {status_label}")
            row_item.setData(Qt.UserRole, index)
            self.history_list.addItem(row_item)

    def _show_history(self, item):
        rows = list(reversed(self._history[-50:]))
        index = item.data(Qt.UserRole)
        if index is None or not (0 <= index < len(rows)):
            return
        entry = rows[index]
        text = entry.get('text') or entry.get('error', '')
        analysis, prompt = self._split_result(text)
        self.analysis_edit.setPlainText(analysis)
        self.prompt_result_edit.setPlainText(prompt)
        self._selected_history_entry = entry
        self.retry_button.setEnabled(bool(entry.get('source')))

    def _retry_selected(self):
        entry = getattr(self, '_selected_history_entry', None)
        if not entry:
            return
        source = entry.get('source')
        if not source:
            return
        if self._worker is not None and self._worker.isRunning():
            return
        self._queue = [source]
        self._start_next()

    _PROMPT_MARKER_RE = re.compile(
        r'生成提示词|Image\s+Generation\s+Prompt|Video\s+Generation\s+Prompt|Prompt\s*[:：]',
        re.IGNORECASE,
    )

    @staticmethod
    def _split_result(text):
        match = MediaReversePage._PROMPT_MARKER_RE.search(text)
        if not match or match.start() <= 0:
            return text.strip(), ''
        idx = match.start()
        line_start = text.rfind('\n', 0, idx) + 1
        prefix = text[line_start:idx]
        split_pos = line_start if re.fullmatch(r'[#\s]*', prefix) else idx
        return text[:split_pos].strip(), text[split_pos:].strip()

    def _test_connection(self):
        if getattr(self, '_probe', None) is not None and self._probe.isRunning():
            return
        self.test_button.setEnabled(False)
        self.status_label.setText(tr('正在测试连通性…'))
        probe = _ProbeWorker(self.config_manager.config, self)
        self._probe = probe
        probe.success.connect(lambda message: self.status_label.setText(message))
        probe.failed.connect(lambda message: self.status_label.setText(tr('连接失败：{message}').format(message=message)))
        probe.finished.connect(lambda: self.test_button.setEnabled(True))
        probe.finished.connect(probe.deleteLater)
        probe.start()

    def refresh_appearance(self):
        pal = materials.palette()
        light = bool(pal.get('light'))
        ar, ag, ab = pal['accent_rgb']
        a2r, a2g, a2b = pal['accent2_rgb']
        card_bg = 'rgb(255,255,255)' if light else 'rgba(17,26,49,0.88)'
        card_border = 'rgb(226,232,240)' if light else 'rgba(120,147,196,0.22)'
        sub_bg = 'rgb(248,250,252)' if light else 'rgba(13,20,38,0.85)'
        head_bg = 'rgb(241,245,249)' if light else 'rgba(24,35,64,0.88)'
        hover_bg = f'rgba({ar},{ag},{ab},0.08)'
        sel_bg = f'qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 rgba({ar},{ag},{ab},0.16), stop:1 rgba({a2r},{a2g},{a2b},0.08))'
        text1 = pal['text1']
        text2 = pal['text2']
        text3 = pal['text3']
        danger = pal['error']

        # C1 空态：ICON.lg + FONT.caption/text3 + EMPTY_GAP(12)。
        caption_font = QFont()
        caption_font.setPixelSize(_font_px('caption', 12))
        self.history_empty_title.setFont(caption_font)
        # QSS 在 polish 阶段生效，避免 StrongBodyLabel 自带 18px 覆盖 FONT.caption。
        self.history_empty_title.setStyleSheet(
            f'color:{text3}; background:transparent; font-size:{_font_px("caption", 12)}px;')
        self.history_empty.layout().setSpacing(_metric('EMPTY_GAP', 12))

        mono_font = QFont('Consolas')
        mono_font.setStyleHint(QFont.Monospace)
        mono_font.setPointSize(10)
        for vp in (self.analysis_edit, self.prompt_result_edit):
            vp.setFont(mono_font)

        for card in (self.history_rail, self.toolbar_card, self.analysis_card, self.prompt_card):
            if card.graphicsEffect() is None:
                fx = QGraphicsDropShadowEffect(card)
                fx.setBlurRadius(px(22))
                fx.setOffset(0, px(4))
                fx.setColor(QColor(15, 23, 42, 16) if light else QColor(0, 0, 0, 75))
                card.setGraphicsEffect(fx)

        self.setStyleSheet(
            f'#mediaReverseTitle {{ font-size:20px; font-weight:700; color:{text1}; }}'
            f'#mediaReverseSubtitle {{ font-size:12px; color:{text2}; }}'
            f'#mediaReverseSection, #mediaReverseResultsTitle {{ font-size:14px; font-weight:700; color:{text1}; }}'
            f'#mediaReverseHistoryCard, #mediaReverseToolbarCard, #mediaReverseEditorCard {{'
            f'  background:{card_bg}; border:1px solid {card_border}; border-radius:16px;'
            f'}}'
            f'#mediaReverseNewBtn {{ border-radius:10px; padding:4px 10px; font-weight:600; }}'
            f'#mediaReverseClearHistory {{ background:transparent; border:none; padding:0;'
            f'  min-height:{_metric("CONTROL_H", 32)}px; color:{text2};'
            f'  font-size:{_font_px("caption", 12)}px; }}'
            f'#mediaReverseClearHistory:hover {{ color:{text1}; }}'
            f'#mediaReverseClearHistory:disabled {{ color:{text3}; }}'
            f'#mediaReverseClearConfirmTitle {{ color:{text1}; }}'
            f'#mediaReverseClearConfirmBody {{ color:{text2}; }}'
            f'#mediaReverseClearConfirmBtn {{ background:{danger}; color:rgb(255,255,255);'
            f'  border:none; border-radius:8px; padding:4px 14px; font-weight:600;'
            f'  min-height:{_metric("CONTROL_H", 32)}px; }}'
            f'#mediaReverseClearConfirmBtn:hover {{ border:1px solid {text1}; }}'
            f'#mediaReverseClearCancel {{ border-radius:8px; padding:4px 14px;'
            f'  min-height:{_metric("CONTROL_H", 32)}px; }}'
            f'#mediaReverseHistoryList {{ background:transparent; border:none; outline:none; color:{text2}; }}'
            f'#mediaReverseHistoryList::item {{ border-radius:10px; padding:7px 10px; margin:1px 0; }}'
            f'#mediaReverseHistoryList::item:hover {{ background:{hover_bg}; color:{text1}; }}'
            f'#mediaReverseHistoryList::item:selected {{ background:{sel_bg}; color:rgb({ar},{ag},{ab}); font-weight:600; }}'
            f'#mediaReverseTab {{ border-radius:10px; padding:5px 14px; border:1px solid {card_border}; background:{sub_bg}; color:{text2}; }}'
            f'#mediaReverseTabActive {{'
            f'  border-radius:10px; padding:5px 14px; font-weight:600;'
            f'  background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 rgb({ar},{ag},{ab}), stop:1 rgb({a2r},{a2g},{a2b}));'
            f'  color:rgb(255,255,255); border:none;'
            f'}}'
            f'#mediaReverseStatusPill {{'
            f'  border-radius:8px; padding:3px 10px; font-size:12px; font-weight:600;'
            f'  background:rgba({ar},{ag},{ab},0.10); color:rgb({ar},{ag},{ab});'
            f'  border:1px solid rgba({ar},{ag},{ab},0.22);'
            f'}}'
            f'#mediaReverseDropZone {{'
            f'  background:{sub_bg}; border:1.5px dashed rgba({ar},{ag},{ab},0.35); border-radius:14px;'
            f'}}'
            f'#mediaReverseDropZone:hover, #mediaReverseDropZone[dragOver="true"] {{'
            f'  background:rgba({ar},{ag},{ab},0.08); border-color:rgb({ar},{ag},{ab});'
            f'}}'
            f'#mediaReverseDropHint {{ color:{text2}; font-size:13px; font-weight:500; }}'
            f'#mediaReverseFilesList {{ background:transparent; border:none; }}'
            f'#mediaReverseThumbCard {{ background:{sub_bg}; border:1px solid {card_border}; border-radius:12px; }}'
            f'#mediaReverseThumbPreview {{ background:transparent; border:none; border-radius:8px; }}'
            f'#mediaReverseThumbIndex {{'
            f'  background:rgba(15,23,42,0.72); color:rgb(255,255,255);'
            f'  border-radius:6px; font-size:10px; font-weight:700;'
            f'}}'
            f'#mediaReverseThumbDelete {{'
            f'  background:rgb(239,68,68); color:rgb(255,255,255);'
            f'  border:none; border-radius:10px; font-size:10px; font-weight:700;'
            f'}}'
            f'#mediaReverseThumbDelete:hover {{ background:rgb(220,38,38); }}'
            f'#mediaReverseThumbName {{ color:{text3}; font-size:11px; }}'
            f'#mediaReverseProgressDock {{'
            f'  background:{sub_bg}; border:1px solid rgba({ar},{ag},{ab},0.25); border-radius:12px;'
            f'}}'
            f'#mediaReverseQueuePill {{ border-radius:8px; padding:2px 9px; font-weight:600; font-size:11px; }}'
            f'#mediaReverseQueuePill[pillState="error"] {{ background:rgba(239,68,68,0.12); color:rgb(239,68,68); border:1px solid rgba(239,68,68,0.35); }}'
            f'#mediaReverseQueuePill[pillState="done"] {{ background:rgba(34,197,94,0.12); color:rgb(34,197,94); border:1px solid rgba(34,197,94,0.35); }}'
            f'#mediaReverseQueuePill[pillState="active"] {{ background:rgba({ar},{ag},{ab},0.12); color:rgb({ar},{ag},{ab}); border:1px solid rgba({ar},{ag},{ab},0.35); }}'
            f'#mediaReverseLoadingIndicator {{ color:rgb({ar},{ag},{ab}); font-size:13px; font-weight:600; padding:4px 0; }}'
            f'#mediaReverseEditorHead {{'
            f'  background:{head_bg}; border-bottom:1px solid {card_border};'
            f'  border-top-left-radius:16px; border-top-right-radius:16px;'
            f'}}'
            f'#mediaReverseEditorHeadTitle {{ color:{text1}; font-size:13px; font-weight:700; }}'
            f'#mediaReverseCopyBtn {{ border-radius:8px; padding:3px 12px; font-size:12px; font-weight:600; }}'
            f'#mediaReverseCodeViewport {{'
            f'  background:{sub_bg}; color:{text1}; border:none;'
            f'  border-bottom-left-radius:16px; border-bottom-right-radius:16px;'
            f'  padding:14px 16px; selection-background-color:rgba({ar},{ag},{ab},0.25);'
            f'}}'
        )

    refresh_colors = refresh_appearance

    def retranslate_ui(self):
        self.title_label.setText(tr('图片/视频反推'))
        self.page_header.set_caption(tr('上传图片或视频，AI 自动拆解视觉维度并生成可用提示词'))
        self.history_empty_title.setText(tr('暂无历史记录'))
        self.history_empty_hint.setText(tr('上传图片或视频后，解析记录会显示在这里'))
        self.clear_history_button.setText(tr('清空记录'))
        self.clear_history_button.setAccessibleName(tr('清空全部历史记录'))
        self.history_empty_action.setText(self.new_analysis_button.text())
        self.mode_combo.setItemText(0, tr('视频反推'))
        self.mode_combo.setItemText(1, tr('图片反推'))
        self.mode_video_button.setText(tr('视频反推'))
        self.mode_image_button.setText(tr('图片反推'))
        self.test_button.setText(tr('测试连通性'))
        self.path_edit.setPlaceholderText(tr('选择文件或粘贴图片/视频 URL'))
        self.pick_button.setText(tr('选择文件'))
        self.add_url_button.setText(tr('添加 URL'))
        self.analyze_button.setText(tr('分析全部'))
        self.status_label.setText(tr('已添加 0/8'))

    def shutdown_workers(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(1500)
