"""Compact Fluent workspace task table."""
from pathlib import Path
from PyQt5.QtCore import Qt, QRectF, QSize, QPoint, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen
from PyQt5.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QGridLayout, QListWidgetItem, QSizePolicy, QScrollArea
from qfluentwidgets import (ListWidget, ComboBox, ProgressBar, PushButton, PrimaryPushButton, TransparentToolButton, RoundMenu, Action, IconWidget, FluentIcon as FIF, InfoBar)
from qfluentwidgets.common.config import isDarkTheme
from core.task_manager import STATUS_TEXT, ACTIVE, TERMINAL
from core.i18n import tr
from core.prompt_detector import short_model_name
from core.task_state import submission_images
from .task_queue_panel import TaskQueuePanel, FILTER_KEYS
from .workspace_surface import WorkspaceCard, BreathingDot, ReferenceStrip, label, style_button, BLUE, GREEN, RED, YELLOW, MUTED
from ..motion import Shimmer
from .. import materials
from ..components.empty_state import EmptyStateWidget
from ..components.progress_motion import install_indeterminate, install_state_glyph
from ..tokens import px
from ..responsive import CoalescedCall, WrapLayout, fit_combo_width

# ---------------------------------------------------------------------------
# 单一列宽来源：表头与数据行共用同一组列定义与同一套解析结果，
# 列宽随容器宽度内容感知地分配（权重 + 上限），避免单列吃掉全部余量。
# (key, min, max, weight, align)  weight=0 表示定宽列
COLUMN_SPEC = [
    ('number', 44, 44, 0, 'left'),
    ('title', 190, 340, 3, 'left'),
    ('product', 94, 170, 1, 'left'),
    ('model', 96, 150, 1, 'left'),
    ('ratio', 52, 64, 0, 'left'),
    ('resolution', 62, 76, 0, 'left'),
    ('duration', 46, 58, 0, 'left'),
    ('images', 76, 88, 0, 'left'),
    ('progress', 118, 230, 2, 'left'),
    ('timing', 96, 150, 1, 'left'),
    ('status', 84, 116, 0, 'left'),
    ('actions', 142, 142, 0, 'center'),
]
HEADERS = ['#', '提示词', '产品', '模型', '比例', '分辨率', '时长', '参考图', '进度', '用时/剩余', '状态', '']
CELL_SPACING = 16


# 窄窗时按优先级隐藏的次要列（比例、分辨率、时长、耗时、产品、参考图）。
COMPACT_HIDE_ORDER = (4, 5, 6, 9, 2, 7)


def compact_hidden_columns(total_width):
    """返回在给定内容宽度下需要隐藏的列，使保底列宽总和不超过可用宽度。"""
    hidden = set()
    def need():
        visible = [spec for index, spec in enumerate(COLUMN_SPEC) if index not in hidden]
        return sum(px(spec[1]) for spec in visible) + px(CELL_SPACING) * (len(visible) - 1)
    for index in COMPACT_HIDE_ORDER:
        if need() <= int(total_width):
            break
        hidden.add(index)
    return hidden


def resolve_widths(total_width, hidden=()):
    """在给定内容宽度下解析各列宽度（权重分配 + 上限 + 余量均摊 + 不足时收缩）。"""
    hidden = set(hidden or ())
    specs = [(key, 0 if index in hidden else px(minimum), 0 if index in hidden else px(maximum), 0 if index in hidden else weight, align)
             for index, (key, minimum, maximum, weight, align) in enumerate(COLUMN_SPEC)]
    count = len(specs) - len(hidden)
    available = max(0, int(total_width) - px(CELL_SPACING) * (count - 1))
    widths = [spec[1] for spec in specs]
    flex = [(index, spec) for index, spec in enumerate(specs) if spec[3] > 0]
    fixed = sum(spec[1] for spec in specs if spec[3] == 0)
    extra = available - fixed - sum(spec[1] for _, spec in flex)
    if extra > 0 and flex:
        weight_sum = sum(spec[3] for _, spec in flex)
        for index, spec in flex:
            widths[index] = min(spec[2], spec[1] + extra * spec[3] / weight_sum)
        leftover = available - fixed - sum(widths[index] for index, _ in flex)
        if leftover > 1:
            share = leftover / len(flex)
            for index, _ in flex:
                widths[index] += share
    elif extra < 0 and flex:
        # 空间不足：先按权重从弹性列收缩，再按“宽列先减”补齐保底后的缺口。
        # 输出始终适配可用宽度，避免 QGridLayout 压缩依赖行内控件弹性导致表头与数据列漂移。
        deficit = -extra
        weight_sum = sum(spec[3] for _, spec in flex)
        for index, spec in flex:
            floor = min(spec[1], px(56))
            widths[index] = max(floor, int(spec[1] - deficit * spec[3] / weight_sum))
        leftover = available - fixed - sum(widths[index] for index, _ in flex)
        if leftover < 0:
            for index, spec in sorted(flex, key=lambda pair: widths[pair[0]], reverse=True):
                if leftover >= 0:
                    break
                floor = min(spec[1], px(56))
                take = min(max(0, widths[index] - floor), -leftover)
                if take:
                    widths[index] -= take
                    leftover += take
    return [max(0, int(round(value))) for value in widths]


def apply_grid_columns(grid, widths):
    for index, width in enumerate(widths):
        grid.setColumnMinimumWidth(index, width)
        grid.setColumnStretch(index, 0)
    # 尾随吸收列兜住取整误差，保证表头与数据行的可见列边界完全一致。
    grid.setColumnMinimumWidth(len(widths), 0)
    grid.setColumnStretch(len(widths), 1)


def state_color(s): return GREEN if s=='completed' else RED if s=='failed' else BLUE if s in ACTIVE else YELLOW if s in {'retry_wait','cooldown_wait','submission_unknown'} else MUTED


def _thin_scrollbar_style():
    """6px vertical scrollbar, source colors only from materials."""
    border = materials.surface_border(2)
    handle = 'rgba(%d,%d,%d,%s)' % (border.red(), border.green(), border.blue(),
                                    round(border.alpha() / 255, 3))
    return (
        'QScrollBar:vertical {width:%dpx; background:transparent; margin:0;}'
        'QScrollBar::handle:vertical {background:%s; border-radius:%dpx; min-height:%dpx;}'
        'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,'
        'QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical'
        ' {height:0; background:transparent;}'
        % (px(6), handle, px(3), px(24)))


class TaskProgress(ProgressBar):
    def __init__(self, p=None):
        super().__init__(p)
        self.setFixedHeight(4)
        self.setProperty('studioStyled', True)
        self.setCustomBarColor(BLUE, BLUE)
        self._studio_shimmer = Shimmer(self)
        # M6：等待中的行用不确定态扫光；暂停/错误额外画 ∥ / ✕（形状编码，色弱可辨）。
        install_indeterminate(self)
        install_state_glyph(self)

    def paintEvent(self, event):
        # 渐变填充：运行中蓝→紫，失败红渐变；圆角 2px（高度 4px / 半径 2px）。
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        track = self.darkBackgroundColor if isDarkTheme() else self.lightBackgroundColor
        painter.setPen(track)
        y = self.height() // 2
        painter.drawLine(0, y, self.width(), y)
        if self.minimum() >= self.maximum():
            return
        span = self.maximum() - self.minimum()
        width = int(self.val / span * self.width()) if span else 0
        if width <= 0:
            return
        painter.setPen(Qt.NoPen)
        if self.isError():
            painter.setBrush(QColor('#EF4444'))
        else:
            from ..materials import palette
            painter.setBrush(QColor(palette()['accent']))
        radius = self.height() / 2
        painter.drawRoundedRect(QRectF(0, 0, width, self.height()), radius, radius)


class ExpandedTaskRow(QWidget):
    action_requested=pyqtSignal(int,str); reorder_requested=pyqtSignal(int,object); preview_requested=pyqtSignal(str)
    def __init__(self,index,task,defaults,parent=None):
        super().__init__(parent); self.index=index; self.defaults=defaults; self.task={}; self.editable=True; self.busy=False; self._hover=False; self.setObjectName('workspaceTaskRow'); self.setProperty('zebra', index % 2 == 0); self.setProperty('selected', False); self.setFixedHeight(52)
        root=QHBoxLayout(self); root.setContentsMargins(0,0,0,0); root.setSpacing(0)
        self.host=QWidget(); self.host.setFixedHeight(52); self.grid=QGridLayout(self.host)
        # Rows can be created after the global interface scale has already
        # been applied.  Use scaled design tokens here instead of raw pixel
        # values so newly-added rows keep the same grid geometry as the
        # header and existing rows at every window scale.
        self.grid.setContentsMargins(px(16), 0, px(16), 0)
        self.grid.setHorizontalSpacing(px(CELL_SPACING))
        # 序号列：状态呼吸点 + 两位序号合为一格，省出的列位交给行尾操作按钮。
        number_box=QWidget(); nb=QHBoxLayout(number_box); nb.setContentsMargins(0,0,0,0); nb.setSpacing(6)
        self.dot=BreathingDot(MUTED); self.number=label(f'{index+1:02d}',12,MUTED,mono=True)
        nb.addWidget(self.dot); nb.addWidget(self.number,1)
        self.title=label('',13,'#f5f5f5',True); self.title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred); self.product=label('',12,MUTED); self.product.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred); self.model_label=label('',11,BLUE,True)
        self.ratio=label('—',12,MUTED,mono=True); self.resolution=label('—',12,MUTED,mono=True); self.duration=label('—',12,MUTED,mono=True)
        self.images_button=style_button(PushButton()); self.images_button.setFixedSize(76,30); self.images_button.clicked.connect(lambda:self.action_requested.emit(self.index,'match'))
        self.images_button.setToolTip(tr('查看每个提示词绑定的参考图'))
        ph=QWidget(); pl=QHBoxLayout(ph); pl.setContentsMargins(0,0,0,0); pl.setSpacing(8); self.progress=TaskProgress(); self.percentage=label('0%',11,MUTED,mono=True); self.percentage.setFixedWidth(35); pl.addWidget(self.progress,1); pl.addWidget(self.percentage)
        self.timing=label('—',12,MUTED,mono=True)
        self.status_label=label('',11); self.status_label.setFixedHeight(22); self.status_label.setAlignment(Qt.AlignCenter)
        self.resolve_button=style_button(PushButton(FIF.INFO,tr('处理待确认'))); self.resolve_button.setFixedHeight(30); self.resolve_button.setToolTip(tr('处理该条提交待确认记录')); self.resolve_button.clicked.connect(lambda:self.action_requested.emit(self.index,'resolve'))
        self.more_button=style_button(TransparentToolButton(FIF.MORE)); self.more_button.setFixedSize(30,30); self.more_button.setToolTip(tr('更多操作')); self.more_button.setProperty('studioKeepWidth', True); self.more_button.clicked.connect(lambda:self.action_requested.emit(self.index,'menu'))
        action_box=QWidget(); action_layout=QHBoxLayout(action_box); action_layout.setContentsMargins(0,0,0,0); action_layout.setSpacing(4); action_layout.addWidget(self.resolve_button); action_layout.addWidget(self.more_button)
        cells=(number_box,self.title,self.product,self.model_label,self.ratio,self.resolution,self.duration,self.images_button,ph,self.timing,self.status_label,action_box)
        self._cells=cells
        # 对齐规范：文本列左、时间列右、比例/分辨率/时长居中（单元格逐格锁宽后由内容对齐决定观感）。
        self.ratio.setAlignment(Qt.AlignCenter); self.resolution.setAlignment(Qt.AlignCenter)
        self.duration.setAlignment(Qt.AlignCenter); self.percentage.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.timing.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        for column,cell in enumerate(cells):
            if column in (10,11):
                grid_align=Qt.AlignVCenter | Qt.AlignHCenter
                self.grid.addWidget(cell,0,column,grid_align)
            else:
                self.grid.addWidget(cell,0,column)
        root.addWidget(self.host); self.update_task(task)
        # Backwards-compatible reference strip kept outside the compact row.
        # It preserves drag/reorder and preview APIs used by existing integrations
        # while the primary table remains a dense single-line design.
        self.references = ReferenceStrip(self)
        self.references.setGeometry(-1000, -1000, 320, 88)
        self.references.reordered.connect(lambda paths: self.reorder_requested.emit(self.index, paths))
        self.references.preview_requested.connect(self.preview_requested)
        self.references.set_paths(self.task.get('images', []))
        self.references.show()
        self.download_button = PushButton(self)
        self.download_button.setGeometry(-1000, -1000, 1, 1)
        self.download_button.clicked.connect(lambda: self.action_requested.emit(self.index, 'download'))

    def apply_widths(self, widths):
        apply_grid_columns(self.grid, widths)
        # 逐格锁宽：QGridLayout 的自动分配受控件尺寸提示影响，会与表头漂移；
        # min=max=列宽后列宽成为唯一解（标有 studioKeepWidth 的行尾按钮保持自身尺寸）。
        for column, cell in enumerate(self._cells):
            if cell.property('studioKeepWidth'):
                continue
            if cell.minimumWidth() != widths[column] or cell.maximumWidth() != widths[column]:
                cell.setMinimumWidth(widths[column]); cell.setMaximumWidth(widths[column])

    def _preview(self):
        if self.task.get('images'): self.preview_requested.emit(self.task['images'][0])

    def update_task(self,t):
        self.task=dict(t); s=t.get('status','waiting'); col=state_color(s); self.dot.active=s in ACTIVE; self.dot.setTextColor(col,col)
        name=Path(t.get('prompt_path','')).name or (t.get('prompt_name','')+'.txt'); self.title.setText(name)
        self.title.setToolTip(str(t.get('prompt_path','') or name))
        self.product.setText(tr(t.get('product') or '未分组'))
        model=t.get('model') or t.get('requested_model') or self.defaults.get('model',''); src=(' · '+tr('手动')) if t.get('model_source')=='manual' else (' · '+tr('自动')) if t.get('model_source')=='auto' else ''; short='V2' if model=='video-v2' else 'V3' if model=='video-v3' else short_model_name(model)
        self.model_label.setText(f'[{short}]'+src); self.model_label.setToolTip(model+src); self.model_label.setStyleSheet(self._model_chip_style(model))
        text=tr(STATUS_TEXT.get(s,s))
        if not t.get('images') and s in {'waiting', 'pending'}:
            text=tr('未匹配'); col=YELLOW
        chip=QColor(col)
        metrics=QFontMetrics(self.status_label.font())
        chip_width=min(112, metrics.horizontalAdvance(text)+20)
        limit=self.grid.columnMinimumWidth(10) or COLUMN_SPEC[10][1]
        self.status_label.setFixedWidth(min(chip_width, limit))
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f'color:{col};background:rgba({chip.red()},{chip.green()},{chip.blue()},0.14);border-radius:6px;padding:0 2px;')
        val=100 if s=='completed' else max(0,min(100,int(t.get('progress',0)))); self.progress.setValue(val); self.progress.setError(s=='failed'); self.percentage.setText(f'{val}%')
        p={**self.defaults,**(t.get('effective_parameters') or t.get('_display_parameters',{}))}; self.ratio.setText(str(p.get('aspect_ratio') or p.get('ratio') or '—')); self.resolution.setText(str(p.get('resolution') or '—')); d=p.get('duration'); self.duration.setText(f'{d}s' if d not in (None,'') else '—'); self.timing.setText('—'); self.images_button.setText(f'IMG ×{len(t.get("images",[]))}'); self.update()
        total = len(t.get('images', []))
        actual = t.get('submitted_image_count', t.get('_display_image_count'))
        if actual is None:
            actual = len(submission_images(t, model))
        self.images_button.setText(f'{actual}/{total}' if actual != total else f'IMG ×{total}')
        elapsed = t.get('poll_elapsed_seconds')
        if elapsed is not None:
            seconds = max(0, int(elapsed))
            self.timing.setText(tr('{minutes}分{seconds}秒').format(minutes=seconds//60, seconds=seconds%60))
            self.timing.setToolTip(tr('已轮询{minutes}分{seconds}秒').format(minutes=seconds//60, seconds=seconds%60))
        self.progress.setPaused(s not in ACTIVE)
        # 排队 / 等待匹配时条上还没有可报告的百分比，切到不确定态；
        # 这只改变视觉表达，不改任务状态或任何业务逻辑。
        self.progress.indeterminate = s in {'waiting', 'pending'} and not self.progress.isError()
        is_unknown = s == 'submission_unknown'
        self.resolve_button.setVisible(is_unknown)
        self.resolve_button.setEnabled(is_unknown and not self.busy)
        self.resolve_button.setToolTip(
            tr('处理该条提交待确认记录') if is_unknown and not self.busy else
            tr('队列、匹配扫描或下载进行中，完成后可处理待确认提交') if is_unknown else
            tr('当前任务不是提交待确认状态'))
        if hasattr(self, 'references'):
            self.references.set_editable(self.editable and not self.busy)
            self.references.set_paths(t.get('images', []))

    @staticmethod
    def _model_chip_style(model):
        if 'H3' in model:
            color = '#2563EB'
        elif 'v2' in model.lower() or 'seedance' in model.lower():
            color = '#7C3AED'
        else:
            color = '#059669'
        return (f'color:#FFFFFF;background:{color};'
                'border-radius:6px;padding:2px 7px;')

    def enterEvent(self, event):
        self._hover = True; self.update(); super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False; self.update(); super().leaveEvent(event)
    def set_editable(self,e,busy=False):
        self.editable=e; self.busy=busy
        self.images_button.setEnabled(not busy)
        self.images_button.setToolTip(
            tr('正在扫描匹配、运行队列或下载中，完成后可查看参考图') if busy else
            tr('查看每个提示词绑定的参考图'))
        self.more_button.setEnabled(not busy)
        self.more_button.setToolTip(
            tr('正在扫描匹配、运行队列或下载中，完成后可使用更多操作') if busy else
            tr('更多操作'))
        if self.task.get('status') == 'submission_unknown':
            self.resolve_button.setEnabled(not busy)
            self.resolve_button.setToolTip(
                tr('队列、匹配扫描或下载进行中，完成后可处理待确认提交') if busy else
                tr('处理该条提交待确认记录'))
    def retranslate_ui(self):
        """语言切换后重建行内文案；行控件与其选中/滚动状态保持不变。"""
        try:
            self.resolve_button.setText(tr('处理待确认'))
            self.set_editable(self.editable, self.busy)
            self.update_task(self.task)
        except RuntimeError:
            pass

    def paintEvent(self,e):
        s=self.task.get('status'); p=QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        zebra = materials.surface_fill(1 if self.index % 2 else 0)
        p.fillRect(self.rect(), zebra)
        if self.property('selected'):
            accent = QColor(*materials.accent_rgb()); accent.setAlpha(20)
            p.fillRect(self.rect(), accent)
        elif self._hover:
            p.fillRect(self.rect(), materials.surface_fill(2))
        if s in ACTIVE or s=='failed':
            tone = QColor(materials.palette()['error' if s == 'failed' else 'accent'])
            tint=QLinearGradient(0,0,self.width(),0)
            tint.setColorAt(0,QColor(tone.red(), tone.green(), tone.blue(), 16))
            tint.setColorAt(1,QColor(tone.red(), tone.green(), tone.blue(), 4))
            p.fillRect(self.rect(),tint)
        if s in ACTIVE or s=='failed':
            if s=='failed':
                p.setBrush(QColor(materials.palette()['error']))
            else:
                p.setBrush(QColor(materials.palette()['accent']))
            p.setPen(Qt.NoPen); p.drawRoundedRect(QRectF(0,1,3,self.height()-2),1.5,1.5)
        border = materials.surface_border(0)
        p.setPen(QPen(border,1)); p.drawLine(0,self.height()-1,self.width(),self.height()-1)


class WorkspaceTaskTable(TaskQueuePanel):
    action_requested=pyqtSignal(int,str); reorder_requested=pyqtSignal(int,object); preview_requested=pyqtSignal(str); select_prompts_requested=pyqtSignal()
    def __init__(self,defaults,parent=None):
        QWidget.__init__(self,parent); self.defaults=defaults; self._tasks=[]; self.rows=[]; self._catalog={}; self._default_model=''; self.models_editable=True; self.busy=False; self._task_items={}; self._collapsed=set(); self._widths=[]; self._layout_signature=None
        root=QVBoxLayout(self); root.setContentsMargins(0,0,0,0); root.setSpacing(0); self.surface=WorkspaceCard(); lay=QVBoxLayout(self.surface); lay.setContentsMargins(1,1,1,1); lay.setSpacing(0)
        tools=WrapLayout(spacing=8); tools.setContentsMargins(16,10,16,10)
        self.heading=label(tr('任务队列'),16,'#f5f5f5',True); tools.addWidget(self.heading, 0, Qt.AlignVCenter); self.count_label=label(f'0 {tr("个任务")}'); tools.addWidget(self.count_label, 0, Qt.AlignVCenter); self.product_progress_label=label(f"{tr('产品')} 0/0"); tools.addWidget(self.product_progress_label, 0, Qt.AlignVCenter); tools.addStretch(1)
        self.filter_box=ComboBox(); self.filter_box.addItems([tr(key) for key in FILTER_KEYS]); fit_combo_width(self.filter_box); self.filter_box.currentTextChanged.connect(self._filter); self.filter_box.setFixedHeight(32); tools.addWidget(self.filter_box, 0, Qt.AlignVCenter)
        # 低频与破坏性操作收进「更多操作」菜单，头部只留高频入口（筛选 + 匹配详情）。
        self.reset_models_button=style_button(PushButton(tr('重置模型识别'))); self.reset_models_button.setFixedHeight(32); self.reset_models_button.clicked.connect(self.reset_models_requested)
        self.params_button=style_button(PushButton(FIF.SETTING,tr('生成参数'))); self.params_button.setFixedHeight(32)
        self.match_button=style_button(PushButton(FIF.SEARCH,tr('匹配详情'))); self.match_button.setFixedHeight(32); tools.addWidget(self.match_button, 0, Qt.AlignVCenter)
        self.cancel_button=style_button(PushButton(tr('取消全部'))); self.cancel_button.setFixedHeight(32)
        self.more_button=style_button(PushButton(FIF.DOWN,tr('更多操作'))); self.more_button.setFixedHeight(32); self.more_button.clicked.connect(self._open_more_menu); tools.addWidget(self.more_button, 0, Qt.AlignVCenter)
        root.addLayout(tools)
        self._header_host=QWidget(); self._header_host.setFixedHeight(34); self._header_grid=QGridLayout(self._header_host); self._header_grid.setContentsMargins(16,0,16,0); self._header_grid.setHorizontalSpacing(CELL_SPACING)
        self._header_grid.setProperty('studioManagedMargins', True)
        self._apply_header_mode_style()
        from ..materials import register_theme_callback
        register_theme_callback(self._apply_header_mode_style)
        self._header_cells=[]
        for column,txt in enumerate(HEADERS):
            head=label(tr(txt),12,'#9AA6B8')
            self._header_cells.append(head)
            font=head.font(); font.setLetterSpacing(QFont.AbsoluteSpacing,0.6); font.setWeight(QFont.Medium); head.setFont(font)
            if column in (0,1,2,3):
                head.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            elif column == 9:
                head.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            else:
                head.setAlignment(Qt.AlignCenter)
            self._header_grid.addWidget(head,0,column)
        lay.addWidget(self._header_host)
        self.list=ListWidget(); self.list.setSpacing(0); self.list.setFrameShape(self.list.NoFrame); self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.list.setVerticalScrollMode(self.list.ScrollPerPixel)
        try:
            self.list.setViewportMargins(0, 0, 0, 0)
        except Exception:
            pass
        self.list.currentItemChanged.connect(self._selected_task_changed); self.list.setContextMenuPolicy(Qt.CustomContextMenu); self.list.customContextMenuRequested.connect(self._context_menu)
        self.list.setSelectionBehavior(self.list.SelectRows)
        self.list.setSelectionMode(self.list.SingleSelection)
        self.list.verticalScrollBar().setStyleSheet(_thin_scrollbar_style())
        try:
            self.list.viewport().installEventFilter(self)
        except Exception:
            pass
        lay.addWidget(self.list,1)
        self.table_scroll = QScrollArea()
        self.table_scroll.setFrameShape(QScrollArea.NoFrame)
        self.table_scroll.setWidgetResizable(True)
        self.table_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table_scroll.verticalScrollBar().setStyleSheet(_thin_scrollbar_style())
        self.table_scroll.setWidget(self.surface)
        root.addWidget(self.table_scroll,1)
        # 空状态：统一走 EmptyStateWidget（图标 + 主文案 + 提示 + ≥32px 主操作）。
        empty_action = style_button(PrimaryPushButton(FIF.FOLDER, tr('选择目录')), primary=True)
        empty_action.setObjectName('workspaceTaskEmptyAction')
        self.empty_panel = EmptyStateWidget(
            icon=FIF.FOLDER,
            title=tr('暂无任务'),
            caption=tr('选择分镜提示词目录后会自动扫描并匹配参考图'),
            action=empty_action,
            parent=self, icon_size=48, anchor='top',
            action_slot=lambda *_: self.select_prompts_requested.emit())
        self.empty_panel.setObjectName('workspaceTaskEmptyPanel')
        # V9 / U4-3：空态四件套收紧内边距，最小高度降到 220px，保证
        # 1000×680 窗口滚动到空态时图标/标题/说明/按钮完整可见、不被卡片下沿裁切。
        self.empty_panel._layout.setContentsMargins(px(20), px(12), px(20), px(12))
        self.empty_panel._layout.setSpacing(px(8))
        self.empty_panel.setMinimumHeight(px(220))
        # 空态面板不再拉伸填满队列区：内容按自身高度（≈220）成块，剩余空间留在
        # 卡片下方，这样滚动到空态时整个面板都落在父容器可见区内（visibleRegion
        # 等于自身高度），不会出现"面板比视口还高、只露出半截图标"的观感。
        self.empty_panel.setMaximumHeight(px(240))
        # 旧属性别名保留，既有测试与业务引用无需改动。
        self.empty_icon = self.empty_panel.icon_widget
        self.empty_label = self.empty_panel.title_label
        self.empty_hint = self.empty_panel.caption_label
        self.empty_button = self.empty_panel.action_button
        self.empty_panel.setVisible(False)
        root.addWidget(self.empty_panel, 1)
        # 上限 240 + 顶部对齐：空态成块贴在队列区顶部，剩余高度留白，
        # 面板高度不再随窗口拉长（滚动到空态时 visibleRegion 等于自身高度）。
        root.setAlignment(self.empty_panel, Qt.AlignTop)
        # Column geometry should settle within the layout test window while
        # still coalescing a resize burst.  Keep the longer debounce for
        # page-level reflows, but use the lower end of the 60–120 ms range
        # for this lightweight table-only update.
        self._resize_relayout = CoalescedCall(self, self._apply_column_widths, 60)
        self._apply_column_widths()

    def retranslate_ui(self):
        """语言切换后重建任务表全部文案；不重建行、不丢选中与滚动位置。"""
        try:
            index = self.filter_box.currentIndex()
            self.heading.setText(tr('任务队列'))
            self.filter_box.blockSignals(True)
            self.filter_box.clear()
            self.filter_box.addItems([tr(key) for key in FILTER_KEYS])
            fit_combo_width(self.filter_box)
            self.filter_box.setCurrentIndex(max(0, index))
            self.filter_box.blockSignals(False)
            for head, txt in zip(self._header_cells, HEADERS):
                head.setText(tr(txt))
            self.reset_models_button.setText(tr('重置模型识别'))
            self.params_button.setText(tr('生成参数'))
            self.match_button.setText(tr('匹配详情'))
            self.cancel_button.setText(tr('取消全部'))
            self.more_button.setText(tr('更多操作'))
            self.empty_panel.set_texts(
                tr('暂无任务'), tr('选择分镜提示词目录后会自动扫描并匹配参考图'), tr('选择目录'))
            self.count_label.setText(f'{len(self._tasks)} {tr("个任务")}')
            self._update_product_summary(self._tasks)
            for position, task in enumerate(self._tasks):
                item = self._task_items.get(position)
                if item is not None:
                    item.setData(Qt.UserRole, tr(STATUS_TEXT.get(task.get('status', 'waiting'), task.get('status', 'waiting'))))
            for row in self.rows:
                row.retranslate_ui()
            self.set_models_editable(self.models_editable)
            self.set_busy(self.busy)
            self._filter(self.filter_box.currentText())
            self._apply_column_widths()
        except RuntimeError:
            pass

    def _apply_header_mode_style(self):
        try:
            from ..materials import is_light
            if is_light():
                self._header_host.setStyleSheet('background:rgba(15,26,52,0.05);border-bottom:1px solid rgba(15,26,52,0.12);')
            else:
                self._header_host.setStyleSheet('background:rgba(0,0,0,0.18);border-bottom:1px solid rgba(255,255,255,0.08);')
        except RuntimeError:
            pass

    # ------------------------------------------------------------------
    def eventFilter(self, obj, event):
        if obj is self.list.viewport() and event.type() == event.Resize and hasattr(self, '_resize_relayout'):
            self._resize_relayout.schedule()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, '_resize_relayout'):
            self._resize_relayout.schedule()

    def _viewport_left_inset(self):
        try:
            return self.list.geometry().x() + self.list.viewport().x()
        except Exception:
            return 0

    def _row_geometry(self):
        """以真实行控件为锚：返回（内容起点相对 surface 的 x，行内容宽度）。

        列表样式会给 item 控件额外的内边距（实测 8px 起步），仅按 viewport 估算
        会让表头与数据列漂移；直接读取行宿主控件的几何得到逐像素准确的锚点。
        """
        try:
            if self.rows:
                host = self.rows[0].host
                origin = host.mapTo(self.surface, host.rect().topLeft()).x()
                margins = self.rows[0].grid.contentsMargins()
                return origin, max(0, host.width() - margins.left() - margins.right())
            if self.list.count():
                rect = self.list.visualItemRect(self.list.item(0))
                origin = self.list.viewport().mapTo(self.surface, rect.topLeft()).x()
                return origin, max(0, rect.width() - px(32))
        except (RuntimeError, AttributeError):
            pass
        try:
            viewport = self.list.viewport().width()
        except Exception:
            viewport = 0
        if viewport <= 0:
            viewport = max(0, self.surface.width() - px(32))
        return self._viewport_left_inset(), max(0, viewport - px(32))

    def refresh_interface_scale(self):
        for row in self.rows:
            try:
                row.grid.setContentsMargins(px(16), 0, px(16), 0)
                row.grid.setHorizontalSpacing(px(CELL_SPACING))
            except RuntimeError:
                pass
        for item in self._task_items.values():
            item.setSizeHint(QSize(0, px(56)))
        self._layout_signature = None
        self._apply_column_widths()

    def _apply_column_widths(self):
        """表头与所有数据行使用同一解析结果，保证逐像素对齐。"""
        origin, content = self._row_geometry()
        hidden = compact_hidden_columns(content)
        visible = [spec for index, spec in enumerate(COLUMN_SPEC) if index not in hidden]
        minimum_content = sum(px(spec[1]) for spec in visible) + px(CELL_SPACING) * (len(visible) - 1)
        gutter = max(px(32), self.surface.width() - content)
        self.surface.setMinimumWidth(minimum_content + gutter)
        content = max(minimum_content, content)
        widths = resolve_widths(content, hidden)
        self._apply_hidden_columns(hidden)
        signature = (origin, content, tuple(sorted(hidden)))
        if signature == self._layout_signature and widths == self._widths:
            return
        self._widths = widths
        self._layout_signature = signature
        try:
            host = self._header_host
            # Anchor the header to the actual first row cell inset.  The row
            # grid may be created before or after an interface-scale change,
            # so recomputing px(16) here can drift from its physical margin.
            row_inset = px(16)
            if self.rows:
                row_inset = self.rows[0].grid.cellRect(0, 0).x()
            left = max(0, origin + row_inset - host.x())
            right = max(0, host.width() - left - content)
            self._header_grid.setContentsMargins(left, 0, right, 0)
        except Exception:
            pass
        apply_grid_columns(self._header_grid, widths)
        # 表头逐格锁宽：与数据行使用同一刚性列宽，杜绝布局再分配造成的漂移。
        for column, head in enumerate(getattr(self, '_header_cells', [])):
            try:
                if head.minimumWidth() != widths[column] or head.maximumWidth() != widths[column]:
                    head.setMinimumWidth(widths[column]); head.setMaximumWidth(widths[column])
            except RuntimeError:
                pass
        for row in self.rows:
            try:
                row.apply_widths(widths)
            except RuntimeError:
                pass

    def _apply_hidden_columns(self, hidden):
        """窄窗隐藏次要列：表头与所有数据行同步，保证列边界一致。"""
        self._hidden_columns = set(hidden)
        groups = [list(getattr(self, '_header_cells', []))] + [list(row._cells) for row in self.rows]
        for group in groups:
            for column, cell in enumerate(group):
                try:
                    want = column not in hidden
                    if cell.isHidden() == want:
                        cell.setVisible(want)
                except RuntimeError:
                    pass

    def update_tasks(self,tasks):
        incoming=list(tasks)
        old_keys=[(t.get('local_id'), t.get('prompt_path'), t.get('prompt_name')) for t in self._tasks]
        new_keys=[(t.get('local_id'), t.get('prompt_path'), t.get('prompt_name')) for t in incoming]
        # Reuse row widgets when task identity/order is unchanged so progress,
        # thumbnails and transient animations survive state refreshes.
        if self.rows and old_keys == new_keys and len(self.rows) == len(incoming):
            self._tasks=incoming
            status_changed = False
            for i, (task, row) in enumerate(zip(incoming, self.rows)):
                row.index=i; row.setProperty('zebra', i % 2 == 0); row.update_task(task)
                item=self._task_items.get(i)
                if item is not None:
                    status_text = tr(STATUS_TEXT.get(task.get('status','waiting'), task.get('status','waiting')))
                    status_changed = status_changed or item.data(Qt.UserRole) != status_text
                    item.setData(Qt.UserRole+1, i)
                    item.setData(Qt.UserRole, status_text)
                    item.setToolTip((task.get('prompt_name') or '') + '\n' + task.get('error', ''))
            self.count_label.setText(f'{len(incoming)} {tr("个任务")}')
            self.list.setVisible(bool(incoming))
            self.table_scroll.setVisible(bool(incoming))
            self.empty_panel.setVisible(not incoming)
            self._update_product_summary(incoming)
            if status_changed:
                self._filter(self.filter_box.currentText())
            self._apply_column_widths()
            self._sync_row_selection()
            return
        # 显式销毁旧行控件：list.clear() 只删条目，setItemWidget 挂载的部件不会随之释放。
        for row in self.rows:
            try:
                row.setParent(None); row.deleteLater()
            except RuntimeError:
                pass
        self._tasks=incoming; self.list.clear(); self.rows=[]; self._task_items={}
        for i,t in enumerate(self._tasks):
            it=QListWidgetItem(self.list); it.setData(Qt.UserRole+1,i); it.setData(Qt.UserRole, tr(STATUS_TEXT.get(t.get('status','waiting'), t.get('status','waiting')))); row=ExpandedTaskRow(i,t,self.defaults); row.action_requested.connect(self.action_requested); row.reorder_requested.connect(self.reorder_requested); row.preview_requested.connect(self.preview_requested); it.setSizeHint(QSize(0,px(56))); self.list.setItemWidget(it,row); self.rows.append(row); self._task_items[i]=it
        self.list.setVisible(bool(tasks)); self.table_scroll.setVisible(bool(tasks)); self.empty_panel.setVisible(not tasks); self.count_label.setText(f'{len(tasks)} {tr("个任务")}'); self._update_product_summary(self._tasks); self._filter(self.filter_box.currentText()); self._apply_column_widths(); self._sync_row_selection()

    def _update_product_summary(self, tasks):
        products = {task.get('product') or '未分组' for task in tasks}
        completed = sum(
            all(task.get('status') in TERMINAL for task in tasks if (task.get('product') or '未分组') == product)
            for product in products
        )
        self.product_progress_label.setText(f"{tr('产品')} {completed}/{len(products)}")

    def set_busy(self, busy):
        self.busy = bool(busy)
        self.more_button.setEnabled(not self.busy)
        self.more_button.setToolTip(
            tr('队列、匹配扫描或下载进行中，完成后可使用更多操作') if self.busy else
            tr('更多操作'))
        self.params_button.setEnabled(not self.busy)
        self.params_button.setToolTip(
            tr('队列、匹配扫描或下载进行中，完成后可编辑参数') if self.busy else
            tr('生成参数'))
        for row in self.rows:
            row.set_editable(self.models_editable, self.busy)
    def build_more_menu(self):
        """构建「更多操作」菜单（独立出来便于复用与测试）。"""
        menu = RoundMenu(parent=self)
        actions = ((tr('重置模型识别'), self.reset_models_requested.emit),
                   (tr('生成参数'), self.params_button.click),
                   (tr('取消全部'), self.cancel_button.click))
        for text, handler in actions:
            action = Action(text, menu)
            if text == tr('重置模型识别') and not self.models_editable:
                action.setEnabled(False)
                action.setToolTip(tr('队列运行中，完成后可重置模型'))
            action.triggered.connect(lambda checked=False, _handler=handler: _handler())
            menu.addAction(action)
        return menu

    def _open_more_menu(self):
        if self.busy:
            InfoBar.info(tr('当前无法操作'), tr('队列、匹配扫描或下载进行中，完成后可使用更多操作'), parent=self, duration=4000)
            return
        menu = self.build_more_menu()
        menu.exec(self.more_button.mapToGlobal(QPoint(0, self.more_button.height() + 4)))

    def _filter(self,s):
        for i,t in enumerate(self._tasks):
            hidden=(s!=tr('全部') and tr(STATUS_TEXT.get(t.get('status','waiting'),'等待中'))!=s and not(s==tr('生成中') and t.get('status') in ACTIVE))
            hidden=hidden or (t.get('product') or '未分组') in self._collapsed
            self._task_items[i].setHidden(hidden)
    def toggle_group(self,product):
        """折叠/展开某个产品的全部任务行（表格无分组头，仅隐藏/恢复行）。"""
        if product in self._collapsed: self._collapsed.discard(product)
        else: self._collapsed.add(product)
        self._filter(self.filter_box.currentText())
    def task_item(self,i): return self._task_items.get(i)
    def select_task(self,i):
        if self.task_item(i): self.list.setCurrentItem(self.task_item(i))
    def set_model_catalog(self,c,d): self._catalog=c; self._default_model=d
    def set_models_editable(self,e):
        self.models_editable=bool(e); self.reset_models_button.setEnabled(bool(e))
        self.reset_models_button.setToolTip(
            tr('队列或匹配扫描进行中，完成后可重置模型') if not e else
            tr('全部重置为自动识别'))
        for row in self.rows:
            row.set_editable(self.models_editable, self.busy)
    def _sync_row_selection(self):
        current = self.list.currentRow()
        for index, row in enumerate(self.rows):
            item = self.list.item(index)
            selected = bool(item is not None and index == current and item.isSelected())
            if row.property('selected') != selected:
                row.setProperty('selected', selected)
                row.update()

    def _selected_task_changed(self,c,p):
        self._sync_row_selection()
        if c is not None and isinstance(c.data(Qt.UserRole+1),int): self.task_selected.emit(c.data(Qt.UserRole+1))
    def _context_menu(self,pos):
        if self.busy:
            InfoBar.info(tr('当前无法操作'), tr('队列、匹配扫描或下载进行中，完成后可查看任务操作'), parent=self, duration=3500)
            return
        it=self.list.itemAt(pos); i=it.data(Qt.UserRole+1) if it else None
        if isinstance(i,int): self.action_requested.emit(i,'menu')
        else: InfoBar.info(tr('没有可操作的任务'), tr('请先选择一条任务后再打开更多操作'), parent=self, duration=3000)
    def action_menu(self,i):
        m=RoundMenu(parent=self)
        for text,a in [(tr('重试'),'retry'),(tr('跳过'),'skip'),(tr('查看日志'),'logs'),(tr('打开文件夹'),'folder'),(tr('任务详情 / 确认提交'),'details')]:
            x=Action(text,m); x.triggered.connect(lambda checked=False,v=a:self.action_requested.emit(i,v)); m.addAction(x)
        return m
    def model_menu_for(self,i):
        m=RoundMenu(tr('强制使用模型'),self)
        for model in self._catalog:
            x=Action(model,m); x.setData(model); x.triggered.connect(lambda checked=False,v=model:self.model_override_requested.emit(i,v)); m.addAction(x)
        x=Action(tr('恢复自动识别'),m); x.triggered.connect(lambda:self.model_override_requested.emit(i,'')); m.addAction(x); return m
