"""Workspace page composed from Fluent cards and controls."""

import copy
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
import threading
import time
from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import QHBoxLayout, QSplitter, QVBoxLayout, QWidget, QScrollArea, QLayout, QSizePolicy, QFrame
from qfluentwidgets import CaptionLabel, FluentIcon as FIF, PrimaryPushButton, PushButton, TitleLabel, ScrollArea, InfoBar, ProgressBar, SwitchButton, IconWidget
from ..components.studio_dialog import StudioDialog, is_dialog_alive, safe_delete_dialog
from ..responsive import WrapLayout, scrollable_body
from core.task_manager import TaskManager, TERMINAL, ACTIVE, stamp
from core.matcher import StoryboardMatcher
from core.background import BackgroundJobs
from core.prompt_detector import annotate_tasks
from core.task_state import parameters_for_model, submission_images
from ..model_catalog_controller import runtime_config
from ..components.model_selector import catalog_snapshot, usable
from core.api_client import ApiClient
from core.http_client import Cancelled
from core.submission_ledger import SubmissionLedger, account_scope, is_orphan_uncertain, ledger_path
from ..components.submission_dialog import SubmissionRecoveryDialog, SubmissionRecoveryBatchDialog
from ..components.history_dialog import PermanentDeleteDialog
from ..history_cleanup import (DELETABLE_STATUSES, cleanup_local_cache, output_file,
                               recycle_file, remove_empty_product_folders)
from core.video_downloader import VideoDownloader, build_filename
from core.licensing import gate_block
from core.i18n import tr
from ..file_actions import open_local

from ..widgets.current_task_card import CurrentTaskCard
from ..widgets.data_source_card import DataSourceCard
from ..widgets.workspace_log import WorkspaceLog
from ..widgets.params_card import ParamsCard
from ..widgets.recent_completed_panel import RecentCompletedPanel
from ..widgets.workspace_task_table import WorkspaceTaskTable
from ..widgets.task_monitor_bar import TaskMonitorBar
from ..widgets.workspace_summary import WorkspaceSummary, directory_metrics
from ..widgets.workspace_directory_bar import WorkspaceDirectoryBar
from ..widgets.task_queue_panel import FILTER_KEYS
from ..widgets.workspace_surface import ImagePreview, BreathingDot, label, style_button, BLUE, GREEN, MUTED, RED


class _CancelAllDialog(StudioDialog):
    """取消全部任务的二次确认：破坏性操作不再一点即发。"""

    def __init__(self, parent=None):
        super().__init__(parent, tr('取消全部任务？'))
        self.viewLayout = self.body_layout
        self.resize(560, 230)
        self.viewLayout.addWidget(CaptionLabel(tr('取消全部任务？')))
        self.viewLayout.addWidget(CaptionLabel(
            tr('正在进行的任务将停止本地处理，远端任务可能继续执行；排队中的任务将被跳过。')))
        footer = QHBoxLayout()
        footer.addStretch(1)
        self.cancelButton = PushButton(tr('返回'))
        self.yesButton = PushButton(tr('确认取消'))
        self.cancelButton.clicked.connect(self.reject)
        self.yesButton.clicked.connect(self.accept)
        footer.addWidget(self.cancelButton)
        footer.addWidget(self.yesButton)
        self.viewLayout.addLayout(footer)


class WorkspacePage(QWidget):
    history_changed = pyqtSignal(object)
    navigation_requested = pyqtSignal(str)
    def __init__(self, config_manager, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("workspacePage")
        self.config_manager = config_manager
        self.task_manager = TaskManager(self)
        self.jobs = BackgroundJobs(self)
        self.history_jobs = BackgroundJobs(self)
        self.closing = threading.Event()
        self._scan_version = 0
        self._redownloading = False
        self._redownload_queue = []
        self._batch_recovery_prompts = []
        self._catalog_pending = False
        self._started_at = None
        self._elapsed = 0
        self._metrics_busy = False
        self._interactive_scan_busy = False
        self._active_recovery_dialog = None
        self._recovery_open_pending = False
        self._pending_recovery_records = []
        self._history_cache = list(config_manager.history_records())
        self._history_pending = []
        self._history_write_busy = False
        self._history_maintenance_busy = False
        self._metrics_refresh_pending = False
        from core.run_log import RunLog
        self.run_log = RunLog(Path(self.config_manager.path).parent / 'logs')
        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.timeout.connect(self._watch_fired)
        self._watch_seen = None
        self._watch_pending_scan = False
        self._watch_retry = 0
        self._api_state = 'unknown'
        self._api_message = ''
        self._product_progress_state = None
        self._build_ui()
        manager = self.task_manager
        self.start_button.clicked.connect(lambda: self.start_generation(interactive=True))
        self.pause_button.clicked.connect(self.toggle_pause)
        self.cancel_button.clicked.connect(self._confirm_cancel_all)
        self.current_task.skip_button.clicked.connect(manager.skip_current)
        self.task_monitor.skip_clicked.connect(manager.skip_current)
        self.task_monitor.details_clicked.connect(self.open_controls)
        self.task_monitor.resolve_clicked.connect(self.resolve_submission)
        self.current_task.cancel_button.clicked.connect(lambda: self.redownload(self.current_task.task_info))
        self.current_task.resolve_button.clicked.connect(lambda: self.resolve_submission(self.current_task.task_info))
        self.queue_panel.task_selected.connect(manager.select_current)
        self.queue_panel.model_override_requested.connect(self.force_task_model)
        self.queue_panel.reset_models_requested.connect(self.reset_task_models)
        self.queue_panel.reorder_requested.connect(self.reorder_references)
        self.queue_panel.preview_requested.connect(self.preview_image)
        self.queue_panel.action_requested.connect(self.task_action)
        manager.task_list_updated.connect(self._tasks_updated)
        manager.current_task_changed.connect(self._current_changed)
        manager.task_progress.connect(self.current_task.update_progress)
        manager.task_progress.connect(self.task_monitor.update_progress)
        manager.log_message.connect(self.append_log)
        manager.record_updated.connect(self._record)
        manager.running_changed.connect(self._running_changed)
        manager.pause_changed.connect(lambda paused: self.pause_button.setText(tr('继续') if paused else tr('暂停')))
        manager.all_finished.connect(self._finished)
        self.jobs.log_message.connect(self.append_log)
        self.data_source.directories_changed.connect(self.scan_sources)
        self.data_source.overrides_changed.connect(self.scan_sources)
        self.params_card.values_changed.connect(lambda key, value: self.scan_sources() if key == 'model' else None)
        self.params_card.values_changed.connect(lambda *_: self._refresh_row_parameters())
        self.recent_panel.update_history(self._history_cache)
        self._running_changed(False)
        self.append_log('工作台已加载：支持模型池、自动重试和并发控制；关闭模型池时使用工作台所选模型', 'info')
        QTimer.singleShot(0, self.scan_sources)
        self.stats_timer = QTimer(self); self.stats_timer.setInterval(1000)
        self.stats_timer.timeout.connect(self._update_summary); self.stats_timer.start()
        self.metrics_timer = QTimer(self); self.metrics_timer.setInterval(15000)
        self.metrics_timer.timeout.connect(self.refresh_metrics); self.metrics_timer.start()
        QTimer.singleShot(0, self.refresh_metrics)
        QTimer.singleShot(1500, self._startup_disk_cleanup)
        QTimer.singleShot(2500, self._arm_watch)

    def _build_ui(self):
        root = scrollable_body(self); root.setContentsMargins(26, 12, 26, 20); root.setSpacing(18)
        self.toolbar = QWidget(); self.toolbar.setMinimumHeight(56)
        header = WrapLayout(self.toolbar, spacing=12)
        # W4 示范：统一页头（title 18/26 + caption 12/18）。title_label 仍由
        # PageHeader 内部用 workspace_surface.label() 创建，保留 lightColor/darkColor
        # 颜色语义契约（test_theme_consistency）；字号 22→18 走 SHELL_FONT['title']。
        from ..shell.page_header import PageHeader
        # U1-2：页头文字色走 PageHeader 的双色对；这里的 title_color 是历史
        # 约定（近白标题，test_theme_consistency 锁定其 light/dark 映射）。
        self.page_header = PageHeader(title=tr('工作台'), caption=tr('集中管理生成任务、素材目录与运行状态'),
                                      title_color='#F4F5F7')
        self.title_label = self.page_header.title_label
        header.addWidget(self.page_header)
        self.navigation_tabs = {}
        from ..materials import palette
        _tab_th = palette()
        for key, text in [('workspace', tr('工作台')), ('history', tr('任务历史')), ('settings', tr('设置'))]:
            button = PushButton(text); button.setProperty('studioStyled', True); button.setFixedSize(76, 44)
            button.setStyleSheet('QPushButton {color:' + (_tab_th['text1'] if key == 'workspace' else _tab_th['text2']) +
                                 '; background:transparent; border:0; border-bottom:' + (f'2px solid {_tab_th["accent"]}' if key == 'workspace' else '2px solid transparent') + '; font-size:12px;} QPushButton:hover {color:' + _tab_th['text1'] + ';}')
            button.clicked.connect(lambda checked=False, route=key: self.navigation_requested.emit(route))
            self.navigation_tabs[key] = button; header.addWidget(button)
        for button in self.navigation_tabs.values():
            button.hide()
        self.status_line = QHBoxLayout(); self.status_line.setSpacing(7)
        self.status_dot = BreathingDot(BLUE, active=False); self.status_dot.setFixedSize(14, 18)
        self.status_text = label(tr('就绪'), 12, '#9CA3AF', True)
        self.product_status = label(f"{tr('产品')} 0/0", 12, '#9CA3AF'); self.task_status = label(f"{tr('任务')} 0/0", 12, '#9CA3AF')
        self.concurrent_status = label(f"{tr('并发')} 0", 12, '#9CA3AF'); self.elapsed_status = label(f"{tr('已运行')} 00:00:00", 12, '#9CA3AF', mono=True)
        # 状态胶囊：就绪/运行 与 已运行时长 合并为一条胶囊；产品/任务/并发数字改由概览卡区承载。
        self.status_pill = QFrame(); self.status_pill.setObjectName('statusPill'); self.status_pill.setFixedHeight(28)
        self._apply_pill_style()
        from ..materials import register_theme_callback
        register_theme_callback(self._refresh_pill_style)
        pill_layout = QHBoxLayout(self.status_pill); pill_layout.setContentsMargins(12, 0, 14, 0); pill_layout.setSpacing(7)
        pill_layout.addWidget(self.status_dot); pill_layout.addWidget(self.status_text); pill_layout.addWidget(self.elapsed_status)
        self.status_line.addWidget(self.status_pill)
        for widget in (self.product_status, self.task_status, self.concurrent_status):
            widget.hide()
        header.insertLayout(1, self.status_line)
        header.addStretch(1)
        self.api_dot = BreathingDot(MUTED); self.api_status = label(tr('未检测'), 11)
        self.api_status.setToolTip(tr('连接状态来自本次上游模型同步结果；上传鉴权请在设置中测试'))
        header.addWidget(self.api_dot); header.addWidget(self.api_status)
        self.auto_save = SwitchButton(); self.auto_save.setOnText(''); self.auto_save.setOffText('')
        view = self.config_manager.config.get('workspace_view', {})
        self.auto_save.setChecked(view.get('auto_save', True))
        self.auto_save.setToolTip(tr('自动保存日志高度与任务筛选；参考图顺序、生成参数和任务记录始终即时保存'))
        self.auto_save_label = label(tr('自动保存'), 11)
        header.addWidget(self.auto_save_label); header.addWidget(self.auto_save)
        self.start_button = style_button(PrimaryPushButton(FIF.PLAY, tr('开始生成')), primary=True)
        self.pause_button = style_button(PushButton(FIF.PAUSE, tr('暂停')))
        for button in (self.pause_button, self.start_button):
            button.setFixedHeight(36); header.addWidget(button)
        root.addWidget(self.toolbar)
        self.summary = WorkspaceSummary(); self.summary.update_paths(self.config_manager.config['paths'])
        self.summary.directory_requested.connect(self.choose_directory); root.addWidget(self.summary)
        self.directory_bar = WorkspaceDirectoryBar()
        self.directory_bar.choose_requested.connect(self.choose_directory)
        root.addWidget(self.directory_bar)
        # 常驻任务监看带：当前任务与实时进度提升到主界面第一屏（完整详情仍在弹窗）。
        self.task_monitor = TaskMonitorBar()
        root.addWidget(self.task_monitor)
        self.recovery_bar = QFrame()
        self.recovery_bar.setObjectName('submissionRecoveryBar')
        self.recovery_bar.setStyleSheet(
            '#submissionRecoveryBar{background:rgba(240,169,59,.14);'
            'border:1px solid rgba(240,169,59,.42);border-radius:8px;}')
        recovery_layout = WrapLayout(self.recovery_bar)
        recovery_layout.setContentsMargins(14, 7, 14, 7)
        recovery_layout.setSpacing(10)
        self.recovery_label = CaptionLabel()
        self.recovery_label.setWordWrap(True)
        recovery_layout.addWidget(self.recovery_label, 1)
        self.recovery_button = PushButton(FIF.INFO, tr('逐条核对'))
        self.recovery_button.setFixedHeight(32)
        self.recovery_button.setToolTip(tr('逐条处理所有提交待确认记录'))
        self.recovery_button.clicked.connect(self._open_pending_recovery)
        recovery_layout.addWidget(self.recovery_button)
        root.addWidget(self.recovery_bar)
        self.recovery_bar.hide()
        self.product_progress_label = label('', 11)
        self.product_progress = ProgressBar()
        self.product_progress.hide()
        self.product_progress.setRange(0, 1)
        self.product_progress.setValue(0)
        self.product_progress_label.setWordWrap(True)
        self.status_row = WrapLayout(); self.status_row.addWidget(self.product_progress_label); self.status_row.addStretch(1)
        self.splitter = QSplitter(Qt.Vertical); self.splitter.setHandleWidth(8); self.splitter.setChildrenCollapsible(False)
        self.queue_panel = WorkspaceTaskTable(self.config_manager.config['workspace'])
        self.queue_panel.setMinimumHeight(240)
        self.cancel_button = self.queue_panel.cancel_button
        self.splitter.addWidget(self.queue_panel)
        self.log_drawer = WorkspaceLog(); self.log_drawer.setMinimumHeight(44)
        self.log_drawer.header.insertLayout(1, self.status_row)
        self.splitter.addWidget(self.log_drawer)
        self.splitter.setStretchFactor(0, 1); self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes([600, view.get('log_height', 140)])
        root.addWidget(self.splitter, 1)
        self.splitter.splitterMoved.connect(self._save_view)
        self.auto_save.checkedChanged.connect(self._auto_save_changed)
        saved_filter = view.get('task_filter', '全部')
        saved_index = view.get('task_filter_index')
        filter_index = saved_index if isinstance(saved_index, int) and 0 <= saved_index < len(FILTER_KEYS) else next(
            (position for position, key in enumerate(FILTER_KEYS) if saved_filter in (key, tr(key))), 0)
        self.queue_panel.filter_box.setCurrentIndex(filter_index)
        self.queue_panel.filter_box.currentTextChanged.connect(self._save_view)
        self.log_drawer.view_changed.connect(self._log_toggled)
        # Existing parameter, matching and submission recovery controls remain
        # accessible in a workspace tool dialog, without occupying table space.
        self.controls_dialog = StudioDialog(self, tr('生成参数与任务详情'))
        self.controls_dialog.setObjectName('workspaceControls')
        self.controls_dialog.resize(980, 820)
        dialog_layout = self.controls_dialog.body_layout
        center = QWidget(); center_layout = QVBoxLayout(center); center_layout.setContentsMargins(4, 4, 4, 4); center_layout.setSpacing(16)
        self.data_source = DataSourceCard(self.config_manager, self.append_log); self.params_card = ParamsCard(self.config_manager); self.current_task = CurrentTaskCard(self.append_log)
        self.data_source.before_match_dialog = self._prepare_match_dialog
        # Wire the match-details action only after the data source card exists.
        self.directory_bar.match_requested.connect(self.data_source.open_match_dialog)
        for card in (self.data_source, self.params_card, self.current_task):
            card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        # 弹窗信息架构：当前任务进度置顶（先看进度再调参数），数据源与参数随后。
        center_layout.addWidget(self.current_task)
        center_layout.addWidget(self.data_source)
        center_layout.addWidget(self.params_card)
        self.center_scroll = ScrollArea()
        self.center_scroll.setFrameShape(QScrollArea.NoFrame)
        self.center_scroll.setWidgetResizable(True)
        self.center_scroll.setWidget(center)
        self.recent_panel = RecentCompletedPanel(self.append_log)
        self.recent_panel.action_requested.connect(self.choose_directory)
        center_layout.addWidget(self.recent_panel)
        center_layout.addStretch(1)
        dialog_layout.addWidget(self.center_scroll, 1)
        self.close_button = style_button(PushButton(tr('关闭'))); self.close_button.setFixedHeight(32); self.close_button.clicked.connect(self.controls_dialog.accept); dialog_layout.addWidget(self.close_button, 0, Qt.AlignRight)
        self.queue_panel.params_button.clicked.connect(self.open_controls)
        self.queue_panel.match_button.clicked.connect(self.data_source.open_match_dialog)
        self.queue_panel.select_prompts_requested.connect(lambda: self.choose_directory('prompts'))
        self.set_debug_mode(self.config_manager.config.get('diagnostics', {}).get('debug_mode', False))
        self.params_card.parameters_adjusted.connect(self.append_log)

    def retranslate_ui(self):
        """语言切换后重建工作台页面与全部子控件文案；不重建任务表、不丢状态。"""
        try:
            self.title_label.setText(tr('工作台'))
            self.page_header.set_caption(tr('集中管理生成任务、素材目录与运行状态'))
            for key, text in (('workspace', tr('工作台')), ('history', tr('任务历史')), ('settings', tr('设置'))):
                button = self.navigation_tabs.get(key)
                if button is not None:
                    button.setText(text)
                    # 导航 tab 文本变化后重新锁宽，避免英文标签被裁切。
                    button.setFixedSize(76, 44)
            self.auto_save_label.setText(tr('自动保存'))
            self.auto_save.setToolTip(tr('自动保存日志高度与任务筛选；参考图顺序、生成参数和任务记录始终即时保存'))
            self.start_button.setText(tr('开始生成'))
            self.pause_button.setText(tr('继续') if self.task_manager.is_paused else tr('暂停'))
            self.recovery_button.setText(tr('逐条核对'))
            self.close_button.setText(tr('关闭'))
            try:
                self.controls_dialog.set_title(tr('生成参数与任务详情'))
            except Exception:
                pass
            for child in (self.summary, self.directory_bar, self.task_monitor, self.queue_panel,
                          self.log_drawer, self.data_source, self.params_card, self.current_task,
                          self.recent_panel):
                callback = getattr(child, 'retranslate_ui', None)
                if callable(callback):
                    try:
                        callback()
                    except Exception:
                        continue
            self._render_api_status()
            self._render_product_progress()
            self._update_recovery_bar()
            # 复用与运行状态一致的刷新路径，重算按钮可用态与状态提示（tooltip 也是文案）。
            self._running_changed(self.task_manager.is_running)
            if self._interactive_scan_busy:
                self.data_source.status_label.setText(tr('正在扫描匹配...'))
                self.status_text.setText(tr('正在扫描匹配...'))
        except RuntimeError:
            pass

    def _apply_pill_style(self):
        from ..materials import palette
        from ..tokens import RADIUS
        th = palette()
        ar, ag, ab = th['accent_rgb']
        self.status_pill.setStyleSheet(
            f'#statusPill{{background:rgba({ar},{ag},{ab},.10); border:1px solid rgba({ar},{ag},{ab},.28); '
            f'border-radius:{RADIUS["container"]}px;}}'
        )

    def _refresh_pill_style(self):
        try:
            self._apply_pill_style()
        except RuntimeError:
            pass

    def paintEvent(self, event):
        # 页面保持透明，让窗口的深色渐变背景透出。
        pass

    def open_controls(self):
        if self._history_maintenance_busy:
            InfoBar.info(tr('正在清理历史或缓存'), tr('请等待清理或删除确认完成后再查看详情'), parent=self, duration=3500)
            return
        if self._active_recovery_dialog is not None and self._active_recovery_dialog.isVisible():
            InfoBar.info(tr('待确认弹窗正在处理'), tr('请先完成或关闭当前待确认弹窗'), parent=self, duration=3500)
            return
        active_match = getattr(self.data_source, 'active_match_dialog', None)
        if active_match is not None and active_match.isVisible():
            active_match.reject()
        self.controls_dialog.show(); self.controls_dialog.raise_(); self.controls_dialog.activateWindow()

    def _prepare_match_dialog(self, prompt_path=None):
        """Close the non-modal details window before opening match details."""
        if self._history_maintenance_busy:
            InfoBar.info(tr('正在清理历史或缓存'), tr('清理完成后可查看匹配详情'), parent=self, duration=3500)
            return False
        if self._active_recovery_dialog is not None and self._active_recovery_dialog.isVisible():
            InfoBar.info(tr('待确认弹窗正在处理'), tr('请先完成或关闭当前待确认弹窗'), parent=self, duration=3500)
            return False
        if self.controls_dialog.isVisible():
            self.controls_dialog.close()
            QTimer.singleShot(0, lambda path=prompt_path: self.data_source.open_match_dialog(path))
            return False
        return True

    def _prepare_recovery_dialog(self, on_ready=None):
        """Ensure recovery is always parented by the main window alone."""
        if self._active_recovery_dialog is not None and self._active_recovery_dialog.isVisible():
            InfoBar.info(tr('待确认弹窗已打开'), tr('请先完成当前核对，不能重复打开多个弹窗'), parent=self, duration=3500)
            return False
        if self._recovery_open_pending:
            InfoBar.info(tr('待确认弹窗正在打开'), tr('请稍候，不能重复打开多个弹窗'), parent=self, duration=2500)
            return False
        closed_dialog = False
        if self.controls_dialog.isVisible():
            self.controls_dialog.close()
            closed_dialog = True
        active_match = getattr(self.data_source, 'active_match_dialog', None)
        if active_match is not None and active_match.isVisible():
            active_match.reject()
            closed_dialog = True
        if closed_dialog:
            self._recovery_open_pending = True
            if on_ready is not None:
                def continue_recovery():
                    self._recovery_open_pending = False
                    on_ready()
                QTimer.singleShot(0, continue_recovery)
            return False
        return True

    def _set_recovery_entry_busy(self, busy):
        """Lock every workspace entry that could create another dialog."""
        busy = bool(busy)
        if is_dialog_alive(self.controls_dialog):
            self.controls_dialog.setEnabled(not busy)
        history_page = getattr(self.window(), 'history_page', None)
        if history_page is not None:
            history_page.set_recovery_busy(busy)
        self.queue_panel.match_button.setEnabled(not busy and not self.task_manager.is_running)
        self.queue_panel.match_button.setToolTip(
            tr('待确认弹窗打开中，完成或关闭后可查看匹配详情') if busy else
            tr('队列、扫描或下载进行中，完成后可查看匹配详情') if self.task_manager.is_running else '')
        self.queue_panel.more_button.setEnabled(not busy and not self.task_manager.is_running)
        self.queue_panel.more_button.setToolTip(
            tr('待确认弹窗打开中，完成或关闭后可使用更多操作') if busy else
            tr('队列、扫描或下载进行中，完成后可使用更多操作') if self.task_manager.is_running else
            tr('更多操作'))
        self.task_monitor.details_button.setEnabled(not busy)
        self.task_monitor.details_button.setToolTip(
            tr('待确认弹窗打开中，完成或关闭后可查看详情') if busy else tr('查看当前任务详情'))
        self.task_monitor.resolve_button.setEnabled(
            not busy and not self.task_manager.is_running and not self._redownloading and
            self.task_monitor.task_info.get('status') == 'submission_unknown')
        self.task_monitor.resolve_button.setToolTip(
            tr('待确认弹窗打开中，完成或关闭后可继续处理') if busy else
            tr('请先暂停并结束当前队列或下载') if self.task_manager.is_running or self._redownloading else
            tr('处理该条提交待确认记录'))
        self.current_task.resolve_button.setEnabled(
            not busy and not self.task_manager.is_running and not self._redownloading and
            self.current_task.task_info.get('status') == 'submission_unknown')
        self.current_task.resolve_button.setToolTip(
            tr('待确认弹窗打开中，完成或关闭后可继续处理') if busy else
            tr('请先暂停并结束当前队列或下载') if self.task_manager.is_running or self._redownloading else
            tr('处理该条提交待确认记录'))
        self.recovery_button.setEnabled(
            not busy and not self.task_manager.is_running and not self._redownloading and
            bool(self._pending_recovery_records))
        self.recovery_button.setToolTip(
            tr('待确认弹窗打开中，请先完成或关闭当前核对') if busy else
            tr('请先暂停并结束当前队列或下载') if self.task_manager.is_running or self._redownloading else
            tr('逐条处理所有提交待确认记录'))

    def _pending_records(self, sources=None):
        records = []
        seen = set()
        for source in sources if sources is not None else list(self.task_manager.tasks) + list(self._history_cache):
            record = source.get('duplicate_record') or source
            if (source.get('status') != 'submission_unknown' and
                    record.get('status') != 'submission_unknown' and
                    source.get('ledger_state') not in {'unknown', 'submitting', 'reserved'} and
                    record.get('ledger_state') not in {'unknown', 'submitting', 'reserved'}):
                continue
            key = record.get('ledger_id') or record.get('local_id') or record.get('prompt_path')
            if key in seen:
                continue
            seen.add(key)
            records.append(dict(record, status='submission_unknown'))
        return records

    def _update_recovery_bar(self, tasks=None):
        records = self._pending_records()
        self._pending_recovery_records = records
        visible = bool(records) and not self.closing.is_set()
        self.recovery_bar.setVisible(visible)
        self.recovery_label.setText(
            tr('有 {count} 条提交待确认，队列已阻止重复创建，请逐条核对后继续。').format(count=len(records)))
        self.recovery_button.setEnabled(visible and not self.task_manager.is_running and not self._redownloading and
                                        not self._history_maintenance_busy and self._active_recovery_dialog is None)
        self.recovery_button.setToolTip(
            tr('请先暂停并结束当前队列或下载') if visible and not self.recovery_button.isEnabled()
            else tr('逐条处理所有提交待确认记录'))

    def _open_pending_recovery(self):
        self.resolve_submissions(None)

    def choose_directory(self, key):
        if self.task_manager.is_running or self._interactive_scan_busy or self._redownloading:
            InfoBar.info(tr('当前无法选择目录'), tr('请先等待当前队列、匹配扫描或下载结束'), parent=self, duration=4000)
            return
        self.data_source._choose(key, self.data_source.fields[key])

    def _set_interactive_scan_busy(self, busy, restore_status=True):
        """Lock controls while the user-initiated matcher runs off the UI thread."""
        self._interactive_scan_busy = bool(busy)
        blocked = self._interactive_scan_busy or self.task_manager.is_running or self._redownloading
        if self._interactive_scan_busy:
            self._interactive_scan_restore_status = bool(restore_status)
            if restore_status:
                self._interactive_scan_status_text = self.data_source.status_label.text()
            self.data_source.status_label.setText(tr('正在扫描匹配...'))
            self.status_text.setText(tr('正在扫描匹配...'))
        else:
            if getattr(self, '_interactive_scan_restore_status', True):
                # 语言切换后不能回放旧语言快照：按当前语言重算数据源状态。
                self.data_source._render_status()
            self._interactive_scan_status_text = None
            self._interactive_scan_restore_status = True
            self.status_text.setText(tr('批量生成中') if self.task_manager.is_running else tr('就绪'))
        self.start_button.setEnabled(not blocked and not self.closing.is_set())
        busy_tip = '' if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后恢复')
        self.start_button.setToolTip(busy_tip)
        self.queue_panel.match_button.setEnabled(not blocked)
        self.queue_panel.match_button.setToolTip('' if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后可查看匹配详情'))
        self.queue_panel.more_button.setEnabled(not blocked)
        self.queue_panel.more_button.setToolTip('' if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后可使用更多操作'))
        self.queue_panel.params_button.setEnabled(not blocked)
        self.queue_panel.params_button.setToolTip('' if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后可编辑参数'))
        self.queue_panel.reset_models_button.setEnabled(not blocked)
        self.queue_panel.reset_models_button.setToolTip('' if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后可重置模型'))
        self.directory_bar.match_button.setEnabled(not blocked)
        self.directory_bar.match_button.setToolTip('' if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后可查看匹配详情'))
        self.data_source.match_button.setEnabled(not blocked)
        self.data_source.match_button.setToolTip('' if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后可查看匹配详情'))
        for button in self.data_source.choose_buttons:
            button.setEnabled(not blocked)
            button.setToolTip('' if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后可选择目录'))
        self.params_card.set_busy(blocked)
        self.queue_panel.set_busy(blocked)
        self.queue_panel.set_models_editable(not blocked)
        self.directory_bar.set_busy(blocked)
        for card in self.summary.cards[:3]:
            card.choose_button.setEnabled(not blocked)
            card.choose_button.setToolTip('' if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后可选择目录'))
        for row in self.queue_panel.rows:
            row.more_button.setEnabled(not blocked)
            row.more_button.setToolTip(tr('更多操作') if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后可使用'))
            row.images_button.setEnabled(not blocked)
            row.images_button.setToolTip(tr('查看每个提示词绑定的参考图') if not blocked else tr('正在扫描匹配、运行队列或下载中，完成后可查看'))

    def _auto_save_changed(self, enabled):
        self.config_manager.update(('workspace_view', 'auto_save'), bool(enabled))
        self._save_view()

    def _save_view(self, *_):
        if self.auto_save.isChecked():
            current = dict(self.config_manager.config.get('workspace_view', {}))
            current.update(auto_save=True, log_height=self.log_drawer.height() if self.log_drawer._expanded else self.log_drawer._saved_height,
                           task_filter=self.queue_panel.filter_box.currentText(),
                           task_filter_index=self.queue_panel.filter_box.currentIndex())
            self.config_manager.update(('workspace_view',), current)

    def _log_toggled(self):
        sizes = self.splitter.sizes(); height = self.log_drawer._saved_height if self.log_drawer._expanded else 44
        self.splitter.setSizes([max(100, sum(sizes)-height), height]); self._save_view()

    def set_api_connection(self, connected, message=''):
        self._api_state = 'connected' if connected else 'offline'
        self._api_message = message
        color = GREEN if connected else RED
        self.api_dot.setTextColor(color, color)
        self.api_status.setTextColor(color, color)
        self._render_api_status()

    def _render_api_status(self):
        """按当前语言重渲染接口状态文案；颜色沿用最近一次状态语义。"""
        state = getattr(self, '_api_state', 'unknown')
        text = {'connected': tr('已连接'), 'offline': tr('离线缓存'), 'checking': tr('检测中'),
                'unconfigured': tr('未配置'), 'untested': tr('未检测')}.get(state, tr('未检测'))
        self.api_status.setText(text)
        if state in ('connected', 'offline'):
            self.api_status.setToolTip(
                getattr(self, '_api_message', '') or tr('已验证模型列表接口；上传鉴权请在设置中测试'))
        elif state == 'unknown':
            self.api_status.setToolTip(tr('连接状态来自本次上游模型同步结果；上传鉴权请在设置中测试'))

    def refresh_api_state(self):
        controller = getattr(self.config_manager, 'model_catalog_controller', None)
        identity = controller.identity() if controller else None
        if identity != getattr(self, '_api_identity', None):
            self._api_identity = identity
            configured = bool(identity and identity[1])
            from PyQt5.QtGui import QColor
            from ..materials import is_light
            # 状态语义区分：未配置=橙色预警，未检测=灰色。
            # C2b：#A9770F 对 #f5f7fa 只有 3.67，12px 正文需 4.5；加深到 #8A5A00 = 5.52。
            self._api_state = 'untested' if configured else 'unconfigured'
            raw = MUTED if configured else ('#8A5A00' if is_light() else '#D9A94E')
            color = QColor(raw)
            self.api_status.setTextColor(color, color)
            self.api_dot.setTextColor(color, color)
            self._render_api_status()
        if controller and controller.syncing:
            self._api_state = 'checking'
            self._render_api_status()

    def _refresh_row_parameters(self):
        for row in self.queue_panel.rows:
            row.defaults = self.config_manager.config['workspace']
        self._tasks_updated(self.queue_panel._tasks)

    def refresh_metrics(self):
        if self.closing.is_set():
            return
        if self._metrics_busy:
            self._metrics_refresh_pending = True
            return
        self._metrics_busy = True
        paths = dict(self.config_manager.config['paths'])
        self.summary.update_paths(paths)
        self.directory_bar.refresh(paths, self.queue_panel._tasks)
        def done(metrics):
            self._metrics_busy = False
            if not self.closing.is_set() and paths == self.config_manager.config['paths']:
                self.summary.update_metrics(metrics)
                self.directory_bar.refresh(paths, self.queue_panel._tasks, metrics)
            elif not self.closing.is_set():
                QTimer.singleShot(0, self.refresh_metrics)
            if self._metrics_refresh_pending and not self.closing.is_set():
                self._metrics_refresh_pending = False
                QTimer.singleShot(0, self.refresh_metrics)
        def failed(message):
            self._metrics_busy = False
            self.append_log('目录统计暂不可用：' + message, 'warning')
            if self._metrics_refresh_pending and not self.closing.is_set():
                self._metrics_refresh_pending = False
                QTimer.singleShot(0, self.refresh_metrics)
        self.jobs.start(lambda: directory_metrics(paths), done, failed)

    def _update_summary(self):
        elapsed = time.monotonic()-self._started_at if self._started_at is not None else self._elapsed
        tasks = self.queue_panel._tasks
        running = self.task_manager.is_running
        self.summary.update_tasks(tasks, self._history_cache, elapsed, running)
        self._update_status_strip(tasks, elapsed, running)

    def _update_status_strip(self, tasks, elapsed, running):
        """顶栏实时状态：就绪/批量生成中 · 已运行时长（产品/任务/并发数字由概览卡区展示）。"""
        self.status_dot.active = running
        self.status_dot.update()
        self.status_text.setText(tr('批量生成中') if running else tr('就绪'))
        groups = {t.get('product') or '未分组' for t in tasks}
        product_done = sum(all(t.get('status') in TERMINAL for t in tasks if (t.get('product') or '未分组') == group)
                           for group in groups) if groups else 0
        self.product_status.setText(f"{tr('产品')} {product_done}/{len(groups)}")
        finished = sum(t.get('status') == 'completed' for t in tasks)
        self.task_status.setText(f"{tr('任务')} {finished}/{len(tasks)}")
        active = sum(t.get('status') in {'queued', 'uploading', 'submitting', 'processing', 'downloading'} for t in tasks)
        self.concurrent_status.setText(f"{tr('并发')} {active}")
        seconds = int(elapsed)
        self.elapsed_status.setText(f"{tr('已运行')} {seconds//3600:02d}:{seconds%3600//60:02d}:{seconds%60:02d}")

    def _confirm_cancel_all(self):
        """取消全部：破坏性操作先确认；未运行时直接完成（无副作用）。"""
        if not self.task_manager.is_running:
            self.task_manager.cancel_all()
            return
        dialog = _CancelAllDialog(self)
        try:
            if dialog.exec():
                self.task_manager.cancel_all()
        finally:
            safe_delete_dialog(dialog)

    def reorder_references(self, index, paths):
        tasks = self.queue_panel._tasks
        if self.task_manager.is_running or self._redownloading or not 0 <= index < len(tasks):
            InfoBar.info(tr('当前无法调整参考图'), tr('请先结束当前队列或下载，再调整图片顺序'), parent=self, duration=4000)
            return
        task = tasks[index]
        if task.get('status') in ACTIVE or Counter(paths) != Counter(task.get('images', [])):
            self.append_log('参考图顺序未保存：排序不能增加或移除图片', 'warning'); return
        key = task.get('prompt_path')
        if not key:
            InfoBar.warning(tr('无法保存图片顺序'), tr('该任务缺少提示词路径'), parent=self, duration=4000)
            return
        previous = dict(self.config_manager.config.get('match_overrides', {}))
        overrides = dict(previous); overrides[key] = list(paths)
        if not self.config_manager.update(('match_overrides',), overrides):
            self.config_manager.update(('match_overrides',), previous, save=False)
            InfoBar.error(tr('保存失败'), tr('参考图顺序未能保存，请查看执行日志'), parent=self, duration=4500)
            return
        task = copy.deepcopy(task); task['images'] = list(paths)
        updated = list(tasks); updated[index] = task; self._tasks_updated(updated)
        for match in self.data_source.matches:
            if match.get('prompt_path') == key:
                match['images'] = list(paths)
        self.append_log(f'{task["prompt_name"]}：已保存 {len(paths)} 张参考图顺序，对应 Picture 1–{len(paths)}', 'success')

    def preview_image(self, path):
        if is_dialog_alive(getattr(self, 'image_preview', None)):
            self.image_preview.close()
            safe_delete_dialog(self.image_preview)
        self.image_preview = ImagePreview(path, self.window()); self.image_preview.show()

    def task_action(self, index, action):
        if self._interactive_scan_busy:
            InfoBar.info(tr('正在扫描匹配'), tr('请等待当前扫描完成'), parent=self, duration=3000)
            return
        if action == 'menu' and (self.task_manager.is_running or self._redownloading):
            InfoBar.info(tr('当前无法打开任务操作'), tr('请先暂停并结束当前队列或下载'), parent=self, duration=4000)
            return
        if not 0 <= index < len(self.queue_panel._tasks):
            InfoBar.info(tr('任务已变化'), tr('该任务行已刷新，请重新选择后再操作'), parent=self, duration=3000)
            return
        task = self.queue_panel._tasks[index]
        if action == 'resolve':
            self.resolve_submission(task)
        elif action == 'match':
            if not self.task_manager.is_running:
                self.data_source.open_match_dialog(task.get('prompt_path'))
            else:
                InfoBar.info(tr('当前无法打开匹配详情'), tr('请先暂停并结束当前队列'), parent=self, duration=4000)
        elif action == 'menu':
            menu = self.queue_panel.action_menu(index)
            button = self.queue_panel.rows[index].more_button
            menu.exec(button.mapToGlobal(button.rect().bottomLeft())); menu.deleteLater()
        elif action == 'download':
            self.redownload(task)
        elif action == 'folder':
            path = task.get('result_path') or task.get('output_dir') or self.config_manager.config['paths']['output']
            if path:
                # A moved/deleted output video must not hide its existing folder.
                directory = str(Path(path).parent) if task.get('result_path') else path
                open_local(directory, self.append_log)
        elif action == 'logs':
            self.log_drawer.focus_task(task['prompt_name'])
        elif action == 'details':
            self.current_task.update_task(index, {**task, 'model': task.get('model') or task.get('requested_model', '')})
            self.open_controls(); self.center_scroll.ensureWidgetVisible(self.current_task)
        elif action == 'skip':
            if self.task_manager.is_running and task.get('status') in ACTIVE:
                self.task_manager.select_current(index); self.task_manager.skip_current()
            else:
                InfoBar.info(tr('当前无法跳过任务'), tr('只有运行中的活动任务可以跳过'), parent=self, duration=4000)
        elif action == 'retry':
            if self.task_manager.is_running or self._redownloading:
                InfoBar.info(tr('当前无法重试'), tr('请先暂停并结束当前队列或下载'), parent=self, duration=4000)
                return
            if task.get('status') == 'submission_unknown':
                self.resolve_submission(task); return
            if task.get('status') == 'completed':
                self.regenerate(task); return
            if not task.get('prompt_path'):
                InfoBar.warning(tr('无法重试'), tr('该任务缺少提示词路径'), parent=self, duration=4000)
                return
            config = runtime_config(self.config_manager)
            config['_only_prompt_paths'] = [task['prompt_path']]
            try:
                # The normal ledger still decides resume/duplicate/uncertain;
                # retry never bypasses safety or manufactures a new signature.
                self.task_manager.start_tasks(config)
            except Exception as error:
                self.append_log(f'无法重试：{error}', 'error')

    def append_log(self, message: str, level: str = "info"):
        self.log_drawer.append_log(message, level)
        run_log = getattr(self, 'run_log', None)
        if run_log is not None:
            try:
                run_log.write(message, level)
            except Exception:
                pass

    def set_debug_mode(self, enabled):
        self.log_drawer.set_debug_mode(enabled)
        self.current_task.set_debug_mode(enabled)
        if self.task_manager.worker is not None:
            self.task_manager.worker.debug_mode = bool(enabled)

    def scan_sources(self):
        if self._history_maintenance_busy:
            InfoBar.info(tr('正在清理历史或缓存'), tr('清理完成后可重新匹配'), parent=self, duration=4000)
            return
        if self._interactive_scan_busy:
            if self._watch_pending_scan:
                self.append_log('无人值守监听：已有匹配扫描进行中，本次扫描将在下一轮监听重试', 'info')
                self._arm_watch()
            else:
                InfoBar.info(tr('正在扫描匹配'), tr('请等待当前扫描完成，扫描结束后可再次匹配'), parent=self, duration=3000)
            return
        self._scan_version += 1
        version = self._scan_version
        from_watch = self._watch_pending_scan
        self._watch_pending_scan = False
        if self.closing.is_set():
            return
        if self.task_manager.is_running or self._redownloading:
            if from_watch:
                self.append_log('无人值守监听：队列或下载仍在运行，本次扫描将在下一轮监听重试', 'info')
                self._arm_watch()
            else:
                InfoBar.info(tr('当前无法匹配'),
                             tr('请先暂停并结束当前队列或下载，再重新匹配'),
                             parent=self, duration=4000)
            return
        self.summary.update_paths(self.config_manager.config['paths'])
        self.refresh_metrics()
        config = runtime_config(self.config_manager)
        if not config['paths']['prompts']:
            self.data_source.set_matches([], [])
            self._tasks_updated([])
            self._arm_watch()
            return
        self._set_interactive_scan_busy(True, restore_status=False)
        def scan():
            matcher = StoryboardMatcher.from_config(config)
            matched = matcher.scan_and_match(config['paths'])
            annotate_tasks(matched, config)
            automatic_matcher = StoryboardMatcher(matcher.recursive)
            automatic = automatic_matcher.scan_and_match(config['paths'])
            return matched, automatic, matcher.warnings
        def done(result):
            try:
                if version != self._scan_version or self.task_manager.is_running or self.closing.is_set():
                    return
                self._watch_retry = 0
                matched, automatic, warnings = result
                self.data_source.set_matches(matched, automatic)
                self._tasks_updated(matched)
                for warning in warnings:
                    self.append_log(warning, 'warning')
                count = sum(t['matched'] for t in matched)
                self.append_log(f'扫描匹配完成：共{len(matched)}个提示词，{count}个已匹配，{len(matched)-count}个未匹配', 'info')
                for task in matched:
                    name = Path(task['prompt_path']).name
                    if not task['images']:
                        self.append_log(f'未匹配：{name}，原因：{task.get("skip_reason") or "没有找到同名、前缀或同序号图片"}', 'warning')
                    model = task.get('requested_model') or config['workspace']['model']
                    limit = len(submission_images(task, model, config.get('_model_catalog')))
                    if limit < len(task['images']):
                        self.append_log(f'提示词{name}绑定了{len(task["images"])}张图，模型{model}最多支持{limit}张，已自动截取前{limit}张', 'warning')
                self._watch_note_scan(matched, from_watch)
            finally:
                self._set_interactive_scan_busy(False, restore_status=False)
        def failed(message):
            try:
                if version != self._scan_version or self.closing.is_set() or self.task_manager.is_running:
                    return
                self.data_source.set_matches([], [])
                self._tasks_updated([])
                self.data_source.set_status_override('scan_failed')
                self.append_log(message, 'error')
                # 无人值守监听：一次扫描失败不能让挂机静默停摆，按退避重挂。
                interval = self._watch_interval()
                if interval <= 0:
                    return
                self._watch_retry = min(self._watch_retry + 1, 5)
                delay = min(300, 30 * 2 ** (self._watch_retry - 1))
                self._watch_timer.start(delay * 1000)
                self.append_log(f'无人值守监听：本次重扫失败，{delay} 秒后自动重试（第 {self._watch_retry} 次）', 'warning')
            finally:
                self._set_interactive_scan_busy(False, restore_status=False)
        try:
            self.jobs.start(scan, done, failed)
        except Exception as error:
            self._set_interactive_scan_busy(False, restore_status=False)
            self.append_log(f'无法开始匹配扫描：{error}', 'error')
            InfoBar.warning(tr('匹配扫描未开始'), str(error), parent=self, duration=4500)

    def _choose_unmatched_policy(self, tasks):
        dialog = StudioDialog(self, tr('未匹配参考图'))
        dialog.resize(560, 300)
        message = CaptionLabel(tr('检测到{count}个提示词未匹配参考图，是否继续？').format(count=len(tasks)))
        message.setWordWrap(True)
        dialog.body_layout.addWidget(message)
        names = CaptionLabel('\n'.join(Path(t['prompt_path']).name for t in tasks[:8]))
        names.setWordWrap(True)
        dialog.body_layout.addWidget(names)
        selected = [None]
        def choose(policy):
            selected[0] = policy
            dialog.accept()
        for text, policy in [(tr('跳过未匹配任务'), '跳过并警告'), (tr('全部提交为文生视频'), '仍提交文生视频')]:
            button = PushButton(text)
            button.clicked.connect(lambda checked=False, p=policy: choose(p))
            dialog.body_layout.addWidget(button)
        cancel = PushButton(tr('取消返回匹配'))
        cancel.clicked.connect(dialog.reject)
        dialog.body_layout.addWidget(cancel)
        cancel.setFocus()
        try:
            dialog.exec_()
        finally:
            safe_delete_dialog(dialog)
        return selected[0]

    def start_generation(self, interactive=False):
        if self._history_maintenance_busy:
            InfoBar.info(tr('正在清理历史或缓存'), tr('清理完成后可开始生成'), parent=self, duration=4000)
            return
        if self.closing.is_set() or self._redownloading or self.task_manager.is_running:
            if interactive:
                InfoBar.info(tr('当前无法开始生成'), tr('请先结束当前队列或下载，再开始新的生成任务'), parent=self, duration=4000)
            return
        if interactive and self._interactive_scan_busy:
            InfoBar.info(tr('正在扫描匹配'), tr('请等待当前扫描完成'), parent=self, duration=3000)
            return
        block = gate_block(self.config_manager.config)
        if block:
            self.append_log('许可限制：' + block, 'warning')
            InfoBar.warning('需要激活', block, parent=self, duration=6500)
            return
        self.append_log('开始生成：检查配置并准备后台队列', 'info')
        try:
            config = runtime_config(self.config_manager)
        except Exception as error:
            self.append_log(f'无法开始：{error}', 'error')
            InfoBar.warning('尚未开始', str(error), parent=self, duration=4500)
            return
        if not interactive:
            try:
                self._scan_version += 1
                self.task_manager.start_tasks(config)
            except Exception as error:
                self.append_log(f'无法开始：{error}', 'error')
                InfoBar.warning('尚未开始', str(error), parent=self, duration=4500)
            return

        self._set_interactive_scan_busy(True)

        def scan():
            return StoryboardMatcher.from_config(config).scan_and_match(config['paths'])

        def done(matches):
            try:
                if self.closing.is_set() or self.task_manager.is_running:
                    return
                missing = [task for task in matches if not task.get('images')]
                if missing:
                    policy = self._choose_unmatched_policy(missing)
                    if policy is None:
                        self.append_log('已取消生成，请在匹配详情补充参考图', 'info')
                        return
                    config['task_strategy']['unmatched_prompt'] = policy
                self._scan_version += 1
                self.task_manager.start_tasks(config)
            except Exception as error:
                self.append_log(f'无法开始：{error}', 'error')
                InfoBar.warning('尚未开始', str(error), parent=self, duration=4500)
            finally:
                self._set_interactive_scan_busy(False)

        def failed(message):
            try:
                if not self.closing.is_set():
                    self.append_log(f'匹配扫描失败：{message}', 'error')
                    InfoBar.warning('匹配扫描失败', str(message), parent=self, duration=5000)
            finally:
                self._set_interactive_scan_busy(False)

        try:
            self.jobs.start(scan, done, failed)
        except Exception as error:
            self._set_interactive_scan_busy(False)
            self.append_log(f'无法开始匹配扫描：{error}', 'error')
            InfoBar.warning('尚未开始', str(error), parent=self, duration=4500)

    def toggle_pause(self):
        if not self.task_manager.is_running:
            InfoBar.info(tr('当前没有运行中的队列'), tr('请先开始生成任务，再使用暂停或继续'), parent=self, duration=4000)
            return
        if self.task_manager.is_paused:
            self.task_manager.resume_tasks()
        else:
            self.task_manager.pause_tasks()

    def refresh_catalog(self, *_):
        if self.task_manager.is_running:
            self._catalog_pending = True
            return
        self.params_card.refresh_catalog()
        self.scan_sources()

    def force_task_model(self, index, model):
        tasks = self.queue_panel._tasks
        if self.task_manager.is_running or not 0 <= index < len(tasks):
            InfoBar.info(tr('当前无法修改模型'), tr('请先结束队列，并选择有效任务'), parent=self, duration=4000)
            return
        if model and not usable(catalog_snapshot(self.config_manager).get(model, {})):
            InfoBar.warning(tr('模型不可用'), tr('请先同步模型或选择其他可用模型'), parent=self, duration=4500)
            return
        overrides = dict(self.config_manager.config.get('model_overrides', {}))
        path = tasks[index]['prompt_path']
        if model:
            overrides[path] = model
        else:
            overrides.pop(path, None)
        self.config_manager.update(('model_overrides',), overrides)
        self.scan_sources()

    def reset_task_models(self):
        if self.task_manager.is_running or self._interactive_scan_busy:
            InfoBar.info(tr('当前无法重置模型'), tr('请先暂停并结束当前队列或匹配扫描'), parent=self, duration=4000)
            return
        self.config_manager.update(('model_overrides',), {})
        self.scan_sources()

    def _running_changed(self, running):
        # 关闭流程会先取消后台任务；此后仍可能有排队信号到达，不能再触碰
        # 正在销毁的 Qt 控件，否则会出现 wrapped C/C++ object deleted。
        if self.closing.is_set():
            return
        worker = self.task_manager.worker
        if running and worker is not None and worker is not getattr(self, '_progress_worker', None):
            # Download progress does not publish a full queue snapshot. Listen
            # to every indexed worker update, including nonselected concurrent jobs.
            worker.indexed_progress.connect(self._row_progress)
            self._progress_worker = worker
        if running and self._started_at is None:
            self._started_at = time.monotonic()
        elif not running and self._started_at is not None:
            self._elapsed = time.monotonic()-self._started_at; self._started_at = None
        busy = running or self._redownloading or self._interactive_scan_busy or self._history_maintenance_busy
        self.queue_panel.set_busy(busy)
        for card in self.summary.cards[:3]:
            card.choose_button.setEnabled(not busy)
            card.choose_button.setToolTip('' if not busy else tr('队列、扫描或下载进行中，完成后可选择目录'))
        self.queue_panel.match_button.setEnabled(not busy)
        self.queue_panel.match_button.setToolTip('' if not busy else tr('队列、扫描或下载进行中，完成后可查看匹配详情'))
        if not running and self._catalog_pending and not self.closing.is_set():
            self._catalog_pending = False
            # Refresh controls without replacing completed rows with a new scan.
            blocker = self.params_card.blockSignals(True)
            try:
                self.params_card.refresh_catalog()
            finally:
                self.params_card.blockSignals(blocker)
        enabled = not busy and not self.closing.is_set()
        self.start_button.setEnabled(enabled)
        self.start_button.setToolTip('' if enabled else tr('队列、匹配扫描或下载进行中，完成后可开始生成'))
        self.pause_button.setEnabled(running)
        self.cancel_button.setEnabled(running)
        self.pause_button.setToolTip('' if running else tr('当前没有运行中的队列可暂停或继续'))
        self.cancel_button.setToolTip('' if running else tr('当前没有运行中的队列可取消'))
        self.current_task.set_action_state(running=running, redownloading=self._redownloading,
                                            closing=self.closing.is_set())
        monitor_skip_enabled = bool(running and self.task_monitor.task_info.get('status') in ACTIVE)
        self.task_monitor.skip_button.setEnabled(monitor_skip_enabled)
        self.task_monitor.skip_button.setToolTip(
            '' if monitor_skip_enabled else
            tr('只有运行中的活动任务可以跳过'))
        monitor_resolve_enabled = bool(not busy and self.task_monitor.task_info.get('status') == 'submission_unknown')
        self.task_monitor.resolve_button.setEnabled(monitor_resolve_enabled)
        self.task_monitor.resolve_button.setToolTip(
            tr('处理该条提交待确认记录') if monitor_resolve_enabled else
            tr('请先暂停并结束当前队列或下载') if self.task_monitor.task_info.get('status') == 'submission_unknown' else
            tr('当前没有待确认提交'))
        self.params_card.set_busy(busy)
        self.data_source.set_busy(busy)
        self.directory_bar.set_busy(busy)
        self.queue_panel.set_models_editable(not busy)
        self._update_summary()

    def _row_progress(self, index, value, elapsed, eta):
        if self.closing.is_set() or not 0 <= index < len(self.queue_panel.rows):
            return
        row = self.queue_panel.rows[index]
        row.task.update(progress=value, elapsed=elapsed, eta=eta)
        self.queue_panel._tasks[index].update(progress=value, elapsed=elapsed, eta=eta)
        row.progress.setValue(max(0, min(100, int(value))))
        row.percentage.setText(f'{value:.0f}%')
        row.timing.setText(self._format_timing(elapsed, eta))

    @staticmethod
    def _format_timing(elapsed, eta):
        def clock(seconds):
            seconds = max(0, int(seconds))
            return f'{seconds//60:02d}:{seconds%60:02d}'
        if eta is None or eta < 0:
            return clock(elapsed)
        return f'{clock(elapsed)} / {clock(eta)}'

    def _current_changed(self, index, task):
        if self.closing.is_set():
            return
        self.current_task.update_task(index, task)
        self.current_task.set_action_state(running=self.task_manager.is_running,
                                            redownloading=self._redownloading,
                                            closing=self.closing.is_set())
        self.task_monitor.update_task(index, task)
        monitor_skip_enabled = bool(self.task_manager.is_running and task.get('status') in ACTIVE)
        self.task_monitor.skip_button.setEnabled(monitor_skip_enabled)
        self.task_monitor.skip_button.setToolTip(
            '' if monitor_skip_enabled else tr('只有运行中的活动任务可以跳过'))
        monitor_resolve_enabled = bool(not self.task_manager.is_running and not self._redownloading and
                                       task.get('status') == 'submission_unknown')
        self.task_monitor.resolve_button.setVisible(task.get('status') == 'submission_unknown')
        self.task_monitor.resolve_button.setEnabled(monitor_resolve_enabled)
        self.task_monitor.resolve_button.setToolTip(
            tr('处理该条提交待确认记录') if monitor_resolve_enabled else
            tr('请先暂停并结束当前队列或下载'))
        self.queue_panel.select_task(index)
        product = task.get('product') or '未分组'
        task_index = task.get('product_task_index', index + 1)
        task_total = task.get('product_task_total', len(self.task_manager.tasks) or 1)
        product_index = task.get('product_index', 1)
        product_total = task.get('product_total', 1)
        self._product_progress_state = (product, task_index, task_total, product_index, product_total)
        self._render_product_progress()

    def _render_product_progress(self):
        state = self._product_progress_state
        if not state:
            self.product_progress_label.setText(tr('当前：—，总进度：产品 0/0'))
            return
        product, task_index, task_total, product_index, product_total = state
        self.product_progress_label.setText(
            tr('当前：{product} ({index}/{total})，总进度：产品 {pi}/{pt}').format(
                product=product, index=task_index, total=task_total, pi=product_index, pt=product_total))

    def _tasks_updated(self, tasks):
        if self.closing.is_set():
            return
        config = self.config_manager.config
        catalog = catalog_snapshot(self.config_manager)
        self.queue_panel.set_model_catalog(catalog, config['workspace']['model'])
        displayed = []
        for task in tasks:
            view = dict(task)
            model = task.get('model') or task.get('requested_model') or config['workspace']['model']
            view['_display_image_count'] = len(submission_images(task, model, catalog))
            view['_display_parameters'] = task.get('effective_parameters') or parameters_for_model(
                model, config['workspace'], config['model_pool'].get('enabled') or task.get('model_source') in {'auto', 'manual', 'fallback'},
                len(task.get('images', [])), catalog)
            displayed.append(view)
        self.queue_panel.update_tasks(displayed)
        self.current_task.update_counts(sum(t.get('status') in ACTIVE for t in tasks),
                                        sum(t.get('status', 'waiting') == 'waiting' for t in tasks))
        self.task_monitor.update_counts(sum(t.get('status') in ACTIVE for t in tasks),
                                        sum(t.get('status', 'waiting') == 'waiting' for t in tasks))
        total = len(tasks)
        self.product_progress.setRange(0, max(1, total))
        self.product_progress.setValue(sum(task.get('status') in TERMINAL for task in tasks))
        if not tasks:
            self._product_progress_state = None
            self._render_product_progress()
            self.task_monitor.show_idle()
        self._update_recovery_bar(tasks)
        self._update_summary()

    def _publish_history(self, history):
        self._history_cache = list(history)
        self.history_changed.emit(self._history_cache)
        self.recent_panel.update_history(self._history_cache)
        self._update_summary()

    def _merge_history_record(self, record):
        history = list(self._history_cache)
        local_id = record.get('local_id')
        for index, existing in enumerate(history):
            if existing.get('local_id') == local_id:
                history[index] = copy.deepcopy(record)
                break
        else:
            history.append(copy.deepcopy(record))
        return history

    def _drain_history_writes(self):
        if self._history_write_busy or self._history_maintenance_busy or not self._history_pending:
            return
        batch = self._history_pending
        self._history_pending = []
        self._history_write_busy = True

        def write_batch():
            for record in batch:
                self.config_manager.history_upsert(record)
            return self.config_manager.history_records()

        def done(history):
            self._history_write_busy = False
            if not self.closing.is_set():
                self._publish_history(history)
                self.refresh_metrics()
            self._drain_history_writes()

        def failed(message):
            self._history_write_busy = False
            self._history_pending[0:0] = batch
            self.append_log(f'历史记录写入失败：{message}', 'error')

        try:
            self.history_jobs.start(write_batch, done, failed)
        except Exception as error:
            self._history_write_busy = False
            self._history_pending[0:0] = batch
            self.append_log(f'历史记录后台任务无法启动：{error}', 'error')

    def _record(self, record):
        self._publish_history(self._merge_history_record(record))
        self._history_pending.append(copy.deepcopy(record))
        self._drain_history_writes()
        self.refresh_metrics()
        if record['status'] == 'completed' and self.config_manager.config['task_strategy']['open_folder_after_download'] and not self.closing.is_set():
            open_local(record['result_path'], self.append_log, folder=True)

    def _set_history_maintenance_busy(self, busy):
        self._history_maintenance_busy = bool(busy)
        history_page = getattr(self.window(), 'history_page', None)
        if history_page is not None:
            history_page.set_maintenance_busy(busy)
        self._running_changed(self.task_manager.is_running)
        self._update_recovery_bar()

    def _maintenance_allowed(self):
        if (self.closing.is_set() or self.task_manager.is_running or self._redownloading or
                self._interactive_scan_busy or self._history_maintenance_busy or
                self._active_recovery_dialog is not None or self._recovery_open_pending):
            InfoBar.info(tr('当前无法清理'), tr('请先结束当前队列、扫描、下载或核对，再清理历史与缓存'),
                         parent=self, duration=5000)
            return False
        return True

    def _run_history_maintenance(self, operation, done):
        self._set_history_maintenance_busy(True)

        def start():
            if self.closing.is_set():
                self._set_history_maintenance_busy(False)
                return
            batch = self._history_pending
            self._history_pending = []
            persisted = []

            def work():
                store = self.config_manager.history_store()
                if batch:
                    store.upsert_many(batch)
                persisted.append(True)
                return operation(store)

            def finish(result):
                try:
                    if not self.closing.is_set():
                        done(result)
                finally:
                    self._set_history_maintenance_busy(False)
                    self._drain_history_writes()

            def failed(message):
                try:
                    if not persisted:
                        self._history_pending[0:0] = batch
                    if not self.closing.is_set():
                        self.append_log(tr('历史/缓存清理未完成：') + message, 'error')
                        InfoBar.error(tr('清理未完成'), message, parent=self, duration=6500)
                finally:
                    self._set_history_maintenance_busy(False)
                    self._drain_history_writes()

            try:
                self.history_jobs.start(work, finish, failed)
            except Exception as error:
                failed(str(error))

        if self.history_jobs.busy:
            def when_idle():
                self.history_jobs.idle.disconnect(when_idle)
                start()
            self.history_jobs.idle.connect(when_idle)
        else:
            start()

    def delete_history_records(self, records, delete_files):
        if not self._maintenance_allowed():
            return
        selected = {record.get('local_id'): copy.deepcopy(record) for record in records or [] if record.get('local_id')}
        if not selected:
            InfoBar.info(tr('未选择记录'), tr('请选择具有本地记录编号的历史记录'), parent=self, duration=4000)
            return
        live = {task.get('local_id'): task for task in self.task_manager.tasks}
        for key, record in selected.items():
            current = live.get(key, record)
            if record.get('status') not in DELETABLE_STATUSES or current.get('status') not in DELETABLE_STATUSES:
                InfoBar.warning(tr('不能删除运行态记录'), tr('请先结束/暂停并结束队列，运行或排队中的记录不会删除'),
                                parent=self, duration=5500)
                return
        config = runtime_config(self.config_manager)
        output_root = config['paths'].get('output')

        def remove(store, requested, permanent=False):
            saved = {record['local_id']: record for record in store.records()}
            removed = []
            deferred = []
            errors = []
            messages = []
            freed = 0
            ledger = None
            for key, original in requested.items():
                if self.closing.is_set():
                    break
                record = saved.get(key, original)
                try:
                    if record.get('status') not in DELETABLE_STATUSES:
                        raise ValueError(tr('记录仍在运行或排队，未删除'))
                    path = output_file(record, output_root) if delete_files else None
                    if path is not None and any(other.get('local_id') not in requested and
                                               other.get('result_path') and
                                               Path(other['result_path']).resolve() == path.resolve()
                                               for other in saved.values()):
                        raise ValueError(tr('输出文件还被未选择的历史记录引用，未删除'))
                    if record.get('status') == 'submission_unknown':
                        ledger = ledger or SubmissionLedger(ledger_path(config))
                        record = self._discard_submission(ledger, account_scope(config), record)
                        store.upsert(record)
                        messages.append(tr('删除待确认记录前已作废：') + str(key))
                    if path is not None and path.is_file():
                        size = path.stat().st_size
                        if permanent:
                            path.unlink()
                        else:
                            try:
                                recycle_file(path)
                            except OSError as error:
                                if path.exists():
                                    deferred.append(record)
                                    messages.append(tr('回收站不可用，文件未永久删除：') + str(error))
                                    continue
                        freed += size
                        remove_empty_product_folders(path, output_root)
                    removed.append(key)
                except Exception as error:
                    errors.append(f'{key}：{error}')
            count = store.delete_many(removed)
            history = []
            for record in store.records():
                updated = dict(record)
                if delete_files and updated.get('result_path'):
                    try:
                        updated['size_bytes'] = Path(updated['result_path']).stat().st_size
                    except OSError:
                        updated['size_bytes'] = 0
                history.append(updated)
            return dict(count=count, ids=removed, freed_bytes=freed, deferred=deferred, errors=errors,
                        messages=messages, history=history)

        def done(result):
            self._refresh_after_cleanup(result['history'], result['ids'])
            for message in result['messages']:
                self.append_log(message, 'info')
            for message in result['errors']:
                self.append_log(tr('未删除：') + message, 'warning')
            message = tr('已删除 {count} 条历史，移除输出文件 {size:.2f} MB').format(
                count=result['count'], size=result['freed_bytes'] / 1048576)
            if delete_files:
                message += tr('（回收站文件仍占用磁盘，清空回收站后释放）')
            self.append_log(message, 'info')
            InfoBar.info(tr('历史清理完成'), message, parent=self, duration=6500)
            if result['errors']:
                InfoBar.warning(tr('部分记录未删除'), '\n'.join(result['errors'][:5]), parent=self, duration=8000)
            if result['deferred']:
                dialog = PermanentDeleteDialog(len(result['deferred']), self.window())
                try:
                    accepted = dialog.exec()
                finally:
                    safe_delete_dialog(dialog)
                if accepted and not self.closing.is_set():
                    retry = {record['local_id']: record for record in result['deferred']}
                    QTimer.singleShot(0, lambda: self._run_history_maintenance(
                        lambda store: remove(store, retry, True), done))

        self._run_history_maintenance(lambda store: remove(store, selected), done)

    def _refresh_after_cleanup(self, history, removed_ids=()):
        removed = set(removed_ids)
        current_id = (self.task_manager.tasks[self.task_manager.current_index].get('local_id')
                      if 0 <= self.task_manager.current_index < len(self.task_manager.tasks) else None)
        saved = {record.get('local_id'): record for record in history}
        self.task_manager.tasks = [copy.deepcopy(saved.get(task.get('local_id'), task))
                                   for task in self.task_manager.tasks if task.get('local_id') not in removed]
        self.task_manager.current_index = next((index for index, task in enumerate(self.task_manager.tasks)
                                                if task.get('local_id') == current_id),
                                               0 if self.task_manager.tasks else -1)
        self._publish_history(history)
        self._tasks_updated(self.task_manager.tasks)
        if self.task_manager.tasks:
            index = self.task_manager.current_index
            self._current_changed(index, self.task_manager.tasks[index])
        else:
            self.current_task.task_info = {}
            self.current_task.resolve_button.hide()
            self.task_monitor.show_idle()
        self._update_recovery_bar()
        self.refresh_metrics()

    def clean_cache_now(self):
        if not self._maintenance_allowed():
            return
        paths = dict(self.config_manager.config['paths'])

        def clean(store):
            messages = []
            report = cleanup_local_cache(paths, lambda text, level='info': messages.append((text, level)))
            report.update(history=store.records(), messages=messages)
            return report

        def done(report):
            self._refresh_after_cleanup(report['history'])
            for text, level in report['messages']:
                self.append_log(text, level)
            message = tr('已清理 {count} 个过期缓存文件，释放 {size:.2f} MB').format(
                count=report['removed'], size=report['freed_bytes'] / 1048576)
            self.append_log(message, 'info')
            InfoBar.success(tr('缓存清理完成'), message, parent=self, duration=6000)

        self._run_history_maintenance(clean, done)

    def _log_orphan_pending(self, records, config):
        path = ledger_path(config)
        scope = account_scope(config)

        def inspect():
            ledger = SimpleNamespace(path=path)
            return [str(record.get('local_id') or record.get('prompt_path') or tr('无编号记录'))
                    for record in records if is_orphan_uncertain(record, ledger, scope)]

        def done(orphan_ids):
            if orphan_ids and not self.closing.is_set():
                self.append_log(tr('孤儿待确认记录可在核对结果中勾选确认并作废：') + '、'.join(orphan_ids), 'warning')

        self.jobs.start(inspect, done, lambda message: self.append_log(tr('待确认账本检查失败：') + message, 'warning'))

    def _finished(self, success, failed):
        skipped = sum(t['status'] == 'skipped' for t in self.task_manager.tasks)
        cancelled = sum(t['status'] == 'cancelled' for t in self.task_manager.tasks)
        duplicates = sum(t['status'] == 'duplicate' for t in self.task_manager.tasks)
        uncertain = sum(t['status'] == 'submission_unknown' for t in self.task_manager.tasks)
        message = tr('成功 {success} · 失败 {failed} · 跳过 {skipped} · 取消 {cancelled} · 重复 {duplicates} · 待确认 {uncertain}').format(
            success=success, failed=failed, skipped=skipped, cancelled=cancelled, duplicates=duplicates, uncertain=uncertain)
        self.append_log(tr('队列结束：') + message, 'info')
        if not self.closing.is_set():
            InfoBar.info(tr('队列结束'), message, parent=self, duration=5000)
            if duplicates:
                InfoBar.warning(tr('防重复提交'), tr('已跳过{count}个重复任务，避免重复扣费').format(count=duplicates), parent=self, duration=6000)
            if uncertain:
                InfoBar.warning(tr('提交待确认'), tr('提交结果未确认，已阻止重新创建。请在当前任务或历史记录中处理待确认提交。'), parent=self, duration=8000)
        self._update_recovery_bar(self.task_manager.tasks)
        self._arm_watch()

    def _watch_interval(self):
        try:
            return max(0, int(self.config_manager.config['task_strategy'].get('watch_interval', 0) or 0))
        except (TypeError, ValueError):
            return 0

    def _arm_watch(self):
        """无人值守监听：队列结束后定时重扫目录，发现新任务自动开始。"""
        interval = self._watch_interval()
        if interval <= 0 or self.closing.is_set():
            self._watch_timer.stop()
            return
        self._watch_timer.start(max(5, interval) * 1000)
        self.append_log(f'无人值守监听已开启：{max(5, interval)} 秒后自动重扫目录，发现新任务将自动开始', 'info')

    def _watch_fired(self):
        if self.closing.is_set() or self._watch_interval() <= 0:
            self._watch_timer.stop()
            return
        if self.task_manager.is_running or self._redownloading or self._interactive_scan_busy:
            self._arm_watch()
            return
        self._watch_pending_scan = True
        self.append_log('无人值守监听：正在重扫目录...', 'info')
        self.scan_sources()

    def _watch_note_scan(self, tasks, from_watch):
        paths = {str(t.get('prompt_path')) for t in tasks}
        seen = self._watch_seen
        if seen is None:
            self._watch_seen = paths
            if from_watch:
                self.append_log('无人值守监听：基线已建立，等待新任务', 'info')
            self._arm_watch()
            return
        fresh = [t for t in tasks if str(t.get('prompt_path')) not in seen] if from_watch else []
        self._watch_seen = seen | paths
        if not from_watch:
            self._arm_watch()
            return
        if self._watch_interval() <= 0:
            self._watch_timer.stop()
            return
        if fresh:
            self.append_log(f'无人值守监听：发现 {len(fresh)} 个新任务，自动开始生成', 'info')
            self.start_generation()
            if not self.task_manager.is_running:
                self._arm_watch()
        else:
            self.append_log('无人值守监听：未发现新任务，继续监听', 'info')
            self._arm_watch()

    def _startup_disk_cleanup(self):
        """启动时的磁盘自检：清理过期临时文件并在空间不足时预警。"""
        if self.closing.is_set() or self.jobs.busy or self.task_manager.is_running:
            return
        paths = dict(self.config_manager.config['paths'])
        strategy = self.config_manager.config.get('task_strategy', {})
        try:
            retention = int(strategy.get('disk_cleanup_days', 7) or 7)
            min_free = float(strategy.get('disk_min_free_gb', 2) or 2)
        except (TypeError, ValueError):
            retention, min_free = 7, 2.0

        def task():
            from core.disk_guard import cleanup_disk
            records = []
            cleanup_disk(paths, lambda message, level='info': records.append((message, level)),
                         retention_days=retention, min_free_gb=min_free)
            return records

        def done(records):
            for message, level in records:
                self.append_log(message, level)

        self.jobs.start(task, done, lambda message: self.append_log('磁盘清理自检未完成：' + message, 'warning'))

    def resolve_submission(self, record):
        if self.task_manager.is_running or self._redownloading or self.closing.is_set() or self._history_maintenance_busy:
            self.append_log('请先暂停并结束当前队列，再处理待确认提交', 'warning')
            InfoBar.warning(tr('暂不能处理待确认提交'),
                            tr('请先暂停并结束当前队列，再处理待确认提交'),
                            parent=self, duration=6500)
            return
        if not self._prepare_recovery_dialog(
                lambda pending=copy.deepcopy(record): self.resolve_submission(pending)):
            return
        config = runtime_config(self.config_manager)
        pending = record.get('duplicate_record') or record
        dialog = SubmissionRecoveryDialog(self.window(), pending)
        self._recovery_open_pending = False
        self._active_recovery_dialog = dialog
        self._set_recovery_entry_busy(True)
        if pending.get('legacy_task_id'):
            hint = CaptionLabel(tr('旧记录候选ID：') + str(pending['legacy_task_id']) +
                                tr('。该ID尚未绑定当前账号；请先核对设置中的账号，并在服务商后台确认后手动填写。'))
            hint.setWordWrap(True)
            dialog.viewLayout.addWidget(hint)
        accepted = False
        action_index = 0
        confirmed_task_id = ''
        try:
            accepted = dialog.exec()
            if accepted:
                if not is_dialog_alive(dialog):
                    raise RuntimeError(tr('待确认弹窗已关闭，未保存确认结果'))
                action_index = dialog.action.currentIndex()
                confirmed_task_id = dialog.task_id.text().strip() if action_index == 1 else ''
                if action_index == 3 and not dialog.discard_confirm.isChecked():
                    raise RuntimeError(tr('作废需确认服务端未创建，以防漏单/重复扣费'))
        except RuntimeError as error:
            accepted = False
            self.append_log(str(error), 'warning')
            InfoBar.warning(tr('未保存确认结果'), tr('弹窗已失效，请重新核对；未提交任何任务'), parent=self, duration=6500)
        finally:
            self._active_recovery_dialog = None
            self._set_recovery_entry_busy(False)
            safe_delete_dialog(dialog)
        if not accepted:
            self._update_recovery_bar()
            return
        try:
            ledger = SubmissionLedger(ledger_path(config))
            if action_index == 3:
                result = self._discard_submission(ledger, account_scope(config), pending)
            else:
                result = ledger.resolve(pending.get('ledger_id'), account_scope(config),
                                        task_id=confirmed_task_id,
                                        confirmed_not_created=action_index == 2)
            self._apply_resolved_submission(result, pending)
            if confirmed_task_id:
                self.append_log('确认结果已保存；正在仅查询并下载已有 task_id，不重新创建任务', 'info')
                QTimer.singleShot(0, lambda task=copy.deepcopy(result): self.redownload(task))
            elif action_index == 2:
                self.append_log('已确认服务端未创建；仅重试当前提示词，不重新提交其他任务', 'info')
                self._resume_confirmed_submission(result)
            elif action_index == 3:
                self.append_log('已作废无效结果并移出待处理；不重试、不提交其他任务', 'info')
                InfoBar.success(tr('无效结果已作废'), tr('已移出待处理，不重试、不提交其他任务'), parent=self, duration=5000)
        except Exception as error:
            InfoBar.error('未保存确认结果', str(error), parent=self, duration=6500)
        finally:
            self._update_recovery_bar()

    def _discard_submission(self, ledger, scope, record):
        if record.get('task_id') or record.get('status') not in {'submission_unknown', 'failed'}:
            raise ValueError(tr('仅无 task_id 的待确认或创建前失败记录可作废；已创建任务请仅查询下载'))
        if is_orphan_uncertain(dict(record, status='submission_unknown'), ledger, scope):
            stored = next((row for row in ledger.records(scope) if row.get('ledger_id') == record.get('ledger_id')), None)
            if stored and (stored.get('task_id') or stored.get('ledger_state') in {'active', 'completed'}):
                raise ValueError(tr('账本中任务已创建或已有 task_id，不能作废；请仅查询下载'))
            return dict(record, status='failed', discarded=True, discard_reason='用户确认无效并作废',
                        ledger_state='discarded')
        return ledger.discard(record.get('ledger_id'), scope)

    def _apply_resolved_submission(self, result, pending=None):
        """Apply one ledger resolution to history and the live queue."""
        self._record(result)
        target_id = (pending or result).get('ledger_id')
        target_local_id = (pending or result).get('local_id')
        for index, task in enumerate(self.task_manager.tasks):
            candidate = task.get('duplicate_record') or task
            if (target_id and candidate.get('ledger_id') == target_id or
                    not target_id and target_local_id and candidate.get('local_id') == target_local_id):
                self.task_manager.tasks[index] = copy.deepcopy(result)
                self._current_changed(index, result)
        self._tasks_updated(self.task_manager.tasks)

    def resolve_submissions(self, records=None):
        """Resolve multiple unknown submissions without ever performing implicit POSTs."""
        if self.task_manager.is_running or self._redownloading or self.closing.is_set() or self._history_maintenance_busy:
            InfoBar.warning(tr('暂不能处理待确认提交'), tr('请先暂停并结束当前队列，再处理待确认提交'), parent=self, duration=6500)
            return
        pending = self._pending_records(records)
        if not pending:
            InfoBar.info(tr('没有待确认提交'), tr('当前没有需要核对的提交记录'), parent=self, duration=4000)
            return
        if not self._prepare_recovery_dialog(
                lambda requested=copy.deepcopy(records): self.resolve_submissions(requested)):
            return
        self._update_recovery_bar()
        pending = self._pending_records(records)
        config = runtime_config(self.config_manager)
        self._log_orphan_pending(pending, config)
        dialog = SubmissionRecoveryBatchDialog(pending, self.window())
        self._recovery_open_pending = False
        self._active_recovery_dialog = dialog
        self._set_recovery_entry_busy(True)
        accepted = False
        selections = []
        try:
            accepted = dialog.exec()
            if accepted:
                if not is_dialog_alive(dialog):
                    raise RuntimeError(tr('批量待确认弹窗已关闭，未保存确认结果'))
                selections = dialog.selections()
                if any(entry['action'].currentIndex() == 4 and not entry['discard_confirm'].isChecked()
                       for entry in dialog._rows):
                    raise RuntimeError(tr('作废需确认服务端未创建，以防漏单/重复扣费'))
        except RuntimeError as error:
            accepted = False
            self.append_log(str(error), 'warning')
            InfoBar.warning(tr('未保存确认结果'), tr('弹窗已失效，请重新核对；未提交任何任务'), parent=self, duration=6500)
        finally:
            self._active_recovery_dialog = None
            self._set_recovery_entry_busy(False)
            safe_delete_dialog(dialog)
        if not accepted:
            self._update_recovery_bar()
            return
        ledger = SubmissionLedger(ledger_path(config))
        redownloads = []
        prompts = []
        try:
            for record, action_index, task_id in selections:
                if action_index == 0:
                    continue
                if action_index == 3:
                    result = self._discard_submission(ledger, account_scope(config), record)
                else:
                    result = ledger.resolve(record.get('ledger_id'), account_scope(config),
                                            task_id=task_id if action_index == 1 else '',
                                            confirmed_not_created=action_index == 2)
                self._apply_resolved_submission(result, record)
                if action_index == 1:
                    redownloads.append(result)
                elif action_index == 2:
                    prompts.append(result.get('prompt_path'))
                elif action_index == 3:
                    self.append_log('已作废无效结果并移出待处理；不重试、不提交其他任务', 'info')
            self._batch_recovery_prompts = [path for path in prompts if path]
            self._redownload_queue = list(redownloads)
            if self._redownload_queue:
                self._start_next_redownload()
            elif self._batch_recovery_prompts:
                self._resume_confirmed_submissions(self._batch_recovery_prompts)
            InfoBar.success(tr('待确认结果已保存'), tr('已按选择保存作废、查询或重试；作废项不提交，保持待确认项仍阻止再次创建'), parent=self, duration=6000)
        except Exception as error:
            self._redownload_queue = []
            self._batch_recovery_prompts = []
            InfoBar.error(tr('批量保存失败'), str(error), parent=self, duration=6500)
        finally:
            self._update_recovery_bar()

    def _resume_confirmed_submission(self, record):
        prompt_path = record.get('prompt_path') if isinstance(record, dict) else record
        self._resume_confirmed_submissions([prompt_path] if prompt_path else [])

    def _resume_confirmed_submissions(self, prompt_paths):
        """Start only the explicitly released prompt after confirmation."""
        prompt_paths = [path for path in dict.fromkeys(prompt_paths or []) if path]
        if not prompt_paths:
            self.append_log('待确认记录缺少提示词路径，无法自动继续生成', 'error')
            InfoBar.warning(tr('未继续当前任务'), tr('待确认记录缺少提示词路径，无法继续生成'), parent=self, duration=5000)
            return
        config = runtime_config(self.config_manager)
        config['_only_prompt_paths'] = prompt_paths
        try:
            self.task_manager.start_tasks(config)
        except Exception as error:
            self.append_log(f'确认后无法继续当前任务：{error}', 'error')
            InfoBar.warning('未继续当前任务', str(error), parent=self, duration=6000)

    def regenerate(self, record):
        if self.task_manager.is_running or self._redownloading or self.closing.is_set() or self._history_maintenance_busy:
            InfoBar.info(tr('当前无法重新生成'), tr('请先暂停并结束当前队列或下载'), parent=self, duration=4000)
            return
        original = record.get('duplicate_record') or record
        if original.get('status') != 'completed':
            InfoBar.info(tr('无法重新生成'), tr('只有已完成任务可以重新生成'), parent=self, duration=4000)
            return
        dialog = StudioDialog(self.window(), tr('重新生成确认'))
        dialog.resize(560, 240)
        dialog.body_layout.addWidget(CaptionLabel(tr('该任务已生成过，是否重新生成？这会创建一个新的付费任务。')))
        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = PushButton(tr('不重新生成'))
        confirm = PushButton(tr('确认重新生成'))
        cancel.clicked.connect(dialog.reject)
        confirm.clicked.connect(dialog.accept)
        footer.addWidget(cancel)
        footer.addWidget(confirm)
        dialog.body_layout.addLayout(footer)
        cancel.setFocus()
        try:
            accepted = dialog.exec_()
        finally:
            safe_delete_dialog(dialog)
        if not accepted:
            return
        config = runtime_config(self.config_manager)
        config['_rerun_signatures'] = [original['signature']]
        config['_only_prompt_paths'] = [original['prompt_path']]
        config['workspace'].update(original.get('effective_parameters', {}))
        config['workspace']['model'] = original['model']
        config['prompt_detection']['enabled'] = True
        config['model_overrides'][original['prompt_path']] = original['model']
        try:
            self.task_manager.start_tasks(config)
        except Exception as error:
            InfoBar.warning('未开始重新生成', str(error), parent=self, duration=6000)

    def redownload(self, record, _on_complete=None):
        if self.task_manager.is_running or self._redownloading or self.closing.is_set() or self._history_maintenance_busy:
            self.append_log('请等待当前队列或下载结束后再重新下载', 'warning')
            InfoBar.info(tr('当前无法重新下载'), tr('请等待当前队列或下载结束后再重新下载'), parent=self, duration=4500)
            return
        if not record.get('task_id'):
            self.append_log('此记录没有远端 task_id，无法重新下载', 'warning')
            InfoBar.warning(tr('无法重新下载'), tr('此记录没有远端 task_id，不能创建新任务'), parent=self, duration=4500)
            return
        config = runtime_config(self.config_manager)
        task = copy.deepcopy(record)
        if task.get('api_scope') != account_scope(config):
            message = ('此旧记录尚未确认账号归属，请先开始队列建立待确认保护，再通过“确认提交结果”核对当前账号和任务ID'
                       if not task.get('api_scope') else
                       '此任务属于其他 API 账号，请先在设置中切回原账号及对应密钥')
            self.append_log(message, 'warning')
            InfoBar.warning('请先核对任务账号', message, parent=self, duration=6500)
            return
        if task.get('api_base_url', config['api']['base_url']).strip().rstrip('/') != config['api']['base_url'].strip().rstrip('/'):
            self.append_log('此任务来自其他 API 地址，请先在设置中切回原接口及对应密钥：' + task['api_base_url'], 'warning')
            InfoBar.warning(tr('请先核对任务接口'), tr('该任务来自其他 API 地址，已停止下载且不会重新提交'), parent=self, duration=6500)
            return
        self._redownloading = True
        self._running_changed(False)
        def download():
            client = ApiClient(config['api']['base_url'], config['api']['api_key'], log=self.jobs.log_message.emit)
            def check():
                if self.closing.is_set():
                    raise Cancelled('窗口正在关闭，停止下载')
            downloader = VideoDownloader(config['download_settings']['overwrite_existing'], check, log=self.jobs.log_message.emit)
            try:
                check()
                self.jobs.log_message.emit(f"沿用已有task_id={task['task_id']}继续轮询，不重复创建", 'info')
                frozen = task.get('submission_model')
                catalog = {task['model']: frozen} if isinstance(frozen, dict) else config.get('_model_catalog')
                deadline = time.monotonic() + float(config['workspace'].get('poll_timeout', 3600))
                while True:
                    check()
                    result = client.query_task(task['task_id'], task['model'], catalog)
                    if result['status'] == 'completed' and result['result_url']:
                        break
                    if result['status'] == 'failed' or time.monotonic() >= deadline:
                        raise ValueError(f"远端状态 {result['status']}；保留 task_id")
                    self.jobs.log_message.emit(f"继续轮询：{task['task_id']}，状态={result['status']}", 'info')
                    self.closing.wait(max(.01, float(config['workspace']['poll_interval'])))
                folder = task.get('output_dir') or config['paths']['output']
                if not folder:
                    raise ValueError('请先选择视频保存目录')
                index = task.get('product_task_index') or task.get('sequence') or next((i+1 for i, row in enumerate(self._history_cache) if row.get('local_id') == task.get('local_id')), 1)
                filename = task.get('filename') or build_filename(config['download_settings']['naming_rule'], task, index)
                task['result_path'] = downloader.download_video(result['result_url'], folder, filename,
                                                               generation_key=(task['api_scope'], task['task_id']))
                task.update(status='completed', result_url=result['result_url'], error='', finished_at=stamp(),
                            size_bytes=Path(task['result_path']).stat().st_size, filename=filename, output_dir=str(Path(folder).resolve()))
                if task.get('ledger_id'):
                    SubmissionLedger(ledger_path(config)).save(task, 'completed')
                return task
            finally:
                client.close(); downloader.close()
        def reset():
            self._redownloading = False
            self._running_changed(False)
        def done(result):
            self._record(result)
            for index, row in enumerate(self.task_manager.tasks):
                if row.get('local_id') == result['local_id']:
                    self.task_manager.tasks[index] = result
                    self._current_changed(index, result)
            self.queue_panel.update_tasks(self.task_manager.tasks)
            reset()
            if _on_complete:
                _on_complete(True, result)
        def failed(message):
            self.append_log(f'重新下载失败：{message}', 'error')
            reset()
            if _on_complete:
                _on_complete(False, message)
        self.jobs.start(download, done, failed)
        return True

    def _start_next_redownload(self):
        if self.closing.is_set():
            self._redownload_queue = []
            self._batch_recovery_prompts = []
            return
        if not self._redownload_queue:
            prompts = self._batch_recovery_prompts
            self._batch_recovery_prompts = []
            if prompts:
                self._resume_confirmed_submissions(prompts)
            return
        task = self._redownload_queue.pop(0)
        if not self.redownload(task, self._batch_redownload_finished):
            self._redownload_queue = []
            self._batch_recovery_prompts = []
            InfoBar.error(tr('批量下载已停止'), tr('其中一条任务无法开始下载，其他任务未自动重试'), parent=self, duration=6500)

    def _batch_redownload_finished(self, success, detail):
        if not success:
            self._redownload_queue = []
            self._batch_recovery_prompts = []
            InfoBar.warning(tr('批量下载未完成'), str(detail), parent=self, duration=6500)
            return
        QTimer.singleShot(0, self._start_next_redownload)

    def shutdown(self):
        self.closing.set()
        self.stats_timer.stop(); self.metrics_timer.stop()
        self._watch_timer.stop()
        self._close_child_dialogs()
        self.jobs.request_stop()
        self.history_jobs.request_stop()
        self.log_drawer.jobs.request_stop()
        self._scan_version += 1
        self.task_manager.cancel_all()
        self._running_changed(self.task_manager.is_running)
        self._drain_history_writes()

    def _close_child_dialogs(self):
        """Close every workspace dialog before the main window starts exiting."""
        dialogs = [getattr(self, 'controls_dialog', None),
                   getattr(self, 'image_preview', None),
                   getattr(self, '_active_recovery_dialog', None),
                   getattr(getattr(self, 'data_source', None), 'active_match_dialog', None)]
        try:
            from PyQt5.QtWidgets import QApplication, QDialog
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, QDialog) and widget is not self.window() and widget not in dialogs:
                    dialogs.append(widget)
        except Exception:
            pass
        for dialog in dialogs:
            if dialog is None:
                continue
            try:
                if hasattr(dialog, 'done'):
                    dialog.done(0)
                else:
                    dialog.close()
            except RuntimeError:
                continue
            try:
                dialog.close()
                safe_delete_dialog(dialog)
            except RuntimeError:
                pass
        self._active_recovery_dialog = None
