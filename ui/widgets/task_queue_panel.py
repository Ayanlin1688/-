"""Task queue driven by scheduler snapshots."""
from PyQt5.QtCore import Qt, pyqtSignal
from core.task_manager import STATUS_TEXT, TERMINAL, ACTIVE
from core.i18n import tr

COLORS = {'已完成': '#67c23a', '生成中': '#409eff', '等待中': '#e6a23c', '失败': '#f56c6c',
          '重试中': '#e6a23c', '等待冷却': '#e6a23c',
          '重复': '#92929b', '提交待确认': '#e6a23c',
          '已取消': '#92929b', '已跳过': '#e6a23c', '已暂停': '#e6a23c', '上传中': '#409eff', '提交中': '#409eff', '下载中': '#409eff'}
from ..motion import StatusDot
from core.prompt_detector import short_model_name, SOURCE_TEXT
from core.model_catalog import builtin_models
from ..components.model_selector import usable, model_label

from PyQt5.QtWidgets import (QListWidget, QListWidgetItem, QGridLayout, QWidget, QVBoxLayout,
                             QHBoxLayout, QSizePolicy)
from qfluentwidgets import IconWidget, FluentIcon as FIF, RoundMenu, Action, PushButton, InfoBar

from .. import materials
from ..responsive import fit_combo_width
from ..tokens import px, RADIUS
from ..components.custom_widgets import BodyLabel, ComboBox, CaptionLabel, StrongBodyLabel, make_card
from ..components.empty_state import EmptyStateWidget

FILTER_KEYS = ['全部', '等待中', '生成中', '上传中', '提交中', '下载中', '重试中', '等待冷却',
               '已暂停', '已完成', '失败', '重复', '提交待确认', '已跳过', '已取消']


class TaskQueueRow(QWidget):
    """Fluent list row without a native checkbox or delegate text rendering."""

    def __init__(self, number: int, name: str, status: str, color: str, parent=None, model='', source='') -> None:
        super().__init__(parent)
        # U7-c：数据行最小高 38（px 随界面缩放），内容仍按自然高度排布，
        # 125%/150% 下两行（标题 + 模型）不会被固定高度裁切。
        self.setMinimumHeight(px(38))
        layout = QHBoxLayout(self)
        # 上下 5px：38px 行内仍留 28px 给「标题 + 模型」两行，
        # 100%/125%/150% 下均不会出现 1px 文字挤压。
        layout.setContentsMargins(10, 5, 10, 5)
        layout.setSpacing(8)
        dot = StatusDot(color, active=status in {'生成中', '上传中', '提交中', '下载中'})
        dot.setTextColor(color, color)
        layout.addWidget(dot)
        layout.addWidget(CaptionLabel(f"{number:02d}"))
        self.title = StrongBodyLabel(name)
        self.title.setMinimumWidth(0)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.title.setToolTip(name)
        labels = QVBoxLayout()
        labels.setSpacing(1)
        labels.addWidget(self.title)
        self.model_label = CaptionLabel(f'[{short_model_name(model)}]' + (f' · {source}' if source else '') if model else '')
        self.model_label.setStyleSheet('font-size:11px;')
        self.model_label.setMinimumWidth(0)
        self.model_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.model_label.setToolTip(model + '\n' + source)
        self.model_label.setVisible(bool(model))
        labels.addWidget(self.model_label)
        layout.addLayout(labels, 1)
        state = CaptionLabel(status)
        state.setTextColor(color, color)
        layout.addWidget(state)


class TaskGroupHeader(QWidget):
    def __init__(self, product, task_count, collapsed=False, parent=None):
        super().__init__(parent)
        # U7-c：分组头与任务行同一最小高，切主题时徽章底色随 token 重刷。
        self.setMinimumHeight(px(38))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(7)
        self.indicator = IconWidget(FIF.RIGHT_ARROW if collapsed else FIF.DOWN)
        self.indicator.setFixedSize(12, 12)
        self.title = StrongBodyLabel(product)
        self.count = CaptionLabel(f'{task_count} {tr("个任务")}')
        self.count.setObjectName('taskGroupCountBadge')
        self.count.setAlignment(Qt.AlignCenter)
        self.count.setFixedHeight(px(20))
        self.count.setMinimumWidth(px(20))
        self._apply_badge_style()
        materials.register_theme_callback(self._apply_badge_style)
        layout.addWidget(self.indicator)
        layout.addWidget(self.title, 1)
        layout.addWidget(self.count)

    def _apply_badge_style(self):
        """分组计数徽章：20px 高，填充与圆角只从 materials/token 取。"""
        try:
            fill = materials.rgba(materials.card_fill().getRgb())
            border = materials.rgba(materials.surface_border().getRgb())
            self.count.setStyleSheet(
                'background:%s; color:%s; border:1px solid %s; border-radius:%dpx; padding:0 %dpx;'
                % (fill, materials.palette()['text2'], border, px(6), px(6)))
        except RuntimeError:
            pass


class TaskQueuePanel(QWidget):
    task_selected = pyqtSignal(int)
    model_override_requested = pyqtSignal(int, str)
    reset_models_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._programmatic_selection = False
        self._catalog = builtin_models()
        self._default_model = ''
        self.models_editable = True
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 8, 0)
        root.setSpacing(10)
        # V18：标题与筛选/重置按钮同处一行、垂直居中，消除跨行基线漂移。
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        self.heading = StrongBodyLabel(tr('任务队列'))
        toolbar.addWidget(self.heading, 0, Qt.AlignVCenter)
        toolbar.addStretch(1)
        self.filter_box = ComboBox()
        self.filter_box.addItems([tr(key) for key in FILTER_KEYS])
        fit_combo_width(self.filter_box)
        toolbar.addWidget(self.filter_box, 0, Qt.AlignVCenter)
        self.reset_models_button = PushButton(FIF.SYNC, tr('重置模型识别'))
        self.reset_models_button.setToolTip(tr('全部重置为自动识别'))
        self.reset_models_button.clicked.connect(self.reset_models_requested)
        toolbar.addWidget(self.reset_models_button, 0, Qt.AlignVCenter)
        root.addLayout(toolbar)
        self.toolbar = toolbar
        self.list = QListWidget()
        self.list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.list.setSelectionMode(QListWidget.SingleSelection)
        self.list.setSpacing(2)
        self._apply_list_style()
        from ..materials import register_theme_callback
        register_theme_callback(self._refresh_list_style)
        self.list.currentItemChanged.connect(self._selection_color)
        self.list.currentItemChanged.connect(self._selected_task_changed)
        self.list.itemClicked.connect(self._item_clicked)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._show_model_menu)
        self.filter_box.currentTextChanged.connect(self._filter)
        root.addWidget(self.list, 1)
        # 空态：复用统一 EmptyStateWidget，替代裸空 QListWidget。
        # list 与信号链始终保留，只切换可见性；不重建控件，select_task/_filter 不受影响。
        self.empty_state = EmptyStateWidget(
            icon=FIF.FOLDER,
            title=tr('暂无任务'),
            caption=tr('选择分镜提示词目录后会自动扫描并匹配参考图'),
            parent=self, icon_size=40)
        self.empty_state.setObjectName('taskQueueEmptyPanel')
        # 基类没有「选择目录」业务入口，隐藏按钮避免出现无响应的死控件。
        self.empty_state.action_button.setVisible(False)
        root.addWidget(self.empty_state, 1)
        root.setAlignment(self.empty_state, Qt.AlignTop)
        # 基类空态默认隐藏：只有基类自己的 update_tasks([]) 才切换显示，
        # 子类 WorkspaceTaskTable 完全接管空态，不受此处默认态影响。
        self.empty_state.setVisible(False)
        self.list.setVisible(False)
        self._current_product = ''
        self._product_progress = (0, 0)
        self.current_product_label = CaptionLabel(tr('当前产品') + ' —')
        self.product_progress_label = CaptionLabel(tr('已完成产品') + ' 0/0')
        root.addWidget(self.current_product_label)
        root.addWidget(self.product_progress_label)
        grid = QGridLayout()
        grid.setSpacing(8)
        self.stat_labels = []
        self.stat_title_labels = []
        self._stat_title_keys = ['成功数', '进行中', '失败数', '跳过数']
        stats = [(tr('成功数'), "00", "#67c23a"), (tr('进行中'), "00", "#409eff"),
                 (tr('失败数'), "00", "#f56c6c"), (tr('跳过数'), "00", "#e6a23c")]
        for index, (title, value, color) in enumerate(stats):
            card = make_card()
            card.setFixedHeight(66)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 8, 12, 8)
            card_layout.setSpacing(3)
            label = CaptionLabel(title); label.setStyleSheet('font-size: 11px;')
            card_layout.addWidget(label)
            self.stat_title_labels.append((label, self._stat_title_keys[index]))
            number = StrongBodyLabel(value); number.setStyleSheet(f"color: {color}; font-size: 18px;")
            card_layout.addWidget(number)
            self.stat_labels.append(number)
            grid.addWidget(card, index // 2, index % 2)
        root.addLayout(grid)
        self._tasks = []
        self._task_items = {}
        self._group_items = {}
        self._collapsed = set()

    def _apply_list_style(self):
        th = materials.palette()
        # surface.card：列表容器底色与描边只从 materials token 取。
        bg = materials.rgba(materials.card_fill().getRgb())
        border = materials.rgba(th['border'])
        ar, ag, ab = th['accent_rgb']
        self.list.setStyleSheet(
            f"QListWidget {{ background: {bg}; border: 1px solid {border}; border-radius: {RADIUS['container']}px; }}"
            f"QListWidget::item {{ background: transparent; border-radius: {RADIUS['control']}px; }}"
            f"QListWidget::item:selected {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 rgba({ar},{ag},{ab},0.38),stop:1 rgba({ar},{ag},{ab},0.14)); }}"
        )
        # 6px 细滚动条：直接复用工作台任务表的唯一实现，避免第四份颜色副本。
        from .workspace_task_table import _thin_scrollbar_style
        self.list.verticalScrollBar().setStyleSheet(_thin_scrollbar_style())

    def _refresh_list_style(self):
        try:
            self._apply_list_style()
        except RuntimeError:
            pass

    def _filter(self, status):
        group_matches = {}
        for index, task in enumerate(self._tasks):
            current = tr(STATUS_TEXT.get(task.get('status', 'waiting'), '等待中'))
            matches = status == tr('全部') or current == status or (status == tr('生成中') and task.get('status') in ACTIVE)
            product = task.get('product', '')
            group_matches[product] = group_matches.get(product, False) or matches
            item = self._task_items.get(index)
            if item is not None:
                item.setHidden(not matches or (bool(product) and product in self._collapsed))
        for product, item in self._group_items.items():
            item.setHidden(not group_matches.get(product, False))

    def update_tasks(self, tasks):
        selected_item = self.list.currentItem()
        selected = selected_item.data(Qt.UserRole + 1) if selected_item is not None else None
        self._tasks = list(tasks)
        self._task_items = {}
        self._group_items = {}
        self.list.setVisible(bool(tasks))
        self.empty_state.setVisible(not tasks)
        self.list.blockSignals(True)
        self.list.clear()
        grouped_counts = {}
        for task in tasks:
            product = task.get('product', '')
            if product:
                grouped_counts[product] = grouped_counts.get(product, 0) + 1
        previous_product = None
        for index, task in enumerate(tasks):
            product = task.get('product', '')
            if product and product != previous_product:
                header_item = QListWidgetItem(self.list)
                header_item.setData(Qt.UserRole + 2, product)
                header = TaskGroupHeader(product, grouped_counts[product], product in self._collapsed)
                header_item.setSizeHint(header.sizeHint())
                self.list.setItemWidget(header_item, header)
                self._group_items[product] = header_item
            status = STATUS_TEXT.get(task.get('status', 'waiting'), '等待中')
            item = QListWidgetItem(self.list)
            item.setData(Qt.UserRole, status)
            item.setData(Qt.UserRole + 1, index)
            title = f'{product} / {task["prompt_name"]}' if product else task['prompt_name']
            number = task.get('product_task_index', index + 1) if product else index + 1
            model = task.get('model') or task.get('requested_model', '')
            source = task.get('model_source', '')
            source_label = tr('手动') if source == 'manual' else tr('自动') if source == 'auto' and model != self._default_model else ''
            row = TaskQueueRow(number, title, status, COLORS[status], model=model, source=source_label)
            item.setToolTip(title + '\n' + task.get('error', ''))
            item.setSizeHint(row.sizeHint())
            self.list.setItemWidget(item, row)
            self._task_items[index] = item
            previous_product = product
        self.list.blockSignals(False)
        if tasks:
            self.select_task(selected if isinstance(selected, int) and 0 <= selected < len(tasks) else 0)
        statuses = [t.get('status', 'waiting') for t in tasks]
        counts = [statuses.count('completed'), sum(s in ACTIVE for s in statuses),
                  statuses.count('failed'), statuses.count('skipped')]
        for label, value in zip(self.stat_labels, counts):
            label.setText(f'{value:02d}')
        product_tasks = {}
        for task in tasks:
            product_tasks.setdefault(task.get('product') or None, []).append(task)
        completed = sum(bool(rows) and all(row.get('status', 'waiting') in TERMINAL for row in rows)
                        for rows in product_tasks.values())
        self._product_progress = (completed, len(product_tasks))
        self.product_progress_label.setText(f'{tr("已完成产品")} {completed}/{len(product_tasks)}')
        self._filter(self.filter_box.currentText())

    def task_item(self, index):
        return self._task_items.get(index)

    def set_model_catalog(self, catalog, default_model):
        self._catalog = catalog
        self._default_model = default_model

    def set_models_editable(self, editable):
        self.models_editable = bool(editable)
        self.reset_models_button.setEnabled(editable)
        self.reset_models_button.setToolTip(
            tr('队列运行中，完成后可重置模型') if not editable else
            tr('全部重置为自动识别'))

    def model_menu_for(self, index):
        menu = RoundMenu(tr('强制使用模型'), self)
        for model, record in self._catalog.items():
            action = Action(model_label(record), menu)
            action.setData(model)
            action.setToolTip(record.get('description') or model)
            action.setEnabled(self.models_editable and usable(record))
            if not self.models_editable:
                action.setToolTip(tr('队列运行中，完成后可修改模型'))
            elif not usable(record):
                action.setToolTip(tr('该模型当前不可用，请同步模型或选择其他模型'))
            action.triggered.connect(lambda checked=False, value=model: self.model_override_requested.emit(index, value))
            menu.addAction(action)
        return menu

    def _show_model_menu(self, position):
        item = self.list.itemAt(position)
        index = item.data(Qt.UserRole + 1) if item is not None else None
        if not isinstance(index, int):
            InfoBar.info(tr('没有可操作的任务'), tr('请先选择一条任务后再修改模型'), parent=self, duration=3000)
            return
        if not self.models_editable:
            InfoBar.info(tr('当前无法修改模型'), tr('队列运行中，完成后可修改模型'), parent=self, duration=4000)
            return
        menu = RoundMenu(parent=self)
        menu.addMenu(self.model_menu_for(index))
        reset = Action(tr('恢复自动识别'), menu)
        reset.triggered.connect(lambda: self.model_override_requested.emit(index, ''))
        menu.addAction(reset)
        menu.exec(self.list.mapToGlobal(position))
        menu.deleteLater()

    def select_task(self, index):
        item = self._task_items.get(index)
        if item is not None:
            self._programmatic_selection = True
            try:
                self.list.setCurrentItem(item)
            finally:
                self._programmatic_selection = False

    def toggle_group(self, product):
        if product in self._collapsed:
            self._collapsed.remove(product)
        else:
            self._collapsed.add(product)
        item = self._group_items.get(product)
        if item is not None:
            row = self.list.itemWidget(item)
            row.indicator.setIcon(FIF.RIGHT_ARROW if product in self._collapsed else FIF.DOWN)
        self._filter(self.filter_box.currentText())

    def _item_clicked(self, item):
        product = item.data(Qt.UserRole + 2)
        if product:
            self.toggle_group(product)

    def _selected_task_changed(self, current, _previous):
        index = current.data(Qt.UserRole + 1) if current is not None else None
        if isinstance(index, int) and 0 <= index < len(self._tasks):
            product = self._tasks[index].get('product') or '未分组'
            self._current_product = product
            self.current_product_label.setText(f'{tr("当前产品")} {product}')
            if not self._programmatic_selection:
                self.task_selected.emit(index)

    def _selection_color(self, current, previous):
        from PyQt5.QtCore import Qt
        for item in (previous, current):
            if item is None:
                continue
            row = self.list.itemWidget(item)
            if row is None:
                continue
            color = "#ffffff" if item is current else COLORS.get(item.data(Qt.UserRole), '#92929b')
            dot = row.findChild(BodyLabel)
            if dot is not None:
                # Selection brightens text; keep the status dot's semantic hue.
                dot_color = COLORS.get(item.data(Qt.UserRole), color)
                dot.setTextColor(dot_color, dot_color)
            row.findChildren(CaptionLabel)[-1].setTextColor(color, color)

    def retranslate_ui(self):
        """语言切换后重建任务队列文案；任务条目与选中状态保持不变。"""
        try:
            index = self.filter_box.currentIndex()
            self.heading.setText(tr('任务队列'))
            self.filter_box.blockSignals(True)
            self.filter_box.clear()
            self.filter_box.addItems([tr(key) for key in FILTER_KEYS])
            fit_combo_width(self.filter_box)
            self.filter_box.setCurrentIndex(max(0, index))
            self.filter_box.blockSignals(False)
            self.reset_models_button.setText(tr('重置模型识别'))
            self.reset_models_button.setToolTip(
                tr('队列运行中，完成后可重置模型') if not self.models_editable else tr('全部重置为自动识别'))
            self.empty_state.set_texts(
                tr('暂无任务'), tr('选择分镜提示词目录后会自动扫描并匹配参考图'))
            for label, key in self.stat_title_labels:
                label.setText(tr(key))
            if self._current_product:
                self.current_product_label.setText(f'{tr("当前产品")} {self._current_product}')
            else:
                self.current_product_label.setText(tr('当前产品') + ' —')
            completed, total = self._product_progress
            self.product_progress_label.setText(f'{tr("已完成产品")} {completed}/{total}')
            for index_task, task in enumerate(self._tasks):
                item = self._task_items.get(index_task)
                if item is not None:
                    item.setData(Qt.UserRole, tr(STATUS_TEXT.get(task.get('status', 'waiting'), '等待中')))
            self._filter(self.filter_box.currentText())
        except RuntimeError:
            pass
