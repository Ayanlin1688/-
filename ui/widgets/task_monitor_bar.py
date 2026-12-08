"""常驻任务监看带：把「正在跑什么、跑到哪、还有多久」提升到主界面第一屏。

数据由工作台喂入（与弹窗内 CurrentTaskCard 同源）：update_task / update_progress /
update_counts；空闲态用 show_idle()。完整详情仍在「生成参数与任务详情」弹窗。
配色统一取自 materials.MONITOR（颜色单一来源）。
"""
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QSizePolicy

from qfluentwidgets import FluentIcon as FIF

from core.i18n import tr
from core.task_manager import STATUS_TEXT, ACTIVE
from ..components.custom_widgets import ProgressBar, PushButton
from ..materials import MONITOR, register_theme_callback, is_light
from ..tokens import px
from .workspace_surface import BreathingDot, label, style_button, BLUE
from ..responsive import WrapLayout


def _dual(key):
    light_color, dark_color = MONITOR[key]
    return QColor(light_color), QColor(dark_color)


class TaskMonitorBar(QFrame):
    skip_clicked = pyqtSignal()
    details_clicked = pyqtSignal()
    resolve_clicked = pyqtSignal(object)

    _STATE_KEYS = {
        'failed': 'state_failed',
        'completed': 'state_completed',
        'processing': 'state_active',
        'uploading': 'state_active',
        'submitting': 'state_active',
        'downloading': 'state_active', 'queued': 'state_active', 'cooling': 'state_wait', 'paused': 'state_wait',
        'retry_wait': 'state_wait',
        'submission_unknown': 'state_wait',
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName('taskMonitorBar')
        self.setMinimumHeight(62)
        self._apply_surface_style()
        self.task_info = {}
        self._last_index = None
        self._last_progress = (0, 0, -1)

        root = WrapLayout(self)
        root.setContentsMargins(18, 10, 14, 10)
        root.setSpacing(14)

        self.dot = BreathingDot(BLUE, active=False)
        self.dot.setFixedSize(14, 18)
        self.live_label = label(tr('当前任务'), 12, MONITOR['live'][1], True)
        self.live_label.setTextColor(*_dual('live'))
        root.addWidget(self.dot)
        root.addWidget(self.live_label)

        self.title = label(tr('尚未开始任务'), 13, MONITOR['title'][1], True)
        self.title.setTextColor(*_dual('title'))
        self.title.setMinimumWidth(170)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.title.setToolTip(tr('当前任务名称'))
        root.addWidget(self.title)

        self.state_label = label('', 11, MONITOR['dim'][1])
        self.state_label.setTextColor(*_dual('dim'))
        root.addWidget(self.state_label)

        self.product_chip = label('', 11, MONITOR['dim'][1])
        self.model_chip = label('', 11, MONITOR['dim'][1])
        for chip in (self.product_chip, self.model_chip):
            chip.setObjectName('monitorChip')
            chip.setTextColor(*_dual('dim'))
            chip.setVisible(False)
        root.addWidget(self.product_chip)
        root.addWidget(self.model_chip)

        root.addSpacing(2)
        self.progress = ProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setMinimumWidth(120)
        root.addWidget(self.progress, 1)

        self.percent = label('0%', 13, MONITOR['title'][1], True, mono=True)
        self.percent.setTextColor(*_dual('title'))
        self.percent.setFixedWidth(52)
        self.percent.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        root.addWidget(self.percent)

        self.timing = label('', 11, MONITOR['dim'][1], mono=True)
        self.timing.setTextColor(*_dual('dim'))
        root.addWidget(self.timing)

        self.skip_button = style_button(PushButton(FIF.SKIP_FORWARD, tr('跳过')))
        self.details_button = style_button(PushButton(FIF.INFO, tr('详情')))
        self.resolve_button = style_button(PushButton(FIF.INFO, tr('处理待确认')))
        for button in (self.skip_button, self.details_button, self.resolve_button):
            # U7-c 数据行高 38（条内操作行；热区仍 ≥28，U8 口径不变）
            button.setFixedHeight(px(38))
        self.skip_button.setEnabled(False)
        self.skip_button.setToolTip(tr('当前没有可跳过的运行中任务'))
        self.skip_button.clicked.connect(self.skip_clicked)
        self.details_button.clicked.connect(self.details_clicked)
        self.resolve_button.setVisible(False)
        self.resolve_button.setToolTip(tr('当前没有待确认提交'))
        self.resolve_button.clicked.connect(lambda: self.resolve_clicked.emit(self.task_info))
        root.addWidget(self.skip_button)
        root.addWidget(self.details_button)
        root.addWidget(self.resolve_button)

        register_theme_callback(self._refresh_style)

    def _apply_surface_style(self):
        try:
            light = is_light()
        except Exception:
            light = False
        from ..materials import palette, rgba, surface_fill
        from ..tokens import RADIUS
        th = palette()
        ar, ag, ab = th['accent_rgb']
        ir, ig, ib = th['ink']
        r_box = RADIUS['container']
        r_ctrl = RADIUS['control']
        # U7-c 面板底色统一：监看带是「次级条」不是卡片，取 surface.card 的 subtle 档
        # （alpha = max(24, surface_alpha//3)，与 U2 分段按钮同口径；零硬编码色值）。
        fill = surface_fill()
        subtle = rgba((fill.red(), fill.green(), fill.blue()), max(24, fill.alpha() // 3))
        hover = '0.22' if light else '0.30'
        chip_fill = rgba((ir, ig, ib), '0.05')
        chip_line = rgba((ir, ig, ib), '0.12' if light else '0.16')
        self.setStyleSheet(
            f'#taskMonitorBar{{background:{subtle}; border:1px solid rgba({ar},{ag},{ab},{hover}); '
            f'border-radius:{r_box}px;}}'
            f'QLabel#monitorChip{{background:{chip_fill}; border:1px solid {chip_line}; '
            f'border-radius:{r_ctrl}px; padding:2px 8px;}}')

    def _refresh_style(self):
        try:
            self._apply_surface_style()
        except RuntimeError:
            pass

    def update_counts(self, running, waiting):
        self._counts = (int(running), int(waiting))

    def update_task(self, index, task):
        task = dict(task or {})
        self.task_info = task
        self._last_index = index
        status = task.get('status')
        if not status:
            self.show_idle()
            return
        failed = status == 'failed'
        self.title.setText(f"{index + 1:02d} · {task.get('prompt_name') or task.get('prompt_path') or ''}")
        self.title.setToolTip(self.title.text())
        self.title.setTextColor(*_dual('title_error' if failed else 'title'))
        self.state_label.setText(tr(STATUS_TEXT.get(status, status)))
        self.state_label.setTextColor(*_dual(self._STATE_KEYS.get(status, 'state_idle')))
        product = task.get('product') or ''
        self.product_chip.setText(product)
        self.product_chip.setVisible(bool(product))
        model = task.get('model') or task.get('requested_model') or ''
        self.model_chip.setText(model)
        self.model_chip.setVisible(bool(model))
        self.dot.active = status in ACTIVE
        self.dot.update()
        is_unknown = status == 'submission_unknown'
        self.resolve_button.setVisible(is_unknown)
        self.resolve_button.setEnabled(is_unknown)
        self.resolve_button.setToolTip(tr('处理该条提交待确认记录') if is_unknown else tr('当前没有待确认提交'))

    def update_progress(self, progress, elapsed, eta):
        self._last_progress = (progress, elapsed, eta)
        self.progress.setValue(int(progress))
        self.percent.setText(f'{int(progress)}%')
        self.timing.setText(self._timing_text())

    def _timing_text(self):
        progress, elapsed, eta = self._last_progress
        remaining = f'{eta:.0f} {tr("秒")}' if eta >= 0 else '—'
        return f"{tr('已用')} {elapsed:.0f} {tr('秒')} · {tr('剩余')} {remaining}"

    def show_idle(self):
        self.task_info = {}
        self._last_index = None
        self.title.setText(tr('尚未开始任务'))
        self.title.setTextColor(*_dual('title'))
        self.state_label.setText('')
        self.product_chip.setVisible(False)
        self.model_chip.setVisible(False)
        self.progress.setValue(0)
        self.percent.setText('0%')
        self.timing.setText('')
        self.dot.active = False
        self.dot.update()
        self.skip_button.setEnabled(False)
        self.skip_button.setToolTip(tr('当前没有可跳过的运行中任务'))
        self.resolve_button.setVisible(False)
        self.resolve_button.setEnabled(False)
        self.resolve_button.setToolTip(tr('当前没有待确认提交'))

    def retranslate_ui(self):
        """语言切换后重建监看带文案；行数据与进度保持不变。"""
        try:
            self.live_label.setText(tr('当前任务'))
            self.skip_button.setText(tr('跳过'))
            self.details_button.setText(tr('详情'))
            self.resolve_button.setText(tr('处理待确认'))
            if self.task_info:
                self.update_task(self._last_index if self._last_index is not None else 0, self.task_info)
                self.timing.setText(self._timing_text())
            else:
                self.show_idle()
            if not self.skip_button.isEnabled():
                self.skip_button.setToolTip(tr('当前没有可跳过的运行中任务'))
        except RuntimeError:
            pass
