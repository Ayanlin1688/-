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
from PyQt5.QtCore import QSize, Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QListView, QListWidget, QListWidgetItem, QPlainTextEdit,
    QRadioButton, QButtonGroup, QVBoxLayout, QWidget,
)
from PyQt5.QtGui import QIcon, QPixmap
from qfluentwidgets import ComboBox, FluentIcon as FIF, LineEdit, PrimaryPushButton, PushButton

from core.ecommerce.analysis import analyze_stream
from core.i18n import register_retranslate, tr
from core.line_routing import resolve_line
from core.replica_director import extract_frame, plan_shots, probe_duration
from core.skill_registry import SkillRegistry, SkillRegistryError
from ..responsive import WrapLayout, scrollable_body
from ..theme import style_controls, style_page
from ..tokens import px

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
_GEMINI_FALLBACK = ('gemini-4-argon', 'gemini-4-carbon', 'gemini-4-hydrogen',
                    'gemini-4-neon', 'gemini-3.8-flash', 'gemini-3.1-pro-preview')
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


class _MediaDropZone(QFrame):
    files_dropped = pyqtSignal(list)
    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(px(110))

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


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

    def _build_ui(self):
        body = scrollable_body(self)
        body.setContentsMargins(px(20), px(20), px(20), px(20))
        body.setSpacing(px(14))
        self.title_label = QLabel(self)
        self.title_label.setObjectName('mediaReverseTitle')
        body.addWidget(self.title_label)
        self.subtitle = QLabel(self)
        self.subtitle.setObjectName('mediaReverseSubtitle')
        self.subtitle.setWordWrap(True)
        body.addWidget(self.subtitle)
        columns = QHBoxLayout()
        columns.setSpacing(px(14))
        left = QVBoxLayout()
        history_label = QLabel(tr('历史记录'), self)
        history_label.setObjectName('mediaReverseSection')
        left.addWidget(history_label)
        self.new_analysis_button = PushButton(tr('+ 新建分析'), self)
        self.new_analysis_button.clicked.connect(self._new_analysis)
        left.addWidget(self.new_analysis_button)
        self.history_list = QListWidget(self)
        self.history_list.setMinimumWidth(px(260))
        self.history_list.setMaximumWidth(px(300))
        self.history_list.itemClicked.connect(self._show_history)
        left.addWidget(self.history_list, 1)
        columns.addLayout(left, 0)
        right = QVBoxLayout()
        tools = WrapLayout(spacing=px(8))
        self.mode_combo = ComboBox(self)
        self.mode_combo.addItem(tr('视频反推'), userData='video')
        self.mode_combo.addItem(tr('图片反推'), userData='image')
        self.mode_combo.hide()
        self._mode = 'video'
        self.mode_video_button = PushButton(tr('视频反推'), self)
        self.mode_video_button.setCheckable(True)
        self.mode_video_button.setChecked(True)
        self.mode_video_button.setObjectName('mediaReverseTabActive')
        self.mode_video_button.clicked.connect(lambda: self._set_mode('video'))
        tools.addWidget(self.mode_video_button)
        self.mode_image_button = PushButton(tr('图片反推'), self)
        self.mode_image_button.setCheckable(True)
        self.mode_image_button.setObjectName('mediaReverseTab')
        self.mode_image_button.clicked.connect(lambda: self._set_mode('image'))
        tools.addWidget(self.mode_image_button)
        self.model_combo = ComboBox(self)
        self._set_model_names(_GEMINI_FALLBACK)
        tools.addWidget(self.model_combo)
        self.skill_combo = ComboBox(self)
        self.skill_combo.currentIndexChanged.connect(self._on_skill_changed)
        tools.addWidget(self.skill_combo)
        self._refresh_skill_combo()
        self.test_button = PushButton(tr('测试连通性'), self)
        self.test_button.clicked.connect(self._test_connection)
        tools.addWidget(self.test_button)
        right.addLayout(tools)
        radio_row = QHBoxLayout()
        radio_row.setSpacing(px(16))
        self.radio_group = QButtonGroup(self)
        self.radio_file = QRadioButton(tr('上传文件'), self)
        self.radio_file.setChecked(True)
        self.radio_url = QRadioButton(tr('填写URL'), self)
        self.radio_group.addButton(self.radio_file, 0)
        self.radio_group.addButton(self.radio_url, 1)
        radio_row.addWidget(self.radio_file)
        radio_row.addWidget(self.radio_url)
        radio_row.addStretch(1)
        right.addLayout(radio_row)
        upload = QHBoxLayout()
        self.path_edit = LineEdit(self)
        self.path_edit.setPlaceholderText(tr('输入图片或视频公开直链 URL'))
        upload.addWidget(self.path_edit, 1)
        self.add_url_button = PushButton(tr('添加 URL'), self)
        self.add_url_button.clicked.connect(self._add_url)
        upload.addWidget(self.add_url_button)
        self.pick_button = PushButton(tr('选择文件'), self)
        self.pick_button.clicked.connect(self._pick)
        upload.addWidget(self.pick_button)
        self.analyze_button = PrimaryPushButton(tr('▶ 分析全部'), self)
        self.analyze_button.clicked.connect(self._analyze)
        upload.addWidget(self.analyze_button)
        self.upload_container = QWidget(self)
        self.upload_container.setLayout(upload)
        self.upload_container.hide()
        right.addWidget(self.upload_container)
        self.radio_file.toggled.connect(self._on_source_type_toggled)
        self.drop_zone = _MediaDropZone(self)
        drop_layout = QVBoxLayout(self.drop_zone)
        drop_layout.setContentsMargins(px(12), px(10), px(12), px(10))
        self.drop_hint = QLabel(tr('＋\n点我或拖拽上传（支持多选）'), self.drop_zone)
        self.drop_hint.setAlignment(Qt.AlignCenter)
        self.drop_hint.setWordWrap(True)
        drop_layout.addWidget(self.drop_hint)
        self.drop_zone.files_dropped.connect(self._add_paths)
        self.drop_zone.clicked.connect(self._pick)
        right.addWidget(self.drop_zone)
        self.files_list = QListWidget(self)
        self.files_list.setViewMode(QListView.IconMode)
        self.files_list.setIconSize(QSize(96, 96))
        self.files_list.setGridSize(QSize(108, 128))
        self.files_list.setResizeMode(QListView.Adjust)
        self.files_list.setWrapping(True)
        self.files_list.setSpacing(6)
        self.files_list.setMaximumHeight(px(140))
        self.files_list.itemClicked.connect(self._on_file_item_clicked)
        right.addWidget(self.files_list)
        self.status_label = QLabel(self)
        self.status_label.setWordWrap(True)
        right.addWidget(self.status_label)
        self.progress_bar_widget = QWidget(self)
        progress_layout = QVBoxLayout(self.progress_bar_widget)
        progress_layout.setContentsMargins(0, px(8), 0, px(8))
        progress_layout.setSpacing(px(8))
        chips_row = QHBoxLayout()
        chips_row.setSpacing(px(8))
        self.queue_pills_container = QWidget(self.progress_bar_widget)
        self.queue_pills_layout = QHBoxLayout(self.queue_pills_container)
        self.queue_pills_layout.setContentsMargins(0, 0, 0, 0)
        self.queue_pills_layout.setSpacing(px(6))
        chips_row.addWidget(self.queue_pills_container)
        self.stop_button = PushButton(tr('■ 停止'), self.progress_bar_widget)
        self.stop_button.setObjectName('mediaReverseStopButton')
        self.stop_button.setStyleSheet('QPushButton#mediaReverseStopButton {background:rgb(239,68,68); color:white; border-radius:12px; padding:3px 12px;}')
        self.stop_button.clicked.connect(self._stop_analysis)
        chips_row.addWidget(self.stop_button)
        chips_row.addStretch(1)
        progress_layout.addLayout(chips_row)
        self.loading_indicator = QLabel(tr('● ● ●\n正在分析，请稍候...'), self.progress_bar_widget)
        self.loading_indicator.setAlignment(Qt.AlignCenter)
        self.loading_indicator.setStyleSheet('color:rgb(59,130,246); font-weight:600;')
        progress_layout.addWidget(self.loading_indicator)
        self.progress_bar_widget.hide()
        right.addWidget(self.progress_bar_widget)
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
        result_columns.setSpacing(px(12))
        analysis_box = QVBoxLayout()
        self.analysis_title = QLabel(tr('拆解分析'), self)
        analysis_box.addWidget(self.analysis_title)
        self.copy_analysis_button = PushButton(tr('复制'), self)
        self.copy_analysis_button.clicked.connect(
            lambda: QApplication.clipboard().setText(self.analysis_edit.toPlainText()))
        analysis_box.addWidget(self.copy_analysis_button, 0, Qt.AlignRight)
        self.analysis_edit = QPlainTextEdit(self)
        self.analysis_edit.setReadOnly(True)
        self.analysis_edit.setMinimumHeight(px(360))
        analysis_box.addWidget(self.analysis_edit, 1)
        prompt_box = QVBoxLayout()
        self.prompt_title = QLabel(tr('生成提示词'), self)
        prompt_box.addWidget(self.prompt_title)
        self.copy_prompt_button = PushButton(tr('复制'), self)
        self.copy_prompt_button.clicked.connect(
            lambda: QApplication.clipboard().setText(self.prompt_result_edit.toPlainText()))
        prompt_box.addWidget(self.copy_prompt_button, 0, Qt.AlignRight)
        self.prompt_result_edit = QPlainTextEdit(self)
        self.prompt_result_edit.setReadOnly(True)
        self.prompt_result_edit.setMinimumHeight(px(360))
        prompt_box.addWidget(self.prompt_result_edit, 1)
        result_columns.addLayout(analysis_box, 1)
        result_columns.addLayout(prompt_box, 1)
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

    def _add_file(self, path):
        if len(self._files) >= 8:
            self.status_label.setText(tr('最多添加 8 个文件'))
            return
        if path in self._files:
            return
        self._files.append(path)
        item = QListWidgetItem(self._file_display_name(path))
        item.setIcon(self._file_icon(path))
        item.setTextAlignment(Qt.AlignHCenter | Qt.AlignBottom)
        count = self.files_list.count()
        if count > 0 and self.files_list.item(count - 1).data(Qt.UserRole) == '__add_more__':
            self.files_list.insertItem(count - 1, item)
        else:
            self.files_list.addItem(item)
        self._ensure_add_more_item()
        self.status_label.setText(tr('已添加 {count}/8').format(count=len(self._files)))

    def _add_url(self):
        value = self.path_edit.text().strip()
        if not value.startswith(('http://', 'https://')):
            self.status_label.setText(tr('请输入有效的 HTTP/HTTPS URL'))
            return
        self._add_file(value)
        self.path_edit.clear()

    def _stop_analysis(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.terminate()
            self._worker = None
        self._queue.clear()
        self.progress_bar_widget.hide()
        self.analyze_button.setEnabled(True)
        self.status_label.setText(tr('分析已停止'))

    def _update_queue_pills(self, total_count, current_idx, failed_idx=None):
        while self.queue_pills_layout.count() > 0:
            item = self.queue_pills_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for i in range(1, total_count + 1):
            if failed_idx and i in failed_idx:
                lbl = QLabel(f'{i} ✕', self.queue_pills_container)
                lbl.setStyleSheet('background:rgb(254,242,242); color:rgb(239,68,68); border:1px solid rgb(252,165,165); border-radius:10px; padding:2px 8px; font-weight:600;')
            elif i < current_idx:
                lbl = QLabel(f'{i} ✔', self.queue_pills_container)
                lbl.setStyleSheet('background:rgb(240,253,244); color:rgb(34,197,94); border:1px solid rgb(187,247,208); border-radius:10px; padding:2px 8px; font-weight:600;')
            else:
                lbl = QLabel(f'{i} ⏳', self.queue_pills_container)
                lbl.setStyleSheet('background:rgb(254,243,199); color:rgb(217,119,6); border:1px solid rgb(253,230,138); border-radius:10px; padding:2px 8px; font-weight:600;')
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
        self._start_next()

    def _start_next(self):
        if not self._queue:
            self.analyze_button.setEnabled(True)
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
        current_date = None
        mode_labels = {'video': tr('视频反推'), 'image': tr('图片反推')}
        for index, entry in enumerate(rows):
            time_value = str(entry.get('time') or '')
            date = time_value[:10]
            if date != current_date:
                current_date = date
                header = QListWidgetItem(date or tr('未知日期'))
                header.setFlags(Qt.ItemIsEnabled)
                header.setData(Qt.UserRole, None)
                self.history_list.addItem(header)
            mode_label = mode_labels.get(entry.get('mode'), entry.get('mode') or '')
            time_label = time_value[11:16] if len(time_value) >= 16 else time_value
            status_label = tr('失败') if entry.get('status') == 'failed' else tr('成功')
            row_item = QListWidgetItem(f"{mode_label}  {time_label}  {status_label}")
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
        style_page(self)
        style_controls(self)
        self.setStyleSheet(
            '#mediaReverseTab {border-radius:14px; padding:4px 14px;}'
            '#mediaReverseTabActive {border-radius:14px; padding:4px 14px; background:#3B82F6; color:#FFFFFF;}'
        )

    refresh_colors = refresh_appearance

    def retranslate_ui(self):
        self.title_label.setText(tr('图片/视频反推'))
        self.subtitle.setText(tr('上传图片或视频，AI 自动拆解视觉维度并生成可用提示词'))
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
