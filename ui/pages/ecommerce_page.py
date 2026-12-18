"""Ecommerce form and queued Qt presentation of the existing Python pipeline."""
from pathlib import Path
from copy import deepcopy
from collections import deque
import os
import logging
import threading
import time
import inspect
from urllib.parse import urlsplit

from PyQt5.QtCore import QEvent, Qt, QThread, QSignalBlocker, QTimer, QPointF, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap, QTextCharFormat, QTextCursor
from PyQt5.QtWidgets import (
    QApplication, QBoxLayout, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout,
    QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)
from qfluentwidgets import (
    Action, CaptionLabel, CheckBox, ComboBox, DropDownPushButton, InfoBar, LineEdit, RoundMenu,
    PlainTextEdit, PrimaryPushButton, PushButton, SpinBox, StrongBodyLabel,
    SwitchButton, TextEdit, TitleLabel, TransparentToolButton, FluentIcon as FIF,
)

from core.ecommerce.platforms import (
    domestic, overseas, LANGUAGE_TEXT, RATIOS, MAX_PLATFORMS, detect_conflicts, get_platform,
)
from core.ecommerce.image_client import TIER_SHORT_EDGE
from core.ecommerce.manager import EcommerceImageManager
from core.api_errors import classify_connection_error
from core.i18n import tr
from core.line_routing import resolve_line
from core.line_probe import probe_line
from core.log_redaction import redact_structure, redact_text
from .. import materials, tokens
from ..components.ecommerce_result_panel import EcommerceResultCard, EcommerceResultPanel
from ..components.ecommerce_task_list import EcommerceTaskList, RESUMABLE_STATUSES
from ..components.empty_state import EmptyStateWidget
from ..components.ecommerce_step_bar import EcommerceStepBar
from ..components.ecommerce_analysis_view import EcommerceAnalysisView
from ..components.ecommerce_submission_view import EcommerceSubmissionView
from ..components.image_lightbox import ImageLightbox
from ..components.image_pickers import (
    GalleryPickerDialog, UsedImagePickerDialog,
)
from ..components.image_upload_grid import ImageUploadGrid
from ..components.platform_multi_select import PlatformMultiSelect
from ..components.model_selector import ModelPickComboBox, catalog_snapshot
from core.model_catalog import normalize_model_id
from ..components.platform_preview_dialog import PlatformPreviewDialog
from ..components.studio_dialog import StudioDialog, safe_delete_dialog
from .ecommerce_batch_page import EcommerceBatchPage
from ..file_actions import open_local
from ..responsive import CoalescedCall, WrapLayout, apply_content_grid, limit_body_text
from ..shell.tokens import CONTENT_MAX, GUTTER
from ..tokens import logical_width, px
from ..widgets.status_dot import Dot


# Parentless QThreads survive even if a containing widget is deleted externally.
# Release only on Qt's native finished signal, after run() has actually returned.
_LIVE_WORKERS = set()
def _image_filter():
    return tr('图片 (*.png *.jpg *.jpeg *.webp *.bmp)')


def _stage_text(status):
    return {
        'analyzing': tr('AI分析中'), 'generating': tr('图片生成中'), 'succeeded': tr('已完成'),
        'partial': tr('部分成功'), 'failed': tr('失败'), 'cancelled': tr('已取消'),
    }.get(status, status)


def _item_text(status):
    return {
        'pending': tr('等待'), 'running': tr('生成中'), 'succeeded': tr('成功'),
        'failed': tr('失败'), 'skipped': tr('跳过'),
    }.get(status, status)


def _paint_surface_highlight(painter, rect):
    """surface.card: 1px top highlight, matched to the workspace card material."""
    glow = QColor(255, 255, 255, 175 if materials.is_light() else 48)
    painter.setPen(QPen(glow, 1))
    inset = px(14)
    painter.drawLine(QPointF(rect.left() + inset, rect.top() + 1),
                     QPointF(rect.right() - inset, rect.top() + 1))


class _SurfaceCard(QFrame):
    """surface.card: opaque frame carrying the shared 1px top highlight."""

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        _paint_surface_highlight(painter, self.rect())
        painter.end()


class _CompletionTitleLabel(QLabel):
    """v3.8.11 E3：完成栏状态标题——可见文本 elide，全文进 tooltip。

    QLabel 没有原生 elide 模式；这里在 resize 时用 QFontMetrics.elidedText
    生成绘制文本，同时 Python 层 ``text()`` 仍返回完整文案（页面既有用例与
    i18n 树都依赖完整文本）。elide 后绘制文本始终不超过控件当前宽度，
    因此标题不会挤到右侧按钮组。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full_text = ''
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(False)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def setText(self, text):  # noqa: N802 - Qt API
        self._full_text = str(text or '')
        self.setToolTip(self._full_text)
        self._apply_elide()

    def setFont(self, font):  # noqa: N802 - Qt API
        super().setFont(font)
        self._apply_elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.FontChange:
            self._apply_elide()

    def text(self):
        return self._full_text

    def elidedText(self):
        """当前实际绘制（省略）文本，供 E3 几何/截断断言使用。"""
        return super().text()

    def _apply_elide(self):
        width = max(1, self.width())
        elided = self.fontMetrics().elidedText(self._full_text, Qt.ElideRight, width)
        if super().text() != elided:
            super().setText(elided)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elide()


class EcommerceWorker(QThread):
    group_changed = pyqtSignal(object)
    item_changed = pyqtSignal(object)
    log_message = pyqtSignal(str, str)
    analysis_content = pyqtSignal(str)
    finished = pyqtSignal(str, str)
    batch_row_changed = pyqtSignal(int, object)
    batch_row_failed = pyqtSignal(int, str)

    def __init__(self, manager_factory, arguments, cancel_event, secrets=(), *, operation='start'):
        super().__init__()
        self.manager_factory = manager_factory
        self.arguments = arguments
        self.cancel_event = cancel_event
        self.secrets = tuple(secrets)
        self.operation = operation

    def _clean(self, value):
        return redact_text(value, self.secrets)

    @staticmethod
    def _user_error(error):
        """Return the short user-facing message while retaining raw text in diagnostics."""
        return getattr(error, 'user_message', None) or str(error)

    def run(self):
        group_id = self.arguments.get('group_id', '')
        current_row_index = 0

        def on_group(record):
            nonlocal group_id
            group_id = record['group_id']
            clean_record = redact_structure(record, self._clean)
            self.group_changed.emit(clean_record)
            if self.operation == 'batch' and current_row_index:
                self.batch_row_changed.emit(current_row_index, clean_record)

        try:
            manager = self.manager_factory()
            self.secrets += (manager.api_key,)
            manager.on_group = on_group
            manager.on_item = lambda rec: self.item_changed.emit(redact_structure(rec, self._clean))
            manager.on_log = lambda msg, level: self.log_message.emit(self._clean(msg), level)
            # Forward streamed analysis content without breaking older test
            # doubles whose callback does not accept ``on_content``.
            analysis_func = getattr(manager, 'analysis_func', None)
            if analysis_func is not None:
                try:
                    signature_target = getattr(analysis_func, 'side_effect', None) or analysis_func
                    signature = inspect.signature(signature_target)
                    accepts_content = (
                        'on_content' in signature.parameters
                        or any(parameter.kind == inspect.Parameter.VAR_KEYWORD
                               for parameter in signature.parameters.values())
                    )
                except (TypeError, ValueError):
                    accepts_content = True
                if accepts_content:
                    def streaming_analysis(*args, **kwargs):
                        previous = kwargs.get('on_content')

                        def on_content(chunk):
                            if chunk:
                                self.analysis_content.emit(self._clean(chunk))
                            if previous is not None:
                                previous(chunk)

                        kwargs['on_content'] = on_content
                        return analysis_func(*args, **kwargs)

                    manager.analysis_func = streaming_analysis
            runners = {
                'start': manager.start_group,
                'regenerate': manager.regenerate_items,
                'resume': manager.resume_group,
            }
            if self.operation == 'batch':
                groups = [dict(item) for item in (self.arguments.get('groups') or ())
                          if isinstance(item, dict)]
                last_error = ''
                for position, original_arguments in enumerate(groups):
                    if self.cancel_event.is_set():
                        break
                    group_arguments = dict(original_arguments)
                    current_row_index = int(group_arguments.pop('row_index', position + 1) or position + 1)
                    try:
                        group_arguments.pop('group_id', None)
                        runners['start'](**group_arguments, cancel_event=self.cancel_event)
                    except Exception as error:  # noqa: BLE001 - 单行失败不阻断后续行
                        last_error = self._clean(self._user_error(error))
                        self.batch_row_failed.emit(current_row_index, last_error)
                        self.log_message.emit(
                            tr('批量第 {index} 行失败：{message}').format(
                                index=current_row_index, message=last_error), 'error')
                self.finished.emit(group_id, last_error)
                return
            group_id = runners[self.operation](**self.arguments, cancel_event=self.cancel_event)
            self.finished.emit(group_id, '')
        except Exception as error:
            message = self._clean(self._user_error(error))
            if self.operation == 'batch':
                groups = [item for item in (self.arguments.get('groups') or ())
                          if isinstance(item, dict)]
                for position, item in enumerate(groups, 1):
                    row_index = int(item.get('row_index') or position)
                    self.batch_row_failed.emit(row_index, message)
                    self.log_message.emit(
                        tr('批量第 {index} 行失败：{message}').format(
                            index=row_index, message=message), 'error')
            self.finished.emit(group_id, message)
        finally:
            self.manager_factory = None


class EcommerceModelProbeWorker(QThread):
    """仅在用户点击后，使用独立线程测试已选模型与线路快照。"""
    result = pyqtSignal(str, int, object)

    def __init__(self, config, capability, models, preferred_model, revision):
        super().__init__()
        self.config = config
        self.capability = capability
        self.models = models
        self.preferred_model = preferred_model
        self.revision = revision

    def run(self):
        line = resolve_line(self.config, self.capability)
        key = str(line.get('api_key') or '').strip()
        try:
            if not str(line.get('base_url') or '').strip() or not key:
                result = dict(ok=False, message=tr('未配置该能力线路'))
            else:
                result = probe_line(
                    line['base_url'], key, self.capability, models=self.models,
                    preferred_model=self.preferred_model)
            result = redact_structure(result, lambda value: redact_text(value, (key,)))
        except Exception as error:
            result = dict(ok=False, message=tr(classify_connection_error(error)['message']))
        self.result.emit(self.capability, self.revision, result)


class EcommercePage(QWidget):
    idle = pyqtSignal()
    history_records_changed = pyqtSignal()
    line_changed = pyqtSignal()

    def __init__(self, config_manager, parent=None):
        super().__init__(parent)
        self.setObjectName('ecommercePage')
        self.config_manager = config_manager
        self._worker = None
        self.cancel_event = threading.Event()
        self._secrets = ()
        self._group = None
        self._items = {}
        self._reasoning_chunks = deque(maxlen=200)
        self._prompt_items = {}
        self._right_state = 'idle'
        self._right_launch_stage = None
        self._submission_round_no = 0
        self._submission_round_keys = set()
        self._submission_phase_active = False
        self._submission_submitted = 0
        self._submission_submitted_keys = set()
        self._analysis_timer = QTimer(self)
        self._analysis_timer.setInterval(1000)
        self._analysis_timer.timeout.connect(self._tick_analysis)
        self._analysis_started_at = None
        self._analysis_last_reasoning_at = None
        self._analysis_model_name = ''
        self._analysis_group_id = None
        self._analysis_failed = False
        self.item_labels = {}
        self._logs = []
        self._logged_group_errors = {}
        self._history_timer = QTimer(self)
        self._history_timer.setSingleShot(True)
        self._history_timer.setInterval(160)
        self._history_timer.timeout.connect(self._flush_history_refresh)
        self._history_dirty = False
        self._history_signature = None
        self._history_persistence_available = None
        self._enrich_cache = {}
        self._history_first_show = True
        self._close_when_idle = False
        self._manager_overrides = {}
        self._batch_row_snapshot = {}
        self._batch_row_failures = set()
        self.product_image_paths = []
        self.style_image_paths = []
        self._form_cards = []
        self._model_probe_workers = {}
        self._model_probe_revisions = {'chat': 0, 'image': 0}
        self._model_probe_fingerprints = {}
        self._probe_closing = False
        # 探针缓存：同模型/线路指纹的结果直接回显（绿/红立即出现），
        # 未命中则 350ms 防抖后台自动探测，避免每次切换都点按钮。
        self._model_probe_cache = {}
        self._model_probe_cache_limit = 48
        self._model_probe_timers = {}
        self._probe_autostart = False
        for capability in ('chat', 'image'):
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(350)
            timer.timeout.connect(
                lambda capability=capability: self._auto_probe_model(capability))
            self._model_probe_timers[capability] = timer
        self._lightbox = None
        self._platform_selection_order = []
        self._picker_buttons = []
        self._single_cards = []
        self._single_card_titles = []
        self._single_layout_mode = None
        self._model_layout_mode = None
        self._single_layout_update = CoalescedCall(self, self._fit_single_columns, 80)
        defaults = config_manager.config.get('ecommerce', {})

        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.stack = QStackedWidget(self)
        self.stack.setObjectName('ecommerceStack')
        shell.addWidget(self.stack)

        # 视图 0：任务列表（参考软件「电商图制作」页，进入电商图默认页）
        self.task_view = QWidget()
        self.task_view.setObjectName('ecommerceTaskView')
        task_layout = QVBoxLayout(self.task_view)
        task_layout.setContentsMargins(px(26), px(16), px(26), px(20))
        task_layout.setSpacing(px(12))
        self.task_list = EcommerceTaskList(_stage_text, self.task_view)
        self.task_list.refresh_requested.connect(self._queue_history_refresh)
        self.task_list.view_requested.connect(self._view_history_group)
        self.task_list.resume_requested.connect(self._run_resume)
        self.task_list.open_requested.connect(self._open_history_folder)
        self.task_list.delete_requested.connect(self._delete_history_groups)
        self.task_list.batch_create_requested.connect(self._show_batch_view)
        self.task_list.new_create_requested.connect(self._start_new_creation)
        self.task_list.preview_requested.connect(self._show_platform_preview)
        # R1 内容栅格：任务列表放进独立滚动宿主，宽屏收进 1120 内容列并居中，
        # 与单制作视图共用 apply_content_grid，避免列表页在 1920 下铺满视口。
        self.task_scroll = QScrollArea(self.task_view)
        self.task_scroll.setObjectName('ecommerceTaskGridScroll')
        self.task_scroll.setFrameShape(QFrame.NoFrame)
        self.task_scroll.setWidgetResizable(True)
        self.task_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.task_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.task_scroll.setStyleSheet('QScrollArea{background:transparent;border:0;}')
        self.task_scroll.setWidget(self.task_list)
        task_layout.addWidget(self.task_scroll, 1)
        self.task_layout = task_layout
        self.stack.addWidget(self.task_view)

        # 视图 1：固定页头 + 两个独立滚动区；窄窗只改变列方向。
        self.single_view = QWidget()
        self.single_view.setObjectName('ecommerceSingleView')
        self.stack.addWidget(self.single_view)
        root, result_root = self._setup_single_columns()

        # 视图 2：批量制作（共享默认 + 30 行表格 + 草稿持久化）。
        # 批量页包含草稿恢复和大量图片/表格控件，首次进入电商页时不需要
        # 立即构造；保留稳定的 stack/view 容器，首次访问 batch_page 时再实例化。
        self._batch_page = None
        self.batch_view = QWidget()
        self.batch_view.setObjectName('ecommerceBatchView')
        batch_layout = QVBoxLayout(self.batch_view)
        batch_layout.setContentsMargins(0, 0, 0, 0)
        batch_layout.setSpacing(0)
        self._batch_layout = batch_layout
        self.stack.addWidget(self.batch_view)
        self.stack.setCurrentIndex(0)
        for view in (self.task_view, self.single_view, self.batch_view):
            view.setAutoFillBackground(False)
        self.stack.setStyleSheet(
            'QStackedWidget#ecommerceStack {background: transparent;}'
            'QWidget#ecommerceTaskView, QWidget#ecommerceSingleView,'
            ' QWidget#ecommerceBatchView {background: transparent;}')

        self._upload_card(root)
        platform_layout = self._card(root, tr('电商平台*'))
        self.platform_card = platform_layout.parentWidget()
        self.platform_selector = PlatformMultiSelect(self.platform_card)
        self.platform_selector.changed.connect(self._platform_changed)
        self.platform_selector.limit_reached.connect(
            lambda count: self._notice(tr('最多选择 {count} 个平台').format(count=count), warning=True))
        platform_layout.addWidget(self.platform_selector)
        self.background_conflict = self._text_label()
        self.ratio_conflict = self._text_label()
        platform_layout.addWidget(self.background_conflict)
        platform_layout.addWidget(self.ratio_conflict)

        product_layout = self._card(root, tr('产品资料'))
        self.product_card = product_layout.parentWidget()
        self.product_name = LineEdit()
        self.product_name.setPlaceholderText(tr('产品名称（必填）'))
        self.product_info = PlainTextEdit()
        self.product_info.setPlaceholderText(tr('产品信息（必填）：材质、尺寸、功能、卖点、适用场景等'))
        self.product_info.setMinimumHeight(px(112))
        product_layout.addWidget(self.product_name)
        product_layout.addWidget(self.product_info)

        options = self._card(root, tr('图片配置'))
        self.options_card = options.parentWidget()
        row = WrapLayout(spacing=px(16))
        self.language = ComboBox()
        self.language.setMinimumWidth(px(220))
        self.language.setFixedHeight(px(40))
        for key, value in LANGUAGE_TEXT.items():
            self.language.addItem(tr(value), userData=key)
        self._select_data(self.language, defaults.get('language', 'zh'))
        row.addLayout(self._field(tr('图片文字语言'), self.language))
        self.tier = ComboBox()
        self.tier.addItems(list(TIER_SHORT_EDGE))
        self.tier.setCurrentText(defaults.get('default_tier', next(iter(TIER_SHORT_EDGE))))
        row.addLayout(self._field(tr('分辨率档位'), self.tier))
        options.addLayout(row)
        counts = WrapLayout(spacing=px(16))
        # 参考软件范围：轮播图 1-6 张、详情图 1-15 张。
        self.carousel_count = SpinBox()
        self.carousel_count.setRange(1, 6)
        self.carousel_count.setValue(
            self._clamp_count(defaults.get('default_carousel_count', 3), 1, 6))
        self.detail_count = SpinBox()
        self.detail_count.setRange(1, 15)
        self.detail_count.setValue(
            self._clamp_count(defaults.get('default_detail_count', 4), 1, 15))
        self.carousel_ratio, self.detail_ratio = ComboBox(), ComboBox()
        for combo, key in ((self.carousel_ratio, 'default_carousel_ratio'),
                           (self.detail_ratio, 'default_detail_ratio')):
            combo.addItems(RATIOS)
            combo.setCurrentText(defaults.get(key, RATIOS[0]))
        for title, widget in ((tr('轮播图张数'), self.carousel_count), (tr('轮播图比例'), self.carousel_ratio),
                              (tr('详情图张数'), self.detail_count), (tr('详情图比例'), self.detail_ratio)):
            counts.addLayout(self._field(title, widget))
        options.addLayout(counts)

        models = self._card(root, tr('模型设置'))
        self.models_card = models.parentWidget()
        self.model_grid = QGridLayout()
        self.model_grid.setContentsMargins(0, 0, 0, 0)
        self.model_grid.setHorizontalSpacing(px(10))
        self.model_grid.setVerticalSpacing(px(8))
        self.model_grid.setColumnStretch(0, 1)
        self.model_grid.setColumnStretch(1, 0)
        self.model_card_container = QWidget()
        self.model_card_container.setLayout(self.model_grid)
        models.addWidget(self.model_card_container)
        self.analysis_model_picker = ModelPickComboBox()
        self.analysis_model_picker.setObjectName('ecommerceAnalysisModel')
        self.analysis_model_picker.setMinimumWidth(px(260))
        self.analysis_model_picker.set_models(
            catalog_snapshot(config_manager, 'chat'),
            defaults.get('analysis_model', 'gemini-4-neon'), kind='chat')
        self.analysis_line_label = CaptionLabel()
        self.analysis_line_combo = ComboBox()
        self.analysis_line_combo.setObjectName('ecommerceAnalysisLine')
        self.analysis_line_combo.setMinimumWidth(px(200))
        self.analysis_line_combo.setMaximumWidth(px(200))
        self.sync_analysis_models_button = TransparentToolButton(FIF.SYNC)
        self.sync_analysis_models_button.setObjectName('syncAnalysisModels')
        self.sync_analysis_models_button.setToolTip(tr('同步模型'))
        self.analysis_status_dot = Dot(size=8, color='#92929b')
        self.analysis_status_dot.setObjectName('analysisStatusDot')
        self.image_model_picker = ModelPickComboBox()
        self.image_model_picker.setObjectName('ecommerceImageModel')
        self.image_model_picker.setMinimumWidth(px(260))
        self.image_model_picker.set_models(
            catalog_snapshot(config_manager, 'image'),
            defaults.get('image_model', 'gpt-image-2.5-sunburst'), kind='image')
        self.image_line_label = CaptionLabel()
        self.image_line_combo = ComboBox()
        self.image_line_combo.setObjectName('ecommerceImageLine')
        self.image_line_combo.setMinimumWidth(px(200))
        self.image_line_combo.setMaximumWidth(px(200))
        self.sync_image_models_button = TransparentToolButton(FIF.SYNC)
        self.sync_image_models_button.setObjectName('syncImageModels')
        self.sync_image_models_button.setToolTip(tr('同步模型'))
        self.image_status_dot = Dot(size=8, color='#92929b')
        self.image_status_dot.setObjectName('imageStatusDot')
        self._model_row_titles = []
        for row, title, picker, combo, label, dot, button in (
                (0, tr('AI 分析模型'), self.analysis_model_picker, self.analysis_line_combo,
                 self.analysis_line_label, self.analysis_status_dot, self.sync_analysis_models_button),
                (2, tr('图片模型'), self.image_model_picker, self.image_line_combo,
                 self.image_line_label, self.image_status_dot, self.sync_image_models_button)):
            title_label = CaptionLabel(title)
            self._model_row_titles.append(title_label)
            self.model_grid.addWidget(title_label, row, 0, 1, 5)
            for column, control in enumerate((picker, combo, label, dot, button)):
                self.model_grid.addWidget(control, row + 1, column)
            # These status dots own useful hover details, unlike passive dots.
            dot.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            dot.setToolTip(tr('未测试'))

        self.thinking_switch = SwitchButton()
        self.thinking_switch.setObjectName('ecommerceThinking')
        self.thinking_switch.setChecked(bool(defaults.get('thinking', False)))
        self.thinking_switch.setToolTip(tr(
            '开启后按模型族自动下发思考参数：DeepSeek 线路的 deepseek-chat/flash 自动切换 '
            'deepseek-v4-pro 并下发 reasoning_effort=high；Gemini 下发 thinkingConfig；'
            '其他推理模型（R1 / QwQ / o1 / o3 / o4 / Thinking 等）下发 enable_thinking；'
            'Claude 走 thinking budget；非推理模型不会盲发参数'))
        self.thinking_label = CaptionLabel(tr('深度思考'))
        self.model_grid.addWidget(self.thinking_label, 4, 0)
        self.model_grid.addWidget(self.thinking_switch, 4, 1, Qt.AlignLeft | Qt.AlignVCenter)
        self.sync_analysis_models_button.clicked.connect(lambda: self._test_selected_model('chat'))
        self.sync_image_models_button.clicked.connect(lambda: self._test_selected_model('image'))
        self.analysis_model_picker.currentTextChanged.connect(
            lambda _text: self._persist_model('analysis_model', self.analysis_model_picker.value()))
        self.image_model_picker.currentTextChanged.connect(
            lambda _text: self._persist_model('image_model', self.image_model_picker.value()))
        self.analysis_model_picker.textEdited.connect(
            lambda _text: self._persist_model('analysis_model', self.analysis_model_picker.value()))
        self.image_model_picker.textEdited.connect(
            lambda _text: self._persist_model('image_model', self.image_model_picker.value()))
        self.thinking_switch.checkedChanged.connect(
            lambda value: self._persist_model('thinking', bool(value)))
        self.analysis_line_combo.currentIndexChanged.connect(
            lambda index: self._route_changed('chat', self.analysis_line_combo, index))
        self.image_line_combo.currentIndexChanged.connect(
            lambda index: self._route_changed('image', self.image_line_combo, index))
        self._refresh_line_routes()
        self.refresh_effective_lines()
        self.refresh_model_pickers()

        actions = WrapLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(px(12))
        self.start_button = PrimaryPushButton(tr('开始生成'))
        self.cancel_button = PushButton(tr('取消'))
        self.cancel_button.setEnabled(False)
        self.start_button.clicked.connect(self.start_generation)
        self.cancel_button.clicked.connect(self.cancel_generation)
        for button in (self.start_button, self.cancel_button):
            button.setFixedHeight(px(40))
        actions.addStretch(1)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.start_button)
        root.addLayout(actions)
        root.addStretch(1)
        # 旧诊断属性保留在隐藏容器中，不再占用右栏可见布局。
        self.progress_card = QWidget(self.single_view)
        self.progress_card.hide()
        progress = QVBoxLayout(self.progress_card)
        self.stage_label = self._text_label(tr('等待开始'))
        self.summary_label = self._text_label()
        self.right_state_row = QWidget(self.right_header_host)
        status_row = WrapLayout(self.right_state_row)
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(px(12))
        status_row.addWidget(self.stage_label)
        status_row.addWidget(self.summary_label, 1)
        self.right_header_host.layout().addWidget(self.right_state_row)
        self.analysis_view = EcommerceAnalysisView(self.result_content)
        self.analysis_view.retry_requested.connect(self._retry_analysis)
        self.submission_view = EcommerceSubmissionView(self.result_content)
        self.submission_view.cancel_requested.connect(lambda: self.cancel_generation())
        self.submission_view.retry_requested.connect(lambda key: self._run_regenerate([key]))
        result_root.addWidget(self.analysis_view)
        result_root.addWidget(self.submission_view)
        self._setup_completion_bar(result_root)
        self.items_layout = QVBoxLayout()
        progress.addLayout(self.items_layout)
        self.open_output_button = PushButton(FIF.FOLDER, tr('打开输出文件夹'))
        self.open_output_button.setEnabled(False)
        self.open_output_button.clicked.connect(self.open_output)
        progress.addWidget(self.open_output_button)
        self.log_box = TextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMinimumHeight(px(160))
        self.log_box.document().setMaximumBlockCount(1000)
        progress.addWidget(self.log_box)
        self.result_panel = EcommerceResultPanel(self, config_manager=config_manager)
        self.result_panel.regenerate_requested.connect(lambda key: self._run_regenerate([key]))
        self.result_panel.regenerate_failed_requested.connect(self._run_regenerate)
        self.result_panel.regenerate_selected_requested.connect(self._run_regenerate)
        self.result_panel.log_message.connect(self._append_log)
        self.result_panel.preview_requested.connect(self._open_image_lightbox)
        self.regenerate_failed_button = self.result_panel.regenerate_failed_button
        # 完成标题由工具栏统一呈现，保留面板的选择、自适应及卡片操作。
        self.result_panel.title_label.hide()
        result_root.addWidget(self.result_panel)
        self._setup_completion_footer(result_root)
        result_root.addStretch(1)
        materials.register_theme_callback(self._refresh_colors)
        self._refresh_colors()
        self._refresh_conflicts()
        self._sync_right_states()
        self._schedule_history_refresh()
        self.body_scroll.viewport().installEventFilter(self)
        self.single_view.installEventFilter(self)
        self.task_view.installEventFilter(self)
        self.task_scroll.viewport().installEventFilter(self)
        self.body_content.installEventFilter(self)
        self.result_content.installEventFilter(self)
        # R1：页面/卡片说明限制到 ≈72 字符宽，超长自动换行。
        # E3 完成栏标题不在此列：它需要 Expanding + 单行 elide，
        # limit_body_text 会重新打开 wordWrap 并限制最大宽度，导致压按钮。
        for label in (self.single_subtitle_label, self.stage_label, self.summary_label,
                      self.empty_title_label, self.empty_subtitle_label):
            limit_body_text(label)

    # —— 视图切换（QStackedWidget：任务列表 / 单个制作 / 批量制作） ——
    TASK_VIEW, SINGLE_VIEW, BATCH_VIEW = 0, 1, 2

    @property
    def batch_page(self):
        if self._batch_page is None:
            self._batch_page = EcommerceBatchPage(self.config_manager, self)
            self._batch_page.submit_requested.connect(self._start_batch)
            self._batch_page.history_requested.connect(self.show_task_list)
            self._batch_page.single_requested.connect(self.show_single_creation)
            self._batch_page.preview_group_requested.connect(self._show_platform_preview)
            self._batch_page.detail_group_requested.connect(self._open_batch_detail)
            self._batch_page.regenerate_group_requested.connect(self._regenerate_batch_group)
            self._batch_page.stop_requested.connect(self.cancel_generation)
            self._batch_layout.addWidget(self._batch_page)
        return self._batch_page

    def current_view_index(self):
        return self.stack.currentIndex()

    def show_task_list(self):
        self.stack.setCurrentIndex(self.TASK_VIEW)
        self._fit_task_columns()
        self._schedule_history_refresh()

    def show_single_creation(self):
        self.stack.setCurrentIndex(self.SINGLE_VIEW)
        self._fit_single_columns()
        self._fit_model_columns()
        self._sync_right_states()
        QTimer.singleShot(0, self._fit_model_columns)

    def _show_batch_view(self):
        self.batch_page
        self.stack.setCurrentIndex(self.BATCH_VIEW)

    # —— 批量制作（顺序队列：每行独立 group_id） ——
    def _start_batch(self, groups):
        if self.busy:
            return
        groups = [dict(item) for item in (groups or ()) if isinstance(item, dict)]
        if not groups:
            self._notice(tr('没有可提交的行'))
            return
        config = self.config_manager.config
        lines = (resolve_line(config, 'chat'), resolve_line(config, 'image'))
        if any(not str(line.get('base_url') or '').strip()
               or not str(line.get('api_key') or '').strip() for line in lines):
            self._notice(tr('请先到“设置”页填写 API 地址与密钥；AI 分析需要含文本模型权限的密钥'))
            return
        # 批量页的模型选择已写入 config，管理器按 config 构建；不使用单制作页覆盖值。
        self._manager_overrides = {}
        self._secrets = tuple(resolve_line(config, capability).get('api_key', '')
                              for capability in ('chat', 'image'))
        self._logs.clear()
        self.log_box.clear()
        self._append_log(tr('批量制作：共 {count} 行，按顺序逐行提交').format(
            count=len(groups)), 'info')
        row_indices = {int(item.get('row_index') or 0) for item in groups}
        self._batch_row_failures.clear()
        self.batch_page.set_running(True, total=len(row_indices))
        self._batch_row_snapshot = self.batch_page.begin_run(row_indices)
        self._launch_worker(dict(groups=groups), operation='batch')

    def _open_batch_detail(self, group_id):
        if self.busy:
            self._notice(tr('批量生成中，完成后可打开详情'))
            return
        self._view_history_group(group_id)

    def _regenerate_batch_group(self, group_id):
        if self.busy:
            self._notice(tr('批量生成中，完成后可重新制作'))
            return
        store = self.config_manager.ecommerce_store()
        group = store.get_group(group_id)
        if not group:
            self._notice(tr('当前生成组不存在'))
            return
        if not self._confirm_batch_regenerate():
            return
        if group.get('status') in RESUMABLE_STATUSES:
            self._run_resume(group_id)
        else:
            keys = [item['item_id'] for item in store.list_items(group_id)]
            if not keys:
                self._notice(tr('请选择当前组中的图片'))
                return
            self._view_history_group(group_id)
            self._run_regenerate(keys)

    def _confirm_batch_regenerate(self):
        dialog = StudioDialog(self, tr('重新制作'))
        label = self._text_label(tr('确认重新制作此商品？已完成的图片重新生成可能产生费用。'))
        label.setWordWrap(True)
        dialog.body_layout.addWidget(label)
        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel = PushButton(tr('取消'), dialog)
        confirm = PrimaryPushButton(tr('重新制作'), dialog)
        cancel.clicked.connect(dialog.reject)
        confirm.clicked.connect(dialog.accept)
        actions.addWidget(cancel)
        actions.addWidget(confirm)
        dialog.body_layout.addLayout(actions)
        try:
            return dialog.exec_() == dialog.Accepted
        finally:
            safe_delete_dialog(dialog)

    @pyqtSlot(int, object)
    def _on_batch_row_changed(self, row_index, group):
        if int(row_index) not in self._batch_row_snapshot:
            return
        group = dict(group)
        manifest = group.get('manifest')
        if not isinstance(manifest, dict) or not manifest.get('items'):
            items = self.config_manager.ecommerce_store().list_items(group['group_id'])
            group['manifest'] = dict(manifest if isinstance(manifest, dict) else {}, items=items)
        self.batch_page.update_row_group(row_index, group)

    @pyqtSlot(int, str)
    def _on_batch_row_failed(self, row_index, message):
        if int(row_index) not in self._batch_row_snapshot:
            return
        self._batch_row_failures.add(int(row_index))
        self.batch_page.mark_row_failed(row_index, message)

    def _start_new_creation(self):
        """「+ 新建制作」：切到单个制作视图并清空当前制作内容。"""
        self.show_single_creation()
        self.task_list.set_manage_mode(False)
        self.product_name.clear()
        self.product_info.clear()
        self.product_image_paths = []
        self.style_image_paths = []
        self._refresh_references()
        self._clear_results()
        self.product_name.setFocus()
        self._queue_history_refresh()

    def _show_platform_preview(self, group_id):
        store = self.config_manager.ecommerce_store()
        group = store.get_group(group_id)
        if not group:
            self._notice(tr('当前生成组不存在'))
            self._queue_history_refresh()
            return
        try:
            manifest = group.get('manifest')
            manifest = dict(manifest) if isinstance(manifest, dict) else {}
            # The persisted manifest can lag behind a retry round. Store rows are
            # the unique current state for each planned image and remain the source
            # of truth for preview counts and files.
            items = store.list_items(group_id)
            manifest['items'] = [
                dict(kind=item.get('kind'), seq=item.get('seq'),
                     title=item.get('title'), file=item.get('file_path'),
                     status=item.get('status'), size=item.get('size'),
                     model=item.get('model'), error=item.get('error'))
                for item in items]
            group = dict(group, manifest=manifest)
            dialog = PlatformPreviewDialog(self, redact_structure(group, self._clean))
            try:
                from core.i18n import register_retranslate
                register_retranslate(dialog)
            except Exception:
                pass
            try:
                dialog.exec_()
            finally:
                safe_delete_dialog(dialog)
        except Exception:
            self._notice(tr('平台预览打开失败'))

    @property
    def busy(self):
        return self._worker is not None

    def _setup_single_columns(self):
        shell = QVBoxLayout(self.single_view)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.single_header = QWidget()
        self.single_header.setObjectName('ecommerceSingleHeader')
        self.single_header.setMinimumHeight(px(76))
        header = QBoxLayout(QBoxLayout.LeftToRight, self.single_header)
        header.setContentsMargins(px(48), px(12), px(48), px(12))
        header.setSpacing(px(24))
        from ..shell.page_header import PageHeader
        self.single_page_header = PageHeader(
            title=tr('电商图制作'),
            caption=tr('上传产品图，AI 自动生成电商轮播图与详情图'))
        self.single_title_label = self.single_page_header.title_label
        self.single_subtitle_label = self.single_page_header.caption_label
        header.addWidget(self.single_page_header, 1)
        self.history_tasks_button = PushButton(tr('历史任务'))
        self.history_tasks_button.setObjectName('ecommerceHistoryTasksButton')
        self.batch_creation_button = PushButton(tr('批量制作'))
        self.batch_creation_button.setObjectName('ecommerceBatchCreationButton')
        self.history_tasks_button.clicked.connect(lambda: self.show_task_list())
        self.batch_creation_button.clicked.connect(lambda: self._show_batch_view())
        self.single_navigation = QWidget()
        navigation = WrapLayout(self.single_navigation)
        navigation.setSpacing(px(12))
        for button in (self.history_tasks_button, self.batch_creation_button):
            button.setFixedHeight(px(36))
            navigation.addWidget(button)
        header.addWidget(self.single_navigation)
        self.single_header.setMaximumWidth(px(CONTENT_MAX))
        shell.addWidget(self.single_header)
        shell.setAlignment(self.single_header, Qt.AlignHCenter)

        self.single_columns_layout = QBoxLayout(QBoxLayout.LeftToRight)
        self.single_columns_layout.setContentsMargins(px(48), 0, px(48), px(24))
        self.single_columns_layout.setSpacing(px(24))
        self.single_columns_host = QWidget()
        self.single_columns_host.setMinimumWidth(0)
        self.single_columns_host.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.single_columns_host.setLayout(self.single_columns_layout)
        self.single_columns_layout.setSizeConstraint(QLayout.SetNoConstraint)
        self.single_columns_scroll = QScrollArea()
        self.single_columns_scroll.setObjectName('ecommerceColumnsScroll')
        self.single_columns_scroll.setFrameShape(QFrame.NoFrame)
        self.single_columns_scroll.setWidgetResizable(True)
        self.single_columns_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.single_columns_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.single_columns_scroll.setWidget(self.single_columns_host)
        shell.addWidget(self.single_columns_scroll, 1)
        columns = []
        for name in ('ecommerceFormScroll', 'ecommerceResultScroll'):
            area = QScrollArea()
            area.setObjectName(name)
            area.setFrameShape(QFrame.NoFrame)
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            area.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            area.setMinimumWidth(0)
            content = QWidget()
            content.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            content.setMinimumWidth(0)
            layout = QVBoxLayout(content)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(px(16))
            # 控件的内容最小宽度不能反向撑大整个页面。
            layout.setSizeConstraint(QLayout.SetNoConstraint)
            area.setWidget(content)
            self.single_columns_layout.addWidget(area, 1)
            columns.append((area, content, layout))
        self.single_columns_layout.setStretch(0, 1)
        self.single_columns_layout.setStretch(1, 1)
        self.body_scroll, self.body_content, form_root = columns[0]
        self.result_scroll, self.result_content, result_root = columns[1]

        self.right_header_host = QWidget()
        self.right_header_host.setObjectName('ecommerceRightHeaderHost')
        right_header = QVBoxLayout(self.right_header_host)
        right_header.setContentsMargins(0, 0, 0, 0)
        right_header.setSpacing(px(4))
        self.step_bar = EcommerceStepBar(self.right_header_host)
        right_header.addWidget(self.step_bar)
        result_root.addWidget(self.right_header_host)
        self.empty_state = self._single_card('ecommerceEmptyState')
        self.empty_state.setMinimumHeight(px(420))
        empty = QVBoxLayout(self.empty_state)
        empty.setContentsMargins(px(12), px(12), px(12), px(12))
        empty.setSpacing(px(8))
        glyph = QLabel()
        glyph.setFixedSize(px(40), px(40))
        inner = EmptyStateWidget(
            icon=glyph,
            title=tr('填写完左侧信息后点击「开始制作」'),
            caption=tr('AI 将自动分析产品并生成图片'),
            action=tr('点击上传产品图'),
            parent=self.empty_state,
            action_slot=self._choose_products)
        self.empty_icon = inner.icon_widget
        self.empty_title_label = inner.title_label
        self.empty_subtitle_label = inner.caption_label
        self.empty_action_button = inner.action_button
        self.empty_action_button.setObjectName('ecommerceEmptyAction')
        empty.addWidget(inner, 1)
        result_root.addWidget(self.empty_state)
        return form_root, result_root

    def _single_card(self, name):
        # 普通 QFrame 保持不透明直显，不挂载卡片入场/透明度动效。
        card = _SurfaceCard()
        card.setObjectName(name)
        card.setAttribute(Qt.WA_StyledBackground, True)
        self._single_cards.append(card)
        return card

    def _card(self, root, title, form=True):
        card = self._single_card('ecommerceSingleCard' + str(len(self._single_cards)))
        layout = QVBoxLayout(card)
        layout.setContentsMargins(px(20), px(18), px(20), px(18))
        layout.setSpacing(px(16))
        label = StrongBodyLabel(title)
        self._single_card_titles.append(label)
        layout.addWidget(label)
        root.addWidget(card)
        if form:
            self._form_cards.append(card)
        return layout

    def _fit_task_columns(self):
        """任务列表页与单制作页共用 R1 内容列：封顶 1120 且水平居中。"""
        if not hasattr(self, 'task_scroll'):
            return
        apply_content_grid(self.task_scroll, self.task_list,
                           logical_width(self.task_scroll.viewport().width()))
        # 任务列表自身有页头/按钮的最小尺寸提示；窄屏高缩放下让它跟随视口收缩，
        # 避免出现横向滚动条（与 single_columns_host 同一策略）。
        self.task_list.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def _fit_single_columns(self):
        # 两个视图共用一次 coalesced 重排；任务视图隐藏时也要拿到最终列宽。
        self._fit_task_columns()
        if not hasattr(self, 'single_columns_layout'):
            return
        if QApplication.instance().property('interactiveWindowResize'):
            return
        width = self.single_view.width()
        layout_width = logical_width(width)
        header_width = apply_content_grid(self.single_columns_scroll, self.single_columns_host,
                                          logical_width(self.single_columns_scroll.viewport().width()))
        # 页头与内容列同宽：居中对齐后 QVBoxLayout 不再把它拉伸到整页。
        self.single_header.setFixedWidth(px(header_width))
        mode = 'wide' if layout_width >= 1280 else 'stacked' if layout_width >= 900 else 'compact'
        wide = mode == 'wide'
        if mode != self._single_layout_mode:
            self._single_layout_mode = mode
            margin = px(GUTTER if wide or mode == 'stacked' else 12)
            spacing = px(24 if wide else 16 if mode == 'stacked' else 12)
            self.single_columns_layout.setDirection(
                QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom)
            self.single_columns_layout.setContentsMargins(margin, 0, margin, spacing)
            self.single_columns_layout.setSpacing(spacing)
            self.single_header.layout().setDirection(
                QBoxLayout.TopToBottom if mode == 'compact' else QBoxLayout.LeftToRight)
            self.single_header.layout().setContentsMargins(margin, px(12), margin, px(12))
            self.single_header.layout().setSpacing(px(12))
            navigation_width = sum(button.sizeHint().width() for button in (
                self.history_tasks_button, self.batch_creation_button)) + px(12)
            self.single_navigation.setMinimumWidth(0 if mode == 'compact' else navigation_width)
            self.single_columns_scroll.setVerticalScrollBarPolicy(
                Qt.ScrollBarAlwaysOff if wide else Qt.ScrollBarAsNeeded)
            for area in (self.body_scroll, self.result_scroll):
                area.setMinimumHeight(0)
                area.setMaximumHeight(16777215)
                area.setSizePolicy(QSizePolicy.Ignored,
                                   QSizePolicy.Ignored if wide else QSizePolicy.Fixed)
                area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded if wide else Qt.ScrollBarAlwaysOff)
            if wide:
                self.single_columns_host.setMinimumHeight(0)
            for card in self._single_cards:
                layout = card.layout()
                if layout is not None and card in self._form_cards + [
                        self.product_upload_card, self.style_upload_card]:
                    inset, vertical = (12, 14) if mode == 'compact' else (20, 18)
                    layout.setContentsMargins(px(inset), px(vertical), px(inset), px(vertical))
                    layout.setSpacing(px(12 if mode == 'compact' else 16))
            self.body_content.layout().setSpacing(px(12 if mode == 'compact' else 16))
            self.result_content.layout().setSpacing(px(12 if mode == 'compact' else 16))
        self.single_columns_layout.activate()
        self._fit_model_columns()
        if wide:
            policy = (Qt.ScrollBarAlwaysOn if self._right_state == 'finished'
                      and self.result_panel.cards else Qt.ScrollBarAsNeeded)
            if self.result_scroll.verticalScrollBarPolicy() != policy:
                self.result_scroll.setVerticalScrollBarPolicy(policy)
            return
        # 展开内层滚动区，由外层统一纵向滚动，完整保留表单与结果控件。
        heights = []
        for area in (self.body_scroll, self.result_scroll):
            content = area.widget()
            layout = content.layout()
            layout.activate()
            content_width = area.viewport().width()
            height = (layout.totalHeightForWidth(content_width)
                      if layout.hasHeightForWidth() else layout.sizeHint().height())
            height = max(height, layout.minimumSize().height())
            heights.append(height)
            if area.minimumHeight() != height or area.maximumHeight() != height:
                area.setFixedHeight(height)
        margins = self.single_columns_layout.contentsMargins()
        height = sum(heights) + self.single_columns_layout.spacing() + margins.top() + margins.bottom()
        if self.single_columns_host.minimumHeight() != height:
            self.single_columns_host.setMinimumHeight(height)

    def _setup_completion_bar(self, root):
        self.completion_bar = QWidget(self.result_content)
        self.completion_bar.setObjectName('ecommerceCompletionBar')
        self.completion_bar.setMinimumHeight(px(32))
        # v3.8.11 E3：标题左、按钮组右，固定横向布局，WrapLayout 的换行会把
        # 长标题与首个按钮挤到同一行。间距取运行期度量（已缩放，勿再套 px）。
        toolbar = QHBoxLayout(self.completion_bar)
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(0)
        self.completion_title_label = _CompletionTitleLabel(self.completion_bar)
        self.completion_title_label.setObjectName('ecommerceCompletionTitle')
        title_font = self.completion_title_label.font()
        # FONT 随 set_interface_scale 原地缩放，此处取运行期值，禁止再套 px()。
        title_font.setPixelSize(tokens.FONT['subtitle'])
        self.completion_title_label.setFont(title_font)
        toolbar.addWidget(self.completion_title_label, 1)
        toolbar.addSpacing(tokens.SPACE['md'])
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(px(8))
        self.completion_regenerate_button = PushButton(tr('重新生成'))
        self.completion_open_button = PushButton()
        self.completion_prompt_button = DropDownPushButton(tr('提示词'))
        self.completion_prompt_button.setMinimumWidth(px(88))
        self.completion_preview_button = PrimaryPushButton(tr('查看平台效果'))
        self.completion_regenerate_button.clicked.connect(lambda: self._run_regenerate())
        self.completion_open_button.clicked.connect(lambda: self.open_output())
        self.completion_preview_button.clicked.connect(
            lambda: self._show_platform_preview((self._group or {}).get('group_id', '')))
        for button in (self.completion_regenerate_button, self.completion_open_button,
                       self.completion_prompt_button, self.completion_preview_button):
            button.setFixedHeight(px(32))
            # 默认 QAbstractButton 的 Minimum 策略把 sizeHint 当最小值，
            # 布局不会为标题让位而压缩按钮（Fixed 反而允许压到 minimumWidth）。
            actions.addWidget(button)
        toolbar.addLayout(actions)
        self.prompt_menu = RoundMenu(parent=self)
        self.prompt_actions = []
        for source, kind in (('轮播提示词', 'carousel'), ('详情提示词', 'detail'),
                             ('复制全部', None)):
            action = Action(tr(source), self)
            action.triggered.connect(lambda _checked=False, kind=kind: self._copy_prompts(kind))
            self.prompt_menu.addAction(action)
            self.prompt_actions.append((action, source))
        self.completion_prompt_button.setMenu(self.prompt_menu)
        self._fit_completion_buttons()
        root.addWidget(self.completion_bar)

    def _fit_completion_buttons(self):
        """E3：按钮最小宽跟随当前 sizeHint，避免标题抢占横向空间时压扁按钮。"""
        if not hasattr(self, 'completion_bar'):
            return
        for button in (self.completion_regenerate_button, self.completion_open_button,
                       self.completion_prompt_button, self.completion_preview_button):
            width = button.sizeHint().width()
            if button.minimumWidth() != width:
                button.setMinimumWidth(width)

    def _setup_completion_footer(self, root):
        self.completion_footer = QWidget(self.result_content)
        self.completion_footer.setObjectName('ecommerceCompletionFooter')
        self.completion_footer.setMinimumHeight(px(44))
        footer = WrapLayout(self.completion_footer, spacing=px(8))
        footer.addStretch(1)
        self.footer_tasks_button = PushButton(tr('查看任务组'))
        self.footer_regenerate_button = PushButton(tr('重新生成'))
        self.footer_new_button = PushButton(tr('+ 新建制作'))
        self.footer_done_button = PushButton(tr('已完成'))
        self.footer_done_button.setEnabled(False)
        self.footer_tasks_button.clicked.connect(lambda: self.show_task_list())
        self.footer_regenerate_button.clicked.connect(lambda: self._run_regenerate())
        self.footer_new_button.clicked.connect(lambda: self._start_new_creation())
        for button in (self.footer_tasks_button, self.footer_regenerate_button,
                       self.footer_new_button, self.footer_done_button):
            button.setFixedHeight(px(32))
            footer.addWidget(button)
        root.addWidget(self.completion_footer)

    def _copy_prompts(self, kind=None):
        ordered = sorted(self._prompt_items.values(), key=lambda item: (
            item.get('kind') != 'carousel', item.get('seq', 0)))
        text = []
        for item in ordered:
            if kind is not None and item.get('kind') != kind:
                continue
            prompt = str(item.get('prompt') or '').strip()
            if not prompt:
                continue
            source = '轮{seq} · {title}' if item.get('kind') == 'carousel' else '详{seq} · {title}'
            text.append(tr(source).format(seq=item.get('seq', 0), title=item.get('title', ''))
                        + '\n' + prompt)
        if not text:
            self._notice(tr('暂无生成提示词'))
            return
        QApplication.clipboard().setText('\n\n'.join(text))
        InfoBar.success(title=tr('提示词'), content=tr('提示词已复制'), parent=self)

    def _right_items(self):
        """使用已有配置/清单补齐排队格，不读取磁盘或修改持久化状态。"""
        group = self._group or {}
        config = group.get('config') or {}
        manifest = group.get('manifest') or {}
        items = {}
        for kind in ('carousel', 'detail'):
            value = config.get(kind + '_count', manifest.get(kind + '_count', 0))
            try:
                count = max(0, min(200, int(value or 0)))
            except (TypeError, ValueError):
                count = 0
            for seq in range(1, count + 1):
                items[kind, seq] = dict(kind=kind, seq=seq, status='pending')
        for item in manifest.get('items') or ():
            if isinstance(item, dict):
                items[item.get('kind'), item.get('seq')] = dict(item)
        items.update(self._items)
        return list(items.values())

    def _right_progress(self, items):
        counts = {status: sum(item.get('status') == status for item in items)
                  for status in ('succeeded', 'failed')}
        totals = (self._group or {}).get('totals') or {}
        # 重生成期间 totals 仍可能是上轮终态，逐图快照是当前状态，不能叠加旧失败数。
        ok = counts['succeeded'] if items else int(totals.get('succeeded') or 0)
        failed = counts['failed'] if items else int(totals.get('failed') or 0)
        total = max(len(items), int(totals.get('total') or 0), ok + failed)
        return total, ok, failed

    def _sync_right_states(self):
        """唯一的右栏状态入口：数据驱动可见性，校验早退不改变空态。"""
        group = self._group or {}
        status = group.get('status')
        if self._analysis_failed and self._analysis_group_id == group.get('group_id'):
            state = 'analysis_failed'
        elif self._right_launch_stage:
            state = self._right_launch_stage
        elif status in ('succeeded', 'partial', 'failed', 'cancelled'):
            state = 'finished'
        elif status == 'generating':
            state = 'generating'
        elif status == 'analyzing' or self.busy:
            state = 'analyzing'
        elif self.result_panel.cards:
            state = 'finished'
        else:
            state = 'idle'
        self._right_state = state
        scroll_policy = (Qt.ScrollBarAlwaysOff if self._single_layout_mode != 'wide'
                         else Qt.ScrollBarAlwaysOn
                         if state == 'finished' and self.result_panel.cards
                         else Qt.ScrollBarAsNeeded)
        if self.result_scroll.verticalScrollBarPolicy() != scroll_policy:
            self.result_scroll.setVerticalScrollBarPolicy(scroll_policy)
        items = self._right_items()
        total, ok, failed = self._right_progress(items)
        if state == 'generating':
            # The first generating callback contains the full configured plan;
            # keep every planned cell visible while item callbacks arrive.
            if not self.submission_view.cells:
                self.submission_view.set_items(items)
            if self._submission_phase_active:
                self.submission_view.set_submission_progress(
                    self._submission_submitted, total)
            elif self._submission_round_no:
                round_total, round_success, round_failed, round_done = self.submission_view.round_item_counts(
                    self._submission_round_no)
                self.submission_view.set_round_progress(self._submission_round_no,
                                                        round_done, round_failed)
                self.submission_view.set_generation_phase(round_total, round_success,
                                                          round_failed)
            else:
                self.submission_view.set_generation_phase(total, ok, failed)
        self.submission_view.cancel_button.setEnabled(self.busy and not self.cancel_event.is_set())
        self.submission_view.cancel_button.setText(tr('取消中…') if self.busy and self.cancel_event.is_set() else tr('取消'))
        incomplete = status in ('partial', 'failed', 'cancelled') or failed > 0
        if state == 'analysis_failed':
            step_stage = 'analysis_failed'
        elif status == 'cancelled':
            step_stage = 'cancelled'
        elif state == 'finished' and incomplete:
            step_stage = 'failed'
        else:
            step_stage = state
        self.step_bar.set_stage(step_stage)
        if state == 'analyzing':
            self.step_bar.set_progress(tr('分析中… 已用时 {seconds} 秒').format(
                seconds=self.analysis_view._analysis_elapsed))
        elif state == 'generating':
            if self._submission_phase_active:
                self.step_bar.set_progress(tr('提交中') + ' ' + tr('已提交 {done}/{total}').format(
                    done=self._submission_submitted, total=total))
            else:
                self.step_bar.set_progress(tr('生成中 {done}/{total}').format(
                    done=ok + failed, total=total))
        elif state == 'analysis_failed':
            self.step_bar.set_progress(tr('分析失败'))
        elif status == 'cancelled':
            self.step_bar.set_progress(tr('已取消'))
        elif incomplete:
            self.step_bar.set_progress(tr('部分失败 {failed}/{total}').format(
                failed=failed, total=total))
        elif state == 'finished':
            self.step_bar.set_progress(tr('完成'))
        else:
            self.step_bar.set_progress('')
        for widget, visible in (
                (self.right_header_host, state != 'idle'),
                (self.right_state_row, state in ('analyzing', 'analysis_failed', 'generating')),
                (self.empty_state, state == 'idle'),
                (self.analysis_view, state in ('analyzing', 'analysis_failed')),
                (self.submission_view, state == 'generating'),
                (self.completion_bar, state == 'finished'),
                (self.result_panel, state == 'finished'),
                (self.completion_footer, state == 'finished')):
            widget.setVisible(visible)
        colors_changed = self.completion_title_label.property('hasFailures') != (failed > 0)
        if colors_changed:
            self.completion_title_label.setProperty('hasFailures', failed > 0)
        if status == 'cancelled':
            totals = group.get('totals') or {}
            cancelled = (sum(item.get('status') in ('cancelled', 'skipped') for item in items)
                         if items else int(totals.get('cancelled') or 0) + int(totals.get('skipped') or 0))
            self._set_completion_title(
                tr('已取消') + ' · ' + tr('成功 {success} / 失败 {failed} / 取消 {skipped}').format(
                    success=ok, failed=failed, skipped=cancelled))
        else:
            self._set_completion_title(
                tr('部分完成（成功 {ok} / 共 {total} 张）').format(ok=ok, total=total)
                if incomplete else tr('全部完成（{n} 张）').format(n=ok))
        self.completion_open_button.setText(tr('打开文件夹({n})').format(n=ok))
        self._fit_completion_buttons()
        self.completion_open_button.setEnabled(bool(group.get('output_dir')))
        self.completion_preview_button.setEnabled(bool(group.get('group_id')))
        for button in (self.completion_regenerate_button, self.footer_regenerate_button,
                       self.footer_new_button):
            button.setEnabled(not self.busy)
        if colors_changed:
            self._refresh_right_styles()
        self._single_layout_update.schedule()

    def _set_completion_title(self, text):
        """v3.8.11 E3 统一入口：全文 tooltip + 按当前宽度 elide，字号不降级。"""
        full = str(text or '')
        self._completion_title_text = full
        self.completion_title_label.setText(full)
        self.completion_title_label.setToolTip(full)
        self.completion_title_label._apply_elide()

    def _refresh_right_styles(self):
        error = self.completion_title_label.property('hasFailures')
        # E3：字号由 QFont(FONT.subtitle) 提供，样式表只上色，避免 13px 覆盖
        # 15px 或硬编码 HEX；颜色仍来自 palette 派生。
        self.completion_title_label.setStyleSheet(
            'font-weight: 600; color: %s;' % (
                materials.ecommerce_color('completion_error') if error else materials.text_color(1)))
        for label in (self.stage_label, self.summary_label):
            label.setStyleSheet('font-size: 12px; color: %s;' % materials.text_color(2))
        for button in (self.completion_regenerate_button, self.completion_open_button,
                       self.completion_prompt_button, self.footer_tasks_button,
                       self.footer_regenerate_button, self.footer_new_button):
            padding = '0 32px 0 12px' if button is self.completion_prompt_button else '0 12px'
            button.setStyleSheet(
                'QPushButton {background: transparent; color: %s; border: 1px solid %s;'
                ' border-radius: 8px; padding: %s;}'
                % (materials.ecommerce_color('single_button_text'),
                   materials.ecommerce_color('single_button_border'), padding))
        self._fit_completion_buttons()

    @staticmethod
    def _field(title, widget):
        layout = QVBoxLayout()
        layout.addWidget(CaptionLabel(tr(title)))
        layout.addWidget(widget)
        return layout

    @staticmethod
    def _text_label(text=''):
        label = QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        return label

    @staticmethod
    def _select_data(combo, value):
        for index in range(combo.count()):
            if combo.itemData(index) == value:
                combo.setCurrentIndex(index)
                return

    @staticmethod
    def _clamp_count(value, low, high):
        try:
            number = int(value)
        except (TypeError, ValueError):
            number = low
        return max(low, min(high, number))

    # —— 上传区（参考软件同款：产品图 6 格 + 风格图 1 格 + 两个选择器） ——
    def _upload_card(self, root):
        self.product_upload_card = self._single_card('ecommerceProductUploadCard')
        product = QVBoxLayout(self.product_upload_card)
        product.setContentsMargins(px(20), px(18), px(20), px(18))
        product.setSpacing(px(16))
        product.addLayout(self._upload_header(
            tr('产品图'), target='product', required=True,
            hint=tr('上传产品白底图，最多 6 张')))
        self.product_grid = ImageUploadGrid('product', 6, self, columns=4, uniform=True)
        self.product_grid.changed.connect(self._on_product_images_changed)
        self.product_grid.preview_requested.connect(self._preview_product_image)
        self.product_grid.add_requested.connect(self._choose_products)
        product.addWidget(self.product_grid)
        root.addWidget(self.product_upload_card)
        self.style_upload_card = self._single_card('ecommerceStyleUploadCard')
        style = QVBoxLayout(self.style_upload_card)
        style.setContentsMargins(px(20), px(18), px(20), px(18))
        style.setSpacing(px(16))
        style.addLayout(self._upload_header(
            tr('风格参考图（可选，最多3张）'), target='style',
            hint=tr('可选，上传参考图来指定风格')))
        self.style_grid = ImageUploadGrid('style', 3, self, columns=4, uniform=True,
                                          add_label_provider=lambda *_: tr('上传参考图'))
        self.style_grid.changed.connect(self._on_style_images_changed)
        self.style_grid.preview_requested.connect(self._preview_style_image)
        self.style_grid.add_requested.connect(self._choose_style)
        style.addWidget(self.style_grid)
        root.addWidget(self.style_upload_card)
        self._form_cards.extend((self.product_upload_card, self.style_upload_card))
        self._refresh_references()

    def _upload_header(self, title, *, target, required=False, hint=''):
        layout = QVBoxLayout()
        layout.setSpacing(px(4))
        header = WrapLayout()
        header.setSpacing(px(8))
        label = StrongBodyLabel(title)
        self._single_card_titles.append(label)
        header.addWidget(label)
        if required:
            star = QLabel('*')
            star.setStyleSheet('color: %s;' % materials.ERROR)
            header.addWidget(star)
        hint_label = CaptionLabel(hint)
        hint_label.setWordWrap(True)
        hint_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        header.addStretch(1)
        used = self._picker_button(tr('已用图片'), tr('从已完成任务选择图片'))
        gallery = self._picker_button(tr('画廊选图'), tr('从本地画廊目录选择图片'))
        used.clicked.connect(
            lambda _checked=False, target=target: self._pick_used_images(target))
        gallery.clicked.connect(
            lambda _checked=False, target=target: self._pick_gallery_images(target))
        used.setObjectName('usedImagesButton_' + target)
        gallery.setObjectName('galleryButton_' + target)
        header.addWidget(used)
        header.addWidget(gallery)
        layout.addLayout(header)
        layout.addWidget(hint_label)
        return layout

    def _picker_button(self, text, tooltip):
        button = PushButton(text)
        button.setFixedHeight(px(28))
        button.setToolTip(tooltip)
        button.setCursor(Qt.PointingHandCursor)
        self._picker_buttons.append(button)
        return button

    def _refresh_picker_button_styles(self):
        colors = materials.palette()
        for button in self._picker_buttons:
            try:
                button.setStyleSheet(
                    'QPushButton {background: transparent; color: %s; border: 1px solid %s;'
                    ' border-radius: 6px; padding: 2px 8px;'
                    ' font-size: 12px; font-weight: 500;}'
                    ' QPushButton:hover {background: %s;}'
                    ' QPushButton:disabled {color: %s; border-color: %s;}'
                    % (materials.ecommerce_color('single_button_text'), colors['accent'],
                       materials.ecommerce_color('single_button_hover'),
                       colors['text3'], materials.rgba(colors['border'])))
            except RuntimeError:
                continue

    def _on_product_images_changed(self, paths):
        self.product_image_paths = [str(path) for path in (paths or [])][:6]

    def _on_style_images_changed(self, paths):
        self.style_image_paths = [str(path) for path in (paths or [])][:3]

    def _pick_used_images(self, target):
        try:
            dialog = UsedImagePickerDialog(
                self, self.config_manager.ecommerce_store(),
                max_count=6 if target == 'product' else 3)
            if dialog.exec_() == dialog.Accepted:
                self._merge_images(target, dialog.result_paths)
        finally:
            safe_delete_dialog(dialog)

    def _pick_gallery_images(self, target):
        try:
            dialog = GalleryPickerDialog(
                self, self.config_manager, max_count=6 if target == 'product' else 3)
            if dialog.exec_() == dialog.Accepted:
                self._merge_images(target, dialog.result_paths)
        finally:
            safe_delete_dialog(dialog)

    def _merge_images(self, target, paths):
        paths = [str(path) for path in (paths or []) if str(path or '').strip()]
        if not paths:
            return
        if target == 'product':
            merged = list(dict.fromkeys(self.product_image_paths + paths))
            if len(merged) > 6:
                self._notice(tr('产品图最多 6 张，请移除后再添加'))
                merged = merged[:6]
            self.product_image_paths = merged
        else:
            merged = list(dict.fromkeys(self.style_image_paths + paths))
            if len(merged) > 3:
                self._notice(tr('风格图最多3张，请移除后再添加'))
            self.style_image_paths = merged[:3]
        self._refresh_references()

    def _preview_product_image(self, index):
        self._open_image_lightbox(self.product_image_paths, index)

    def _preview_style_image(self, index):
        self._open_image_lightbox(self.style_image_paths, index)

    def _open_image_lightbox(self, paths, index=0):
        paths = [str(path) for path in (paths or []) if str(path or '').strip()]
        if not paths:
            return None
        if self._lightbox is not None:
            try:
                self._lightbox.close()
            except RuntimeError:
                pass
            self._lightbox = None
        try:
            dialog = ImageLightbox.show_images(self, paths, index)
        except Exception:
            self._notice(tr('图片预览打开失败'))
            return None
        if dialog is not None:
            self._lightbox = dialog
            dialog.closed.connect(self._on_lightbox_closed)
        return dialog

    def _on_lightbox_closed(self):
        self._lightbox = None

    def _persist_model(self, key, value):
        kind = 'chat' if key == 'analysis_model' else 'image' if key == 'image_model' else None
        if kind:
            value = normalize_model_id(value, catalog_snapshot(self.config_manager, kind).keys())
        self.config_manager.update(('ecommerce', key), value)
        if kind:
            self._refresh_model_probe_identity(kind)

    def model_overrides(self):
        values = {
            'analysis_model': normalize_model_id(
                self.analysis_model_picker.value(),
                catalog_snapshot(self.config_manager, 'chat').keys()),
            'image_model': normalize_model_id(
                self.image_model_picker.value(),
                catalog_snapshot(self.config_manager, 'image').keys()),
        }
        return {key: value for key, value in values.items() if value}

    def refresh_model_pickers(self, *_args):
        analysis = self.analysis_model_picker.value()
        image = self.image_model_picker.value()
        self.analysis_model_picker.set_models(
            catalog_snapshot(self.config_manager, 'chat'), analysis, kind='chat')
        self.image_model_picker.set_models(
            catalog_snapshot(self.config_manager, 'image'), image, kind='image')

    @staticmethod
    def _line_host(line):
        return tr('已内置')

    def refresh_effective_lines(self, *_args):
        config = self.config_manager.config
        colors = materials.palette()
        for capability, label in (('chat', self.analysis_line_label), ('image', self.image_line_label)):
            host = self._line_host(resolve_line(config, capability))
            configured = host != tr('未配置')
            label.setText(tr('已生效') if configured else tr('未配置'))
            label.setToolTip(tr('地址已内置，无需填写'))
            label.setStyleSheet('color: %s;' % (colors['text1'] if configured else colors['warning']))
            self._refresh_model_probe_identity(capability)
        self._fit_model_columns()

    def _fit_model_columns(self):
        """模型与线路按卡片实际宽度重排，两组控件保持相同列预算。"""
        if not self.isVisible():
            return
        if QApplication.instance().property('interactiveWindowResize'):
            return
        width = self.model_card_container.width()
        layout_width = logical_width(width)
        mode = 'wide' if layout_width >= 650 else 'stacked' if layout_width >= 330 else 'compact'
        for picker in (self.analysis_model_picker, self.image_model_picker):
            picker.setToolTip(picker.currentText())
        if mode == self._model_layout_mode:
            return
        self._model_layout_mode = mode
        while self.model_grid.count():
            self.model_grid.takeAt(0)
        for column in range(5):
            self.model_grid.setColumnStretch(column, 0)
        self.model_grid.setColumnStretch(0, 1)
        rows = ((self.analysis_model_picker, self.analysis_line_combo,
                 self.analysis_line_label, self.analysis_status_dot, self.sync_analysis_models_button),
                (self.image_model_picker, self.image_line_combo,
                 self.image_line_label, self.image_status_dot, self.sync_image_models_button))
        row = 0
        for title, controls in zip(self._model_row_titles, rows):
            picker, combo, label, dot, button = controls
            picker.setMinimumWidth(px(260) if mode == 'wide' else 0)
            picker.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            combo.setMinimumWidth(0)
            combo.setMaximumWidth(px(200))
            combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.model_grid.addWidget(title, row, 0, 1, 5)
            if mode == 'wide':
                for column, control in enumerate(controls):
                    self.model_grid.addWidget(control, row + 1, column)
                row += 2
            else:
                self.model_grid.addWidget(picker, row + 1, 0, 1, 5)
                if mode == 'stacked':
                    for column, control in enumerate(controls[1:]):
                        self.model_grid.addWidget(control, row + 2, column)
                    row += 3
                else:
                    self.model_grid.addWidget(combo, row + 2, 0, 1, 5)
                    self.model_grid.addWidget(label, row + 3, 0, 1, 3)
                    self.model_grid.addWidget(dot, row + 3, 3)
                    self.model_grid.addWidget(button, row + 3, 4)
                    row += 4
        self.model_grid.addWidget(self.thinking_label, row, 0)
        self.model_grid.addWidget(self.thinking_switch, row, 1, Qt.AlignLeft | Qt.AlignVCenter)
        self._single_layout_update.schedule()

    def refresh_interface_scale(self):
        self.language.setMinimumWidth(px(220))
        self.language.setFixedHeight(px(40))
        self._fit_completion_buttons()
        self._fit_single_columns()
        self._fit_model_columns()
        self._refresh_empty_icon()
        for attribute in ('platform_selector', 'product_grid', 'style_grid', 'step_bar', 'analysis_view',
                          'submission_view'):
            grid = getattr(self, attribute, None)
            if grid is not None:
                grid.refresh_interface_scale()
        try:
            self.task_list.refresh_interface_scale()
        except RuntimeError:
            pass
        try:
            self.batch_page.refresh_interface_scale()
        except RuntimeError:
            pass

    def eventFilter(self, watched, event):
        if watched in (self.single_view, self.task_view, self.task_scroll.viewport(),
                       self.body_scroll.viewport(), self.body_content, self.result_content) and event.type() in (
                           QEvent.Resize, QEvent.LayoutRequest, QEvent.Show):
            self._single_layout_update.schedule()
        return super().eventFilter(watched, event)

    def _refresh_line_routes(self, *_args):
        for capability, combo in (('chat', self.analysis_line_combo), ('image', self.image_line_combo)):
            blocker = QSignalBlocker(combo)
            combo.clear()
            combo.addItem(tr('内置线路'), userData='active')
            combo.setCurrentIndex(0)
            combo.setEnabled(False)
            del blocker

    refresh_line_routes = _refresh_line_routes

    def _route_changed(self, capability, combo, index):
        if index < 0:
            return
        station_id = combo.itemData(index) or 'active'
        self.config_manager.update(('line_routing', capability), station_id)
        controller = getattr(self.config_manager, 'model_catalog_controller', None)
        if controller is not None:
            controller.reload_lines()
        self.refresh_model_pickers()
        self.refresh_effective_lines()
        self.line_changed.emit()

    def _sync_catalog(self, _capability):
        controller = getattr(self.config_manager, 'model_catalog_controller', None)
        if controller is not None:
            controller.refresh()

    def _model_probe_controls(self, capability):
        if capability == 'chat':
            return (self.analysis_model_picker, self.analysis_status_dot,
                    self.sync_analysis_models_button)
        return self.image_model_picker, self.image_status_dot, self.sync_image_models_button

    def _model_probe_fingerprint(self, capability):
        picker, _dot, _button = self._model_probe_controls(capability)
        line = resolve_line(self.config_manager.config, capability)
        return (picker.value(), line.get('source'), line.get('base_url'), line.get('api_key'))

    def _refresh_model_probe_identity(self, capability):
        identity = self._model_probe_fingerprint(capability)
        if self._model_probe_fingerprints.get(capability) == identity:
            return
        self._model_probe_fingerprints[capability] = identity
        self._model_probe_revisions[capability] += 1
        cached = self._model_probe_cache.get(identity)
        if cached is not None:
            self._apply_probe_result(capability, cached, cached_mode=True)
        else:
            _picker, dot, _button = self._model_probe_controls(capability)
            dot.set_color('#92929b')
            dot.setToolTip(tr('未测试'))
        self._schedule_auto_probe(capability)

    def _schedule_auto_probe(self, capability):
        if not self._probe_autostart or self._probe_closing or self.busy:
            return
        picker, _dot, _button = self._model_probe_controls(capability)
        if not str(picker.value() or '').strip():
            return
        timer = self._model_probe_timers.get(capability)
        if timer is not None:
            timer.start()

    def _auto_probe_model(self, capability):
        if self.busy or self._probe_closing or capability in self._model_probe_workers:
            return
        if not self._probe_autostart:
            return
        self._test_selected_model(capability, automatic=True)

    def _apply_probe_result(self, capability, result, *, cached_mode=False, automatic=False):
        _picker, dot, _button = self._model_probe_controls(capability)
        ok = bool(result.get('ok'))
        message = self._clean(result.get('message') or tr('模型测试失败，请检查线路与模型'))
        dot.set_color('#67c23a' if ok else '#f56c6c')
        dot.setToolTip(tr('模型测试通过：{message}').format(message=message) if ok else message)
        if not ok and not cached_mode and not automatic:
            title = tr('文本模型测试失败') if capability == 'chat' else tr('图片模型测试失败')
            InfoBar.error(tr('电商图'), title + ' · ' + message, parent=self, duration=5000)

    def _remember_probe_result(self, capability, result):
        identity = self._model_probe_fingerprints.get(capability)
        if identity is None:
            return
        self._model_probe_cache[identity] = dict(result)
        while len(self._model_probe_cache) > self._model_probe_cache_limit:
            self._model_probe_cache.pop(next(iter(self._model_probe_cache)))

    def _test_selected_model(self, capability, automatic=False):
        if self.busy or self._probe_closing or capability in self._model_probe_workers:
            return
        picker, dot, button = self._model_probe_controls(capability)
        self._refresh_model_probe_identity(capability)
        if not automatic:
            dot.set_color('#92929b')
            dot.setToolTip(tr('未测试'))
        button.setEnabled(False)
        revision = self._model_probe_revisions[capability]
        snapshot = catalog_snapshot(self.config_manager, capability)
        # All mutable UI/configuration state is snapshotted before entering QThread.
        model_rows = [dict(record, id=model_id) if isinstance(record, dict)
                      else {'id': model_id} for model_id, record in snapshot.items()]
        worker = EcommerceModelProbeWorker(
            deepcopy(self.config_manager.config), capability, model_rows, picker.value(), revision)
        worker.automatic = bool(automatic)
        self._model_probe_workers[capability] = worker
        _LIVE_WORKERS.add(worker)
        worker.result.connect(self._on_model_probe_result, Qt.QueuedConnection)
        worker.finished.connect(self._model_probe_thread_stopped, Qt.QueuedConnection)
        worker.finished.connect(lambda: _LIVE_WORKERS.discard(worker))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    @pyqtSlot(str, int, object)
    def _on_model_probe_result(self, capability, revision, result):
        self._refresh_model_probe_identity(capability)
        if self._probe_closing or revision != self._model_probe_revisions[capability]:
            return
        worker = self.sender()
        automatic = bool(getattr(worker, 'automatic', False))
        self._remember_probe_result(capability, result)
        self._apply_probe_result(capability, result, automatic=automatic)
        self._sync_catalog(capability)

    @pyqtSlot()
    def _model_probe_thread_stopped(self):
        worker = self.sender()
        capability = worker.capability
        if self._model_probe_workers.get(capability) is worker:
            self._model_probe_workers.pop(capability, None)
            _picker, _dot, button = self._model_probe_controls(capability)
            button.setEnabled(not self.busy and not self._probe_closing)

    def selected_platforms(self):
        return self.platform_selector.selected_platforms()

    def _notice(self, message, warning=False):
        method = InfoBar.warning if warning else InfoBar.error
        method(tr('电商图'), self._clean(message), parent=self, duration=5000)

    def _platform_changed(self, selected):
        self._platform_selection_order = list(selected)
        self._refresh_conflicts()
        self._apply_first_platform_defaults()

    def _apply_first_platform_defaults(self):
        """勾选平台后自动套用第一个选中平台的轮播图 / 详情图比例与张数。

        与参考软件一致：仅在表单空闲（未生成中）且已选平台非空时套用；
        取用户选中顺序中的第一个平台，而不是目录顺序。
        """
        if self.busy:
            return
        selected = self.selected_platforms()
        if not selected:
            return
        first = next((key for key in self._platform_selection_order if key in selected),
                     selected[0])
        try:
            record = get_platform(first)
        except (KeyError, TypeError):
            return
        try:
            if record.get('defaultCarouselRatio') in RATIOS:
                self.carousel_ratio.setCurrentText(record['defaultCarouselRatio'])
            if record.get('defaultDetailRatio') in RATIOS:
                self.detail_ratio.setCurrentText(record['defaultDetailRatio'])
            self.carousel_count.setValue(
                self._clamp_count(record.get('defaultCarouselCount'), 1, 6))
            self.detail_count.setValue(
                self._clamp_count(record.get('defaultDetailCount'), 1, 15))
        except (RuntimeError, TypeError, ValueError):
            pass

    def _refresh_conflicts(self):
        conflicts = detect_conflicts(self.selected_platforms())
        self.background_conflict.setText('\n'.join(c['tip'] for c in conflicts if c['type'] == 'background'))
        self.ratio_conflict.setText('\n'.join(c['tip'] for c in conflicts if c['type'].startswith('ratio_')))
        self.background_conflict.setVisible(bool(self.background_conflict.text()))
        self.ratio_conflict.setVisible(bool(self.ratio_conflict.text()))
        self.start_button.setEnabled(not self.busy and not self.background_conflict.text())

    def _refresh_colors(self):
        colors = materials.palette()
        self._refresh_single_styles()
        self.background_conflict.setStyleSheet('color: %s;' % colors['error'])
        self.ratio_conflict.setStyleSheet('color: %s;' % colors['warning'])
        for label in (self.stage_label, self.summary_label, *self.item_labels.values()):
            label.setStyleSheet('color: %s;' % colors['text1'])
        self.product_grid.refresh_colors()
        self.style_grid.refresh_colors()
        self.platform_selector.refresh_colors()
        self._refresh_picker_button_styles()
        self.result_panel.refresh_colors()
        self.task_list.refresh_colors()
        self._refresh_right_styles()
        if self._lightbox is not None:
            try:
                self._lightbox._apply_theme()
            except RuntimeError:
                self._lightbox = None
        self.log_box.clear()
        for message, level in self._logs:
            self._insert_log(message, level)

    def _refresh_empty_icon(self):
        # 安装版 QFluentWidgets 未必带灯泡枚举，使用 Qt 自绘保持跨版本一致。
        size = px(40)
        dpr = self.empty_icon.devicePixelRatioF()
        pixmap = QPixmap(round(size * dpr), round(size * dpr))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.scale(size / 40, size / 40)
        painter.setPen(QPen(QColor(materials.ecommerce_color('single_empty_icon')),
                            2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        bulb = QPainterPath()
        bulb.moveTo(15, 28)
        bulb.cubicTo(15, 24, 9, 22, 9, 15)
        bulb.cubicTo(9, 1, 31, 1, 31, 15)
        bulb.cubicTo(31, 22, 25, 24, 25, 28)
        bulb.closeSubpath()
        painter.drawPath(bulb)
        painter.drawLine(16, 32, 24, 32)
        painter.drawLine(18, 36, 22, 36)
        painter.end()
        self.empty_icon.setPixmap(pixmap)

    def _refresh_single_styles(self):
        # 样式保留 100% 基线，由 InterfaceScaler 统一缩放，避免叠乘。
        for card in self._single_cards:
            card.setStyleSheet(
                'QFrame#%s {background: %s; border: 1px solid %s; border-radius: %dpx;}'
                % (card.objectName(), materials.ecommerce_color('single_card'),
                   materials.ecommerce_color('single_card_border'), px(12)))
        # 页头字号由 PageHeader 统一（title 18 / caption 12），此处不再覆盖。
        for label in self._single_card_titles:
            label.setStyleSheet('font-size: 13px; font-weight: 600; color: %s;'
                               % materials.palette()['text1'])
        for button in (self.history_tasks_button, self.batch_creation_button):
            button.setStyleSheet(
                'QPushButton#%s {background: transparent; color: %s; border: 1px solid %s;'
                ' border-radius: 8px; padding: 0 16px; font-size: 13px;}'
                ' QPushButton#%s:hover {background: %s;}'
                % (button.objectName(), materials.ecommerce_color('single_button_text'),
                   materials.ecommerce_color('single_button_border'), button.objectName(),
                   materials.ecommerce_color('single_button_hover')))
        self.start_button.setStyleSheet('border-radius: %dpx;' % px(8))
        self.cancel_button.setStyleSheet('border-radius: %dpx;' % px(8))
        self.empty_title_label.setStyleSheet('font-size: 14px; color: %s;'
                                            % materials.ecommerce_color('single_empty_text'))
        self.empty_subtitle_label.setStyleSheet('font-size: 12px; color: %s;'
                                               % materials.ecommerce_color('single_empty_secondary'))
        self._refresh_empty_icon()

    def _clean(self, value):
        current_key = self.config_manager.config.get('api', {}).get('api_key', '')
        return redact_text(value, self._secrets + (current_key,))

    def _choose_products(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr('选择产品图'), '', _image_filter())
        paths = [str(Path(path).resolve()) for path in paths]
        if not paths:
            return
        merged = list(dict.fromkeys(self.product_image_paths + paths))
        if len(merged) > 6:
            self._notice(tr('产品图最多 6 张，请移除后再添加'))
            merged = merged[:6]
        self.product_image_paths = merged
        self._refresh_references()

    def _clear_products(self):
        self.product_image_paths = []
        self._refresh_references()

    def _choose_style(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr('选择风格图'), '', _image_filter())
        if paths:
            self._merge_images('style', [str(Path(path).resolve()) for path in paths])

    def _clear_style(self):
        self.style_image_paths = []
        self._refresh_references()

    def _refresh_references(self):
        self.product_image_paths = [str(path) for path in self.product_image_paths
                                    if str(path or '').strip()][:6]
        self.style_image_paths = [str(path) for path in self.style_image_paths
                                  if str(path or '').strip()][:3]
        self.product_grid.set_paths(self.product_image_paths, emit=False)
        self.style_grid.set_paths(self.style_image_paths, emit=False)

    def _remove_product_path(self, path):
        try:
            self.product_image_paths.remove(path)
        except ValueError:
            return
        self._refresh_references()

    def _arguments(self):
        selected = self.selected_platforms()
        if not 1 <= len(selected) <= MAX_PLATFORMS:
            raise ValueError(tr('请选择 1 至 {count} 个平台').format(count=MAX_PLATFORMS))
        for conflict in detect_conflicts(selected):
            if conflict['type'] == 'background':
                raise ValueError(conflict['tip'])
        name, info = self.product_name.text().strip(), self.product_info.toPlainText().strip()
        if not name or not info:
            raise ValueError(tr('产品名称与产品信息均为必填'))
        d, g = self.carousel_count.value(), self.detail_count.value()
        if d + g < 1:
            raise ValueError(tr('至少生成 1 张图'))
        if len(self.product_image_paths) > 6 or len(self.style_image_paths) > 3:
            raise ValueError(tr('产品图最多6张，风格图最多3张'))
        config = self.config_manager.config
        lines = (resolve_line(config, 'chat'), resolve_line(config, 'image'))
        if any(not str(line.get('base_url') or '').strip()
               or not str(line.get('api_key') or '').strip() for line in lines):
            raise ValueError(tr('请先到“设置”页填写 API 地址与密钥；AI 分析需要含文本模型权限的密钥'))
        return dict(platforms=selected, product_name=name, product_info=info,
                    language=self.language.currentData(), carousel_count=d, detail_count=g,
                    carousel_ratio=self.carousel_ratio.currentText(), detail_ratio=self.detail_ratio.currentText(),
                    tier=self.tier.currentText(),
                    product_image_paths=[str(Path(p).resolve()) for p in self.product_image_paths],
                    style_image_paths=[str(Path(p).resolve()) for p in self.style_image_paths])

    def _make_manager(self):
        # Model values are snapshotted on the UI thread before the worker starts.
        controller = getattr(self.config_manager, 'model_catalog_controller', None)
        live_catalog = {}
        if controller is not None:
            for capability in ('chat', 'image'):
                try:
                    snapshot = controller.snapshot_for(capability)
                except Exception:
                    snapshot = {}
                live_catalog[capability] = snapshot if isinstance(snapshot, dict) else {}
        return EcommerceImageManager.build_from_config(
            self.config_manager, overrides=dict(self._manager_overrides),
            # Keep the same live /v1/models snapshot used by the selectors so
            # failover never invents provider IDs or falls back to stale names.
            model_catalog=live_catalog)

    def start_generation(self):
        if self.busy:
            return
        try:
            arguments = self._arguments()
        except ValueError as error:
            self._notice(str(error))
            return
        config = self.config_manager.config
        self._manager_overrides = self.model_overrides()
        arguments['thinking'] = bool(self.thinking_switch.isChecked())
        self._secrets = tuple(resolve_line(config, capability).get('api_key', '')
                               for capability in ('chat', 'image'))
        self._clear_results()
        self._analysis_failed = False
        self._analysis_group_id = None
        self._analysis_model_name = str(self.analysis_model_picker.value() or '')
        self._analysis_started_at = time.monotonic()
        self._analysis_last_reasoning_at = self._analysis_started_at
        self.analysis_view.set_analysis_state('analyzing', 0, self._analysis_model_name)
        self.analysis_view.set_analysis_warnings()
        self._analysis_timer.start()
        self._logs.clear()
        self.log_box.clear()
        self.stage_label.setText(tr('等待开始'))
        self._append_log(tr('AI 分析需要含文本模型权限的密钥；图片按所选配置生成。'), 'info')
        self._launch_worker(arguments)

    def _retry_analysis(self):
        if self.busy:
            return
        self.start_generation()

    @pyqtSlot(str)
    def _on_analysis_content(self, chunk):
        if chunk:
            self._analysis_last_reasoning_at = time.monotonic()
            self.analysis_view.append_raw_output(chunk)

    def _stop_analysis_watchdog(self):
        self._analysis_timer.stop()

    def _tick_analysis(self):
        if not self.busy or self._analysis_started_at is None:
            self._stop_analysis_watchdog()
            return
        now = time.monotonic()
        elapsed = max(0, int(now - self._analysis_started_at))
        self.analysis_view.set_analysis_elapsed(elapsed)
        self.stage_label.setText(tr('AI分析中… 已用时 {seconds} 秒').format(seconds=elapsed))
        # The stage label owns the live analysis sentence.  Keep the adjacent
        # summary slot available for model/count information without repeating
        # the same status in the header.
        self.summary_label.clear()
        last_chunk = self._analysis_last_reasoning_at or self._analysis_started_at
        self.analysis_view.set_analysis_warnings(
            inactive=(now - last_chunk >= 30), slow=(elapsed >= 90))
        self.step_bar.set_progress(tr('分析中… 已用时 {seconds} 秒').format(seconds=elapsed))

    def _clear_results(self):
        self._stop_analysis_watchdog()
        self._analysis_started_at = None
        self._analysis_last_reasoning_at = None
        self._group, self._items = None, {}
        self._right_launch_stage = None
        self._reasoning_chunks.clear()
        self._prompt_items.clear()
        self._submission_round_no = 0
        self._submission_round_keys.clear()
        self._submission_phase_active = False
        self._submission_submitted = 0
        self._submission_submitted_keys.clear()
        self.analysis_view.clear()
        self.submission_view.clear()
        self._logged_group_errors.clear()
        for label in self.item_labels.values():
            self.items_layout.removeWidget(label)
            label.deleteLater()
        self.item_labels.clear()
        self.result_panel.clear()
        self.summary_label.clear()
        self.open_output_button.setEnabled(False)
        self.stage_label.setText(tr('等待开始'))
        self._sync_right_states()

    def _schedule_history_refresh(self):
        """合并逐图进度；隐藏页只记脏状态，进入页面后再读取历史。"""
        self._history_dirty = True
        # 持续到达的逐图事件不能重置等待窗口，否则列表会一直等到整组结束。
        if self.isVisible() and not self._history_timer.isActive():
            self._history_timer.start()

    def _queue_history_refresh(self):
        """按钮回调先返回事件循环，再提交一次最终历史快照。"""
        self._schedule_history_refresh()
        QTimer.singleShot(0, self._flush_history_refresh)

    def _flush_history_refresh(self):
        self._history_timer.stop()
        try:
            if not self._history_dirty:
                return
            self._history_dirty = False
            self._refresh_history()
        except Exception:
            # 失败的快照没有真正提交，保留脏状态让下一次入口可重试。
            self._history_dirty = True
            self._history_signature = None
            self._history_persistence_available = None
            raise
        finally:
            # 首帧隐藏中间态，即使数据库读取失败也不能冻结列表。
            if not self.task_list.updatesEnabled():
                self.task_list.setUpdatesEnabled(True)
                self.task_list.update()

    def _refresh_history(self):
        """只 enrich/绘制发生变化的历史快照，保留列表筛选和选中状态。"""
        store = self.config_manager.ecommerce_store()
        groups = store.list_groups(limit=50)
        signature = tuple((group.get('group_id'), group.get('updated_at'),
                           group.get('status')) for group in groups)
        available = bool(store.persistence_available)
        if (signature == self._history_signature
                and available == self._history_persistence_available):
            return
        self._history_signature = signature
        self._history_persistence_available = available
        group_ids = {group.get('group_id', '') for group in groups}
        for group_id in set(self._enrich_cache) - group_ids:
            self._enrich_cache.pop(group_id, None)
        for group in groups:
            self._enrich_history_group(store, group)
        self.task_list.update_groups(redact_structure(groups, self._clean),
                                     available)
        self.history_records_changed.emit()

    def _enrich_history_group(self, store, group):
        group_id = group.get('group_id', '')
        cached = self._enrich_cache.get(group_id)
        if cached is not None and cached['updated_at'] == group.get('updated_at'):
            group['thumbs'] = list(cached['thumbs'])
            group['image_model'] = cached['image_model']
            return
        manifest = group.get('manifest')
        items = []
        # 重生成时 manifest 仍是上次完成的快照；进行中的图片以实时 item 行为准。
        if (group.get('status') not in ('analyzing', 'generating')
                and isinstance(manifest, dict) and isinstance(manifest.get('items'), list)):
            items = [item for item in manifest['items'] if isinstance(item, dict)]
        else:
            try:
                items = store.list_items(group_id)
            except Exception:  # noqa: BLE001 - 历史列表不应因数据库异常崩溃
                items = []
        if group.get('status') in ('analyzing', 'generating'):
            try:
                counts = store.item_counts(group_id)
                group['totals'] = dict(counts, total=sum(counts.values()))
            except Exception:  # noqa: BLE001
                pass
        thumbs = []
        ordered = sorted(
            items, key=lambda item: (0 if item.get('kind') == 'carousel' else 1,
                                    item.get('seq') if isinstance(item.get('seq'), int) else 0))
        checked = 0
        for item in ordered:
            if item.get('status') != 'succeeded':
                continue
            path = item.get('file') or item.get('file_path') or ''
            if not path:
                continue
            checked += 1
            try:
                if os.path.isfile(path):
                    thumbs.append(str(path))
            except (OSError, ValueError):
                pass
            if checked >= 3:
                break
        group['thumbs'] = thumbs
        config = group.get('config') if isinstance(group.get('config'), dict) else {}
        manifest = manifest if isinstance(manifest, dict) else {}
        group['image_model'] = (config.get('image_model')
                                or manifest.get('image_model') or '')
        self._enrich_cache[group_id] = dict(
            updated_at=group.get('updated_at'), thumbs=list(thumbs),
            image_model=group['image_model'])

    def _view_history_group(self, group_id):
        if self.busy:
            return
        group = self.config_manager.ecommerce_store().get_group(group_id)
        if not group:
            self._notice(tr('当前生成组不存在'))
            self._queue_history_refresh()
            return
        self.show_single_creation()
        config = group.get('config') or {}
        self.product_name.setText(group.get('product_name') or '')
        self.product_info.setPlainText(config.get('product_info') or '')
        references = config.get('reference_paths') or []
        styles = config.get('style_image_paths')
        if styles is None:
            legacy = config.get('style_image_path')
            styles = [legacy] if legacy else []
            if not styles and references:
                # Pre-plural records kept the ordered references and prompt suffix only.
                prompts = [item.get('prompt', '') for item in
                           (group.get('manifest') or {}).get('items', [])]
                if any('is style reference only' in prompt for prompt in prompts):
                    styles = [references[-1]]
        self.style_image_paths = list(styles)[:3]
        self.product_image_paths = list(config.get('product_image_paths') or
                                       [p for p in references if p not in styles])[:6]
        self._refresh_references()
        self._clear_results()
        self._refresh_results(group_id, refresh_history=False)
        self._queue_history_refresh()
        self._sync_right_states()

    def _run_resume(self, group_id):
        if self.busy:
            return
        group = self.config_manager.ecommerce_store().get_group(group_id)
        if not group:
            self._notice(tr('当前生成组不存在'))
            return
        if group['status'] not in RESUMABLE_STATUSES:
            self._notice(tr('当前组无需断点恢复'))
            return
        self._view_history_group(group_id)
        items = self.config_manager.ecommerce_store().list_items(group_id)
        retry_keys = [(item['kind'], item['seq']) for item in items
                      if item.get('status') in ('pending', 'running', 'failed')
                      or (item.get('status') == 'succeeded'
                          and not os.path.isfile(item.get('file_path') or ''))]
        self._begin_submission_retry_round(retry_keys)
        self._secrets = (self.config_manager.config.get('api', {}).get('api_key', ''),)
        self.summary_label.clear()
        self.stage_label.setText(tr('图片生成中'))
        self._append_log(tr('断点恢复'), 'info')
        self._launch_worker(dict(group_id=group_id), operation='resume')

    def _open_folder(self, output_dir):
        try:
            exists = bool(output_dir) and Path(output_dir).is_dir()
        except (OSError, ValueError):
            exists = False
        if not exists:
            self._notice(tr('输出文件夹不存在'))
            return
        open_local(output_dir, self._append_log, folder=True)

    def _open_history_folder(self, group_id):
        group = self.config_manager.ecommerce_store().get_group(group_id)
        if group:
            self._open_folder(group.get('output_dir'))
        else:
            self._notice(tr('当前生成组不存在'))

    def _delete_history_groups(self, group_ids):
        """任务列表确认后批量删除记录（只删记录，不删已生成文件）。"""
        if self.busy:
            return
        store = self.config_manager.ecommerce_store()
        removed_current = False
        for group_id in list(group_ids or ()):
            group_id = str(group_id)
            if store.get_group(group_id) and store.delete_group(group_id):
                self._enrich_cache.pop(group_id, None)
                if self._group and self._group['group_id'] == group_id:
                    removed_current = True
        if removed_current:
            self._clear_results()
        self._queue_history_refresh()

    def _run_regenerate(self, item_keys=None):
        if self.busy:
            return
        try:
            store = self.config_manager.ecommerce_store()
            group = store.get_group(self._group['group_id']) if self._group else None
            if not group:
                raise ValueError(tr('当前生成组不存在'))
            items = store.list_items(group['group_id'])
            by_id = {item['item_id']: item for item in items}
            if item_keys is None:
                keys = [item['item_id'] for item in items if item['status'] == 'failed']
                if not keys:
                    raise ValueError(tr('没有需要重生成的失败项'))
            else:
                keys = []
                for key in item_keys:
                    if isinstance(key, tuple) and len(key) == 2:
                        kind, seq = key
                        if kind not in ('carousel', 'detail') or type(seq) is not int:
                            raise ValueError(tr('请选择当前组中的图片'))
                        key = f'{group["group_id"]}:{kind}:{seq}'
                    if not isinstance(key, str) or key not in by_id:
                        raise ValueError(tr('请选择当前组中的图片'))
                    if key not in keys:
                        keys.append(key)
                if not keys:
                    raise ValueError(tr('请选择当前组中的图片'))
        except (ValueError, TypeError) as error:
            self._notice(str(error))
            return
        retry_keys = [(by_id[item_id]['kind'], by_id[item_id]['seq']) for item_id in keys]
        self._begin_submission_retry_round(retry_keys)
        self._secrets = (self.config_manager.config.get('api', {}).get('api_key', ''),)
        self.summary_label.clear()
        self.stage_label.setText(tr('图片生成中'))
        self._launch_worker(dict(group_id=group['group_id'], item_keys=keys), operation='regenerate')

    def _begin_submission_retry_round(self, keys):
        self._submission_round_no = self.submission_view.begin_retry_round(
            keys, total=len(keys))
        self._submission_round_keys = set(
            (str(kind), int(seq)) for kind, seq in keys) if self._submission_round_no else set()

    def _launch_worker(self, arguments, *, operation='start'):
        # Each worker run is a new reporting window, including regeneration of
        # an existing group.  Do not suppress an identical error from the new run.
        self._logged_group_errors.clear()
        worker = EcommerceWorker(self._make_manager, arguments, self.cancel_event, self._secrets,
                                 operation=operation)
        self._worker = worker
        # 恢复/重生成复用旧组；在首个组回调前先呈现本次生成阶段。
        self._right_launch_stage = 'generating' if operation in ('resume', 'regenerate') else None
        if operation == 'start':
            self._submission_phase_active = True
            self._submission_submitted = 0
            self._submission_submitted_keys.clear()
        _LIVE_WORKERS.add(worker)
        worker.group_changed.connect(self._on_group, Qt.QueuedConnection)
        worker.item_changed.connect(self._on_item, Qt.QueuedConnection)
        worker.log_message.connect(self._append_log, Qt.QueuedConnection)
        worker.analysis_content.connect(self._on_analysis_content, Qt.QueuedConnection)
        worker.finished.connect(self._on_result, Qt.QueuedConnection)
        if operation == 'batch':
            worker.batch_row_changed.connect(self._on_batch_row_changed, Qt.QueuedConnection)
            worker.batch_row_failed.connect(self._on_batch_row_failed, Qt.QueuedConnection)
        native_finished = QThread.finished.__get__(worker, QThread)
        native_finished.connect(self._thread_stopped, Qt.QueuedConnection)
        native_finished.connect(lambda: _LIVE_WORKERS.discard(worker))
        native_finished.connect(worker.deleteLater)
        for card in self._form_cards:
            card.setEnabled(False)
        self.start_button.setEnabled(False)
        self.result_panel.set_busy(True)
        self.task_list.set_busy(True)
        if operation == 'batch':
            self.batch_page.set_running(True, total=len(self._batch_row_snapshot))
        else:
            self.batch_page.set_busy(True)
        self.cancel_button.setEnabled(True)
        self._sync_right_states()
        worker.start()

    def cancel_generation(self):
        if self.busy:
            self.cancel_event.set()
            self.cancel_button.setEnabled(False)
            self.stage_label.setText(tr('取消中…'))
            self.submission_view.cancel_button.setEnabled(False)
            self.submission_view.cancel_button.setText(tr('取消中…'))
            self._append_log(tr('已请求取消；未开始的图片将跳过，等待已发出的请求结束。'), 'warning')
            self._sync_right_states()

    def shutdown_workers(self, wait_ms=3000):
        """T4：退出前收尾。停探针定时器、取消在途任务、等待无父线程退出。

        电商页的 ``EcommerceWorker`` / ``EcommerceModelProbeWorker`` 都是
        无父 QThread（见模块顶部 ``_LIVE_WORKERS`` 注释），主窗口的
        ``findChildren(QThread)`` 抓不到，必须在页面层显式等待。
        """
        self._probe_autostart = False
        self._probe_closing = True
        for timer in getattr(self, '_model_probe_timers', {}).values():
            try:
                timer.stop()
            except RuntimeError:
                pass
        try:
            self._history_timer.stop()
        except RuntimeError:
            pass
        try:
            self.cancel_event.set()
        except RuntimeError:
            pass
        workers = []
        if self._worker is not None:
            workers.append(self._worker)
        workers.extend(list(getattr(self, '_model_probe_workers', {}).values()))
        for worker in workers:
            try:
                if worker.isRunning() and not worker.wait(wait_ms):
                    logging.getLogger(__name__).warning(
                        '电商页线程 %s 在 %dms 内未退出', worker.__class__.__name__, wait_ms)
            except RuntimeError:
                continue

    @pyqtSlot(object)
    def _on_group(self, record, *, refresh_history=True):
        if (self._group and self._group['group_id'] == record['group_id']
                and self._group.get('updated_at', 0) > record.get('updated_at', 0)):
            return
        if self._group and self._group['group_id'] != record['group_id']:
            # 顺序批量任务进入下一组时，不能沿用上一组的格子、提示词或结果。
            self._clear_results()
        self._right_launch_stage = None
        self._group = redact_structure(record, self._clean)
        if not self._batch_row_snapshot:
            for row in self.batch_page.rows:
                if row.group_id == record['group_id']:
                    row.set_group_state(self._group)
        status = self._group['status']
        group_id = self._group.get('group_id')
        if status == 'analyzing':
            self._analysis_group_id = group_id
            self._analysis_failed = False
            if self._analysis_started_at is None:
                self._analysis_started_at = time.monotonic()
                self._analysis_last_reasoning_at = self._analysis_started_at
                self._analysis_timer.start()
            self.analysis_view.set_analysis_state('analyzing',
                                                  self.analysis_view._analysis_elapsed,
                                                  self._analysis_model_name)
        elif status == 'generating' and self._analysis_group_id == group_id:
            elapsed = self.analysis_view._analysis_elapsed
            self._stop_analysis_watchdog()
            self._analysis_started_at = None
            self.analysis_view.set_analysis_state('finished', elapsed, self._analysis_model_name)
            self.analysis_view.set_analysis_warnings()
        elif status == 'failed' and self._analysis_group_id == group_id and self._analysis_started_at is not None:
            self._analysis_failed = True
            self._stop_analysis_watchdog()
            self._analysis_started_at = None
            self.analysis_view.set_analysis_state('failed', self.analysis_view._analysis_elapsed,
                                                  self._analysis_model_name, self._group.get('error', ''))
        elif status == 'cancelled' and self._analysis_group_id == group_id:
            self._stop_analysis_watchdog()
            self._analysis_started_at = None
            self.analysis_view.set_analysis_state('cancelled', self.analysis_view._analysis_elapsed,
                                                  self._analysis_model_name)
            self.analysis_view.set_analysis_warnings()
        self.stage_label.setText(tr('取消中…') if self.busy and self.cancel_event.is_set()
                                 and status in ('analyzing', 'generating') else _stage_text(status))
        if status not in ('analyzing', 'generating'):
            totals = self._group.get('totals', {})
            self.summary_label.setText(tr('成功 {success} / 失败 {failed} / 取消 {skipped}').format(
                success=totals.get('succeeded', 0), failed=totals.get('failed', 0), skipped=totals.get('cancelled', 0) + totals.get('skipped', 0)))
            self.open_output_button.setEnabled(bool(self._group.get('output_dir')))
            for item in self.config_manager.ecommerce_store().list_items(self._group['group_id']):
                self._on_item(item)
        error = self._group.get('error')
        if error and self._logged_group_errors.get(group_id) != error:
            self._logged_group_errors[group_id] = error
            self._append_log(error, 'error')
        if refresh_history:
            self._schedule_history_refresh()
            if status in ('succeeded', 'partial', 'failed', 'cancelled'):
                self._flush_history_refresh()
        self._sync_right_states()

    @pyqtSlot(object)
    def _on_item(self, record):
        key = (record['kind'], record['seq'])
        previous = self._items.get(key)
        if (previous and previous['item_id'] == record['item_id']
                and previous.get('updated_at', 0) > record.get('updated_at', 0)):
            return
        record = redact_structure(record, self._clean)
        record['output_dir'] = (self._group or {}).get('output_dir', '')
        self._items[key] = record
        self._prompt_items[key] = record
        self.analysis_view.set_prompt_items(list(self._prompt_items.values()))
        if self._submission_phase_active and record.get('status') != 'pending':
            # The manager emits the generating group before its queued pending
            # records. Keep the submission header until the first real task
            # starts or settles, then switch to generation progress.
            self._submission_phase_active = False
        if self._submission_phase_active and record.get('status') == 'pending':
            self._submission_submitted_keys.add(key)
            items = self._right_items()
            if not self.submission_view.cells:
                self.submission_view.set_items(items)
            self._submission_submitted = len(self._submission_submitted_keys)
            self._right_launch_stage = 'generating'
            self.submission_view.set_submission_progress(
                self._submission_submitted, len(items))
        if self._submission_round_no and key in self._submission_round_keys:
            self.submission_view.update_round_item(self._submission_round_no, record)
            total, success, failed, completed = self.submission_view.round_item_counts(
                self._submission_round_no)
            self.submission_view.set_round_progress(
                self._submission_round_no, completed, failed)
            self.submission_view.set_generation_phase(total, success, failed)
        else:
            self.submission_view.update_item(record)
        if key not in self.item_labels:
            label = self._text_label()
            self.item_labels[key] = label
            self.items_layout.insertWidget(sorted(self.item_labels).index(key), label)
            label.setStyleSheet('color: %s;' % materials.palette()['text1'])
        name = tr('轮') if record['kind'] == 'carousel' else tr('详')
        parts = [f'{name}{record["seq"]}：{_item_text(record["status"])}']
        if record.get('model'):
            parts.append(tr('模型：{model}').format(model=record['model']))
        if record.get('size'):
            parts.append(record['size'])
        parts.extend(record.get('warnings', []))
        error_text, error_tooltip = EcommerceResultCard._display_error(record.get('error'), record)
        if error_text:
            parts.append(error_text)
        self.item_labels[key].setText(' · '.join(parts))
        self.item_labels[key].setToolTip(error_tooltip)
        self.result_panel.update_item(record)
        self._schedule_history_refresh()
        self._sync_right_states()

    def _refresh_results(self, group_id=None, *, refresh_history=True):
        group_id = group_id or (self._group or {}).get('group_id')
        if group_id:
            store = self.config_manager.ecommerce_store()
            group = store.get_group(group_id)
            if group:
                self._on_group(group, refresh_history=refresh_history)
                if group['status'] in ('analyzing', 'generating'):
                    for item in store.list_items(group_id):
                        self._on_item(item)

    @pyqtSlot(str, str)
    def _append_log(self, message, level='info'):
        message = self._clean(message)
        if message.startswith('[思考中] '):
            self._analysis_last_reasoning_at = time.monotonic()
            if self._analysis_started_at is not None:
                self.analysis_view.set_analysis_state('analyzing',
                                                      self.analysis_view._analysis_elapsed,
                                                      self._analysis_model_name)
            chunk = message[len('[思考中] '):]
            self._reasoning_chunks.append(chunk)
            self.analysis_view.append_reasoning(chunk)
        level = level if level in ('info', 'warning', 'error') else 'info'
        self._logs.append((message, level))
        self._logs = self._logs[-1000:]
        self._insert_log(message, level)

    def _insert_log(self, message, level):
        cursor = self.log_box.textCursor()
        cursor.movePosition(QTextCursor.End)
        format_ = QTextCharFormat()
        format_.setForeground(QColor(materials.palette()[{'info': 'text1', 'warning': 'warning', 'error': 'error'}[level]]))
        cursor.insertText(f'[{level}] {message}\n', format_)
        self.log_box.setTextCursor(cursor)
        self.log_box.ensureCursorVisible()

    @pyqtSlot(str, str)
    def _on_result(self, group_id, error):
        self._right_launch_stage = None
        operation = getattr(self._worker, 'operation', 'start') if self._worker else 'start'
        self._refresh_results(group_id, refresh_history=False)
        if operation == 'batch':
            if error:
                message = tr('批量制作结束，失败行已标记：{message}').format(message=error)
                self._append_log(message, 'warning')
                self._notice(message, warning=True)
            else:
                self._append_log(tr('批量制作结束，可在任务列表查看各任务组'), 'info')
            self._flush_history_refresh()
            self._sync_right_states()
            return
        if error:
            if self._analysis_group_id == (group_id or (self._group or {}).get('group_id')) and self._analysis_started_at is not None:
                self._analysis_failed = True
                self._stop_analysis_watchdog()
                self._analysis_started_at = None
                self.analysis_view.set_analysis_state('failed', self.analysis_view._analysis_elapsed,
                                                      self._analysis_model_name, error)
            self.stage_label.setText(tr('失败'))
            group_id = group_id or (self._group or {}).get('group_id')
            if self._logged_group_errors.get(group_id) != error:
                self._logged_group_errors[group_id] = error
                self._append_log(error, 'error')
            self._notice(error)
        elif self._group:
            self._append_log(self.stage_label.text() + ' · ' + self.summary_label.text(), 'info')
        self._schedule_history_refresh()
        self._flush_history_refresh()
        self._sync_right_states()

    @pyqtSlot()
    def _thread_stopped(self):
        operation = getattr(self._worker, 'operation', '') if self._worker else ''
        self._stop_analysis_watchdog()
        self._analysis_started_at = None
        self._analysis_last_reasoning_at = None
        self._right_launch_stage = None
        # Pool callbacks may be queued from different threads. Read the final
        # database snapshot once more before enabling regeneration actions.
        self._refresh_results(refresh_history=False)
        store = self.config_manager.ecommerce_store()
        for index, row in self._batch_row_snapshot.items():
            if index in self._batch_row_failures:
                continue
            if row in self.batch_page.rows and row.group_id:
                group = store.get_group(row.group_id)
                if group:
                    self._on_batch_row_changed(index, group)
            elif operation == 'batch' and row in self.batch_page.rows:
                self.batch_page.mark_row_cancelled(index)
        self._worker = None
        self._batch_row_snapshot = {}
        self._batch_row_failures.clear()
        if operation == 'batch':
            self.batch_page.set_running(False)
        self.batch_page.end_run()
        self.cancel_event = threading.Event()
        for card in self._form_cards:
            card.setEnabled(True)
        for capability in ('chat', 'image'):
            _picker, _dot, button = self._model_probe_controls(capability)
            button.setEnabled(capability not in self._model_probe_workers)
        self.cancel_button.setEnabled(False)
        self.result_panel.set_busy(False)
        self.task_list.set_busy(False)
        try:
            if operation != 'batch':
                self.batch_page.set_busy(False)
        except RuntimeError:
            pass
        self._refresh_conflicts()
        self._sync_right_states()
        self._schedule_history_refresh()
        self._flush_history_refresh()
        self.idle.emit()
        if self._close_when_idle:
            self.close()

    def open_output(self):
        if self._group and self._group.get('output_dir'):
            self._open_folder(self._group['output_dir'])

    def retranslate_ui(self):
        self.platform_selector.retranslate_ui()
        """语言切换：重翻本页静态控件与子组件/动态状态（幂等，异常兜底）。"""
        self.single_page_header.set_title(tr('电商图制作'))
        self.single_page_header.set_caption(tr('上传产品图，AI 自动生成电商轮播图与详情图'))
        self.empty_action_button.setText(tr('点击上传产品图'))
        for label, source in (
                (self.single_title_label, '电商图制作'),
                (self.single_subtitle_label, '上传产品图，AI 自动生成电商轮播图与详情图'),
                (self.history_tasks_button, '历史任务'),
                (self.batch_creation_button, '批量制作'),
                (self.completion_regenerate_button, '重新生成'),
                (self.completion_prompt_button, '提示词'),
                (self.completion_preview_button, '查看平台效果'),
                (self.footer_tasks_button, '查看任务组'),
                (self.footer_regenerate_button, '重新生成'),
                (self.footer_new_button, '+ 新建制作'),
                (self.footer_done_button, '已完成'),
                (self.empty_title_label, '填写完左侧信息后点击「开始制作」'),
                (self.empty_subtitle_label, 'AI 将自动分析产品并生成图片')):
            label.setText(tr(source))
        for action, source in self.prompt_actions:
            action.setText(tr(source))
        for view in (self.step_bar, self.analysis_view, self.submission_view):
            view.retranslate_ui()
        try:
            self.task_list.retranslate_ui()
        except Exception:
            pass
        try:
            self.batch_page.retranslate_ui()
        except Exception:
            pass
        try:
            self.result_panel.retranslate_ui()
        except Exception:
            pass
        for grid in (getattr(self, 'product_grid', None), getattr(self, 'style_grid', None)):
            try:
                grid.retranslate_ui()
            except Exception:
                pass
        self._sync_right_states()
        try:
            from ..i18n_helpers import retranslate_tree
            retranslate_tree(self)
        except Exception:
            pass
        try:
            self.refresh_effective_lines()
            self.refresh_model_pickers()
            if self._group:
                status = self._right_launch_stage or self._group.get('status')
                self.stage_label.setText(tr('取消中…') if self.busy and self.cancel_event.is_set()
                                 and status in ('analyzing', 'generating') else _stage_text(status))
                totals = self._group.get('totals', {})
                self.summary_label.setText(
                    tr('成功 {success} / 失败 {failed} / 取消 {skipped}').format(
                        success=totals.get('succeeded', 0),
                        failed=totals.get('failed', 0),
                        skipped=totals.get('cancelled', 0) + totals.get('skipped', 0)))
                for item in self.config_manager.ecommerce_store().list_items(
                        self._group['group_id']):
                    self._on_item(item)
            elif not self.busy:
                self.stage_label.setText(tr('等待开始'))
        except Exception:
            pass
        for capability in ('chat', 'image'):
            try:
                _picker, dot, _button = self._model_probe_controls(capability)
                identity = self._model_probe_fingerprints.get(capability)
                cached = self._model_probe_cache.get(identity) if identity else None
                if cached is not None:
                    self._apply_probe_result(capability, cached, cached_mode=True)
                else:
                    dot.setToolTip(tr('未测试'))
            except Exception:
                pass

    def showEvent(self, event):
        super().showEvent(event)
        if self._history_first_show:
            self._history_first_show = False
            self.task_list.setUpdatesEnabled(False)
        self._fit_model_columns()
        self._fit_single_columns()
        self._probe_closing = False
        self._probe_autostart = True
        for capability in ('chat', 'image'):
            identity = self._model_probe_fingerprint(capability)
            cached = self._model_probe_cache.get(identity)
            if cached is not None:
                self._apply_probe_result(capability, cached, cached_mode=True)
            self._schedule_auto_probe(capability)
            _picker, _dot, button = self._model_probe_controls(capability)
            button.setEnabled(not self.busy and capability not in self._model_probe_workers)
        self._history_dirty = True
        QTimer.singleShot(0, self._flush_history_refresh)

    def hideEvent(self, event):
        self._history_timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        if self.busy:
            self._close_when_idle = True
            self.cancel_generation()
            event.ignore()
            return
        self._probe_autostart = False
        self._history_timer.stop()
        for timer in getattr(self, '_model_probe_timers', {}).values():
            try:
                timer.stop()
            except RuntimeError:
                pass
        if self._lightbox is not None:
            try:
                self._lightbox.close()
            except RuntimeError:
                pass
            self._lightbox = None
        self._probe_closing = True
        super().closeEvent(event)

