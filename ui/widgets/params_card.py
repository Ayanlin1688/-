"""Generation parameter card with collapsible advanced section."""

from PyQt5.QtCore import pyqtSignal, QPropertyAnimation, QEasingCurve, QSignalBlocker, QTimer, QAbstractAnimation
from PyQt5.QtWidgets import QVBoxLayout, QWidget, QSizePolicy
from qfluentwidgets import FluentIcon as FIF, PushButton

from ..components.custom_widgets import CaptionLabel, ComboBox, LineEdit, SpinBox, StrongBodyLabel, SwitchButton, make_card
from ..components.model_options import apply_model_options
from ..components.model_selector import ModelComboBox, catalog_snapshot
from core.model_parameters import MODELS, H3, h3_size, model_options
from core.i18n import tr
from ..tokens import MOTION, px
from ..motion import reduced_motion
from ..responsive import WrapLayout


class ParamsCard(QWidget):
    values_changed = pyqtSignal(str, object)
    parameters_adjusted = pyqtSignal(str, str)

    def __init__(self, config_manager, parent=None) -> None:
        super().__init__(parent)
        self.config_manager = config_manager
        self.advanced_expanded = True
        card = make_card()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(card)
        root = QVBoxLayout(card)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(8)
        title_row = WrapLayout()
        self.heading = StrongBodyLabel(tr("生成参数"))
        title_row.addWidget(self.heading)
        title_row.addStretch(1)
        self.expand_button = PushButton(FIF.UP, tr("高级参数"))
        self.expand_button.clicked.connect(self.toggle_advanced)
        title_row.addWidget(self.expand_button)
        root.addLayout(title_row)

        workspace = config_manager.config["workspace"]
        grid = WrapLayout(spacing=16); grid.setContentsMargins(0, 6, 0, 0)
        self.model = ModelComboBox(); self.model.set_models(catalog_snapshot(config_manager), workspace['model'])
        self.ratio = ComboBox(); self.ratio.addItems(["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "2:3", "3:2"]); self.ratio.setCurrentText(workspace["aspect_ratio"])
        self.resolution = ComboBox(); self.resolution.addItems(["480p", "720p", "768p", "1080p", "2K", "4K"]); self.resolution.setCurrentText(workspace["resolution"])
        self.duration = SpinBox(); self.duration.setRange(1, 30); self.duration.setValue(workspace["duration"])
        self._field_captions = []
        fields = [("模型", self.model), ("比例", self.ratio), ("分辨率", self.resolution), ("时长（秒）", self.duration)]
        for key, control in fields:
            control.setMinimumWidth(150)
            control.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            if not isinstance(control, SwitchButton):
                # U7-c 数据行高 38（参数行控件，改前 32）
                control.setFixedHeight(px(38))
            field = QWidget(); field.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            field_layout = QVBoxLayout(field); field_layout.setContentsMargins(0, 0, 0, 0); field_layout.setSpacing(6)
            caption = CaptionLabel(tr(key))
            field_layout.addWidget(caption); field_layout.addWidget(control)
            self._field_captions.append((caption, key))
            grid.addWidget(field)
        root.addLayout(grid)
        self.size_hint = CaptionLabel('')
        self.size_hint.setWordWrap(True)
        root.addWidget(self.size_hint)
        self.pool_hint = CaptionLabel('')
        self.pool_hint.setWordWrap(True)
        root.addWidget(self.pool_hint)
        self.refresh_pool_hint()

        self.advanced = QWidget()
        advanced_root = QVBoxLayout(self.advanced); advanced_root.setContentsMargins(0, 10, 0, 0)
        advanced_form = WrapLayout(spacing=16); advanced_root.addLayout(advanced_form)
        self.audio = SwitchButton(); self.audio.setChecked(workspace["generate_audio"])
        self.poll = SpinBox(); self.poll.setRange(3, 60); self.poll.setValue(workspace["poll_interval"])
        self.retries = SpinBox(); self.retries.setRange(0, 20); self.retries.setValue(workspace["max_retries"])
        self.threshold = SpinBox(); self.threshold.setRange(1, 100); self.threshold.setValue(workspace["skip_threshold"])
        self.seed = LineEdit(); self.seed.setText(workspace["seed"]); self.seed.setPlaceholderText(tr("留空则随机"))
        # U7-c 数据行高 38（随机种子输入行，与其余参数行同口径）
        self.seed.setFixedHeight(px(38))
        self._advanced_captions = []
        advanced_fields = [("生成音频", self.audio), ("轮询间隔（秒）", self.poll), ("最大重试次数", self.retries), ("模型连续失败阈值", self.threshold)]
        for key, control in advanced_fields:
            control.setMinimumWidth(150)
            control.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            if not isinstance(control, SwitchButton):
                # U7-c 数据行高 38（参数行控件，改前 32）
                control.setFixedHeight(px(38))
            field = QWidget(); field.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            field_layout = QVBoxLayout(field); field_layout.setContentsMargins(0, 0, 0, 0); field_layout.setSpacing(6)
            caption = CaptionLabel(tr(key))
            field_layout.addWidget(caption); field_layout.addWidget(control)
            self._advanced_captions.append((caption, key))
            advanced_form.addWidget(field)
        self.seed_caption = CaptionLabel(tr("随机种子"))
        advanced_root.addWidget(self.seed_caption)
        advanced_root.addWidget(self.seed)
        root.addWidget(self.advanced)
        self._advanced_height = max(1, self.advanced.sizeHint().height())
        self._advanced_animation = QPropertyAnimation(self.advanced, b"maximumHeight", self)
        self._advanced_animation.setDuration(MOTION['base'])
        self._advanced_animation.setEasingCurve(QEasingCurve.OutCubic)
        self._advanced_animation.finished.connect(self._finish_toggle)
        controls = {"model": self.model, "aspect_ratio": self.ratio, "resolution": self.resolution, "duration": self.duration, "generate_audio": self.audio, "poll_interval": self.poll, "max_retries": self.retries, "skip_threshold": self.threshold, "seed": self.seed}
        self._interactive_controls = [self.expand_button, *controls.values()]
        self._normal_tooltips = {control: control.toolTip() for control in self._interactive_controls}
        for key, control in controls.items():
            if hasattr(control, "currentTextChanged"):
                control.currentTextChanged.connect(lambda value, k=key: self._save(k, value))
            elif hasattr(control, "valueChanged"):
                control.valueChanged.connect(lambda value, k=key: self._save(k, value))
            elif hasattr(control, "textChanged"):
                control.textChanged.connect(lambda value, k=key: self._save(k, value))
            elif hasattr(control, "checkedChanged"):
                control.checkedChanged.connect(lambda value, k=key: self._save(k, value))
            elif hasattr(control, "stateChanged"):
                control.stateChanged.connect(lambda value, k=key: self._save(k, bool(value)))
        self._refresh_model_options()
        self.refresh_task_settings()

    def set_busy(self, busy):
        self._busy = bool(busy)
        busy = bool(busy)
        reason = tr('队列、匹配扫描或下载进行中，完成后可编辑生成参数')
        self.setEnabled(not busy)
        for control in self._interactive_controls:
            control.setToolTip(reason if busy else self._normal_tooltips.get(control, ''))

    def refresh_task_settings(self):
        for widget, key in ((self.retries, 'max_retries'), (self.threshold, 'failure_skip_threshold')):
            blocker = QSignalBlocker(widget)
            widget.setValue(self.config_manager.config['task_strategy'][key])
            del blocker

    def refresh_pool_hint(self, *_):
        pool = self.config_manager.config['model_pool']
        self.pool_hint.setText(f"{tr('已启用模型池')} · {tr(pool['strategy'])}；" + tr('实际模型见当前任务，参数按模型适配') if pool.get('enabled') else '')
        self.pool_hint.setVisible(bool(pool.get('enabled')))

    def _save(self, key: str, value) -> None:
        self.config_manager.update(("workspace", key), value)
        self.values_changed.emit(key, value)
        if key in ('model', 'aspect_ratio', 'resolution', 'duration'):
            self._refresh_model_options()

    def _refresh_model_options(self):
        model = self.model.currentText()
        catalog = catalog_snapshot(self.config_manager)
        workspace = self.config_manager.config['workspace']
        before = {key: workspace[key] for key in ('aspect_ratio', 'resolution', 'duration')}
        blocked = [QSignalBlocker(self.ratio), QSignalBlocker(self.resolution), QSignalBlocker(self.duration)]
        apply_model_options(model, self.ratio, self.resolution, self.duration, self.audio, self.seed, catalog)
        self._select_saved(self.ratio, before['aspect_ratio'])
        self._select_saved(self.resolution, before['resolution'])
        saved_duration = before['duration']
        allowed_durations = model_options(model, catalog).get('durations') or ()
        if type(saved_duration) is int and saved_duration in allowed_durations:
            self.duration.setValue(saved_duration)
        del blocked
        values = dict(aspect_ratio=self.ratio.currentText(), resolution=self.resolution.currentText(), duration=self.duration.value())
        changes = []
        labels = {'aspect_ratio': tr('比例'), 'resolution': tr('分辨率'), 'duration': tr('时长')}
        for key, value in values.items():
            if value != before[key]:
                self.config_manager.update(('workspace', key), value)
                self.values_changed.emit(key, value)
                changes.append(f'{labels[key]} {before[key]} → {value}')
        if model == H3:
            hint = f"{tr('输出尺寸')}：{h3_size(values['aspect_ratio'], values['resolution'])} · {values['aspect_ratio']}"
        elif model == 'grok-imagine-1.5-video':
            hint = tr('多张参考图请选择 480p 或 720p')
        else:
            options = model_options(model, catalog)
            durations = options['durations'] or []
            hint = (f"{tr('支持时长')}：" + ' / '.join(map(str, durations)) + f" {tr('秒')}" if len(durations) <= 3 and durations
                    else f"{tr('支持时长')}：{min(durations)}–{max(durations)} {tr('秒')}" if durations else tr('提交协议尚未确认'))
        if changes:
            message = f'{model}' + tr('已调整不支持的选项：') + '；'.join(changes)
            self.parameters_adjusted.emit(message, 'warning')
            hint += '\n' + '；'.join(changes)
        self.size_hint.setText(hint)

    def refresh_catalog(self, *_):
        self.model.set_models(catalog_snapshot(self.config_manager), self.config_manager.config['workspace']['model'])
        selected = self.model.currentText()
        if selected and selected != self.config_manager.config['workspace']['model']:
            self.config_manager.update(('workspace', 'model'), selected)
            self.values_changed.emit('model', selected)
        self._refresh_model_options()

    def apply_saved_workspace(self):
        if getattr(self, '_applying_saved', False):
            return
        self._applying_saved = True
        try:
            workspace = self.config_manager.config['workspace']
            blocked = [QSignalBlocker(self.model), QSignalBlocker(self.ratio), QSignalBlocker(self.resolution),
                       QSignalBlocker(self.duration), QSignalBlocker(self.poll), QSignalBlocker(self.audio), QSignalBlocker(self.seed)]
            self.model.set_models(catalog_snapshot(self.config_manager), workspace.get('model', ''))
            apply_model_options(self.model.currentText(), self.ratio, self.resolution, self.duration, self.audio, self.seed, catalog_snapshot(self.config_manager))
            self._select_saved(self.ratio, workspace.get('aspect_ratio', ''))
            self._select_saved(self.resolution, workspace.get('resolution', ''))
            duration = int(workspace.get('duration') or self.duration.value())
            if self.duration.minimum() <= duration <= self.duration.maximum():
                self.duration.setValue(duration)
            self.poll.setValue(int(workspace.get('poll_interval') or 5))
            del blocked
            self._refresh_model_options()
        finally:
            self._applying_saved = False

    def retranslate_ui(self):
        """语言切换后重建参数卡文案；已保存的参数值与模型选择保持不变。"""
        try:
            self.heading.setText(tr("生成参数"))
            self.expand_button.setText(tr("高级参数"))
            for caption, key in self._field_captions:
                caption.setText(tr(key))
            for caption, key in self._advanced_captions:
                caption.setText(tr(key))
            self.seed_caption.setText(tr("随机种子"))
            self.seed.setPlaceholderText(tr("留空则随机"))
            for control in (self.model,):
                callback = getattr(control, 'retranslate_ui', None)
                if callable(callback):
                    try:
                        callback()
                    except Exception:
                        pass
            self.refresh_pool_hint()
            self._refresh_model_options()
            self.set_busy(getattr(self, '_busy', False))
        except RuntimeError:
            pass

    def _select_saved(self, control, value):
        text = str(value or '')
        choices = [control.itemText(index) for index in range(control.count())]
        if text in choices:
            control.setCurrentText(text)
    def toggle_advanced(self) -> None:
        self._advanced_animation.stop()
        self._toggle_generation = getattr(self, '_toggle_generation', 0) + 1
        generation = self._toggle_generation
        self.advanced_expanded = not self.advanced_expanded
        if self.advanced_expanded:
            self.advanced.setVisible(True)
            self.advanced.setMaximumHeight(0)
            target = max(self._advanced_height, self.advanced.layout().totalHeightForWidth(self.advanced.width()))
            start = 0
        else:
            start = self.advanced.height()
            target = 0
        self._advanced_animation.setStartValue(start)
        self._advanced_animation.setEndValue(target)
        self._advanced_animation.setDuration(0 if reduced_motion() else MOTION['base'])
        self._advanced_animation.start()
        # 事件循环繁忙时动画可能无法在预期时间内收尾；到点强制落定状态，
        # 保证折叠/展开的最终可见性始终确定（正常运行路径不受影响）。
        QTimer.singleShot(self._advanced_animation.duration() + 20,
                          lambda gen=generation: self._finalize_toggle(gen))
        self.expand_button.setIcon(FIF.UP if self.advanced_expanded else FIF.DOWN)

    def _finalize_toggle(self, generation=None):
        try:
            if generation is not None and generation != getattr(self, '_toggle_generation', 0):
                return
            if self._advanced_animation.state() == QAbstractAnimation.Running:
                self._advanced_animation.stop()
            self._finish_toggle()
        except RuntimeError:
            pass

    def _finish_toggle(self):
        self.advanced.setVisible(self.advanced_expanded)
        if self.advanced_expanded:
            self.advanced.setMaximumHeight(16777215)
