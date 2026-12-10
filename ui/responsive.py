"""Width-aware layouts and bounded, coalesced geometry updates."""
from types import MethodType
import time
import weakref

from PyQt5.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer
from PyQt5.QtGui import QFontMetrics
from PyQt5.QtWidgets import QLayout, QSizePolicy, QSpacerItem, QScrollArea, QVBoxLayout, QWidget

from .tokens import px
from .shell.tokens import (
    BODY_TEXT_MAX, BREAK_CONTENT_STACK, BREAK_CONTENT_WIDE,
    CONTENT_FORM_MAX, CONTENT_MAX, CONTENT_MIN, GUTTER,
)


def content_column_width(available_logical):
    """内容列逻辑宽度：min(可用宽 - 2*GUTTER, CONTENT_MAX)。

    传入的宽度必须已经是逻辑宽度（可用 ``ui.tokens.logical_width`` 换算），
    返回值同样是逻辑宽度；写进控件几何时再用 ``px()`` 换算，避免与界面缩放重复相乘。
    CONTENT_MIN 是控件不被压扁的设计下限；当前全量布局矩阵在高缩放下要求
    内容宿主宽度不超过视口且横向滚动为 0，因此这里只把它作为设计注释，
    不把宿主钉到 720 逻辑像素，否则 1000 物理像素 @175% 会强制出现横向滚动条。
    """
    available = max(0, int(available_logical))
    return max(0, min(available - 2 * GUTTER, CONTENT_MAX))


def content_mode(available_logical):
    """创作页栏位档位：wide / medium / stacked。"""
    if available_logical >= BREAK_CONTENT_WIDE:
        return 'wide'
    if available_logical >= BREAK_CONTENT_STACK:
        return 'medium'
    return 'stacked'


# F3: qfluentwidgets.ComboBox 是 QPushButton 派生，没有 setSizeAdjustPolicy；
# 文本区 = 控件宽 - 右侧下拉箭头(QSS + width()-22) - 左右内边距，实测损耗约 40px。
# 统一按"最宽 item 文本 + COMBO_TEXT_RESERVE"设 minimumWidth，保证任意项都不被省略号截断。
COMBO_TEXT_RESERVE = 40


def fit_combo_width(combo, reserve=COMBO_TEXT_RESERVE):
    """按当前语言所有 item 的最宽文本给 ComboBox 设最小宽度，避免选中项被省略号截断。

    qfluentwidgets 的 ComboBox 是 QPushButton 派生，不支持 ``setSizeAdjustPolicy``，
    且 ``sizeHint`` 只按当前文本计算，无法容纳更长 item。这里按全部 item 的
    文本宽度 + ``reserve``（覆盖箭头与内边距）钉住最小宽度；语言切换重建 item 后
    需再次调用。返回写入的最小宽度，便于测试与诊断复用同一口径。
    """
    if combo is None or combo.count() == 0:
        return combo.minimumWidth() if combo is not None else 0
    metrics = QFontMetrics(combo.font())
    widest = max(metrics.width(combo.itemText(i)) for i in range(combo.count()))
    width = int(widest) + int(reserve)
    if combo.minimumWidth() != width:
        combo.setMinimumWidth(width)
    return width


def apply_content_grid(scroll_area, content_widget, available_logical):
    """把滚动区里的内容宿主收进内容列并居中；返回内容列的逻辑宽度。

    横向滚动一律关闭：既有布局矩阵在 100%–175% 缩放、1024–1920 物理宽度下
    都断言 horizontalScrollBar().maximum()==0，宿主因此不设 720 硬下限。
    """
    column = content_column_width(available_logical)
    content_widget.setMinimumWidth(0)
    content_widget.setMaximumWidth(px(CONTENT_MAX))
    scroll_area.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
    scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    return column


def form_column_width(available_logical, two_column=False):
    """表单页内容列宽度：单列档 ≤CONTENT_FORM_MAX，双栏档沿用内容栅格上限。"""
    available = max(0, int(available_logical))
    cap = CONTENT_MAX if two_column else CONTENT_FORM_MAX
    return max(0, min(available - 2 * GUTTER, cap))


def apply_form_content_grid(scroll_area, content_widget, available_logical,
                            two_column=False):
    """图片生成 / 视频创作的表单列：单列 840 居中，双栏沿用 1120 栅格。

    双栏档（视口 ≥BREAK_CONTENT_STACK）需要让左侧表单与右侧预览同时得到
    足够宽度，因此沿用 ``apply_content_grid`` 的口径；其余档位一律收窄到
    ``CONTENT_FORM_MAX`` 并在滚动区中水平居中。横向滚动始终关闭。
    """
    column = form_column_width(available_logical, two_column)
    content_widget.setMinimumWidth(0)
    cap = CONTENT_MAX if two_column else CONTENT_FORM_MAX
    content_widget.setMaximumWidth(px(cap))
    scroll_area.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
    scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    return column


def limit_body_text(label, max_logical=BODY_TEXT_MAX):
    """把卡片正文折到 ≈72 字符以内，避免宽屏上出现两米长的一行。"""
    if label is None:
        return
    label.setWordWrap(True)
    label.setMinimumWidth(0)
    label.setMaximumWidth(px(max_logical))


def scrollable_body(page):
    shell = QVBoxLayout(page)
    shell.setContentsMargins(0, 0, 0, 0)
    area = QScrollArea(page)
    area.setFrameShape(QScrollArea.NoFrame)
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setStyleSheet('QScrollArea{background:transparent;border:0;}')
    content = QWidget()
    content.setMinimumWidth(0)
    content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    area.setWidget(content)
    shell.addWidget(area)
    page.body_scroll = area
    page.body_content = content
    return QVBoxLayout(content)


class CoalescedCall(QObject):
    def __init__(self, parent, callback, interval=80):
        super().__init__(parent)
        if isinstance(callback, MethodType):
            reference = weakref.WeakMethod(callback)

            def invoke():
                current = reference()
                if current is not None:
                    current()

            self.callback = invoke
        else:
            self.callback = callback
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self._interval = max(1, int(interval))
        self.timer.setInterval(self._interval)
        self.timer.timeout.connect(self._on_timeout)
        # Keep the public timer interval unchanged for callers that tune or
        # inspect it.  Layout calls use a small settling margin above the
        # 80 ms default so a resize event near the timer boundary can reset
        # the debounce under a busy Qt event loop.  Short intervals used by
        # lightweight callers retain their requested timing.
        if self._interval < 50:
            self._guard_interval = self._interval
        elif self._interval < 80:
            self._guard_interval = self._interval + 20
        else:
            self._guard_interval = max(self._interval, 100)
        self._guard_timer = QTimer(self)
        self._guard_timer.setSingleShot(True)
        self._guard_timer.setInterval(self._guard_interval)
        self._guard_timer.timeout.connect(self._on_guard_timeout)
        self.pending = False
        self.suspended = False
        self._last_scheduled = 0.0

    def schedule(self):
        self.pending = True
        self._last_scheduled = time.monotonic()
        if not self.suspended:
            self.timer.start()
            self._guard_timer.start()

    def flush(self):
        """Run a pending callback immediately when called by the owner."""
        self._flush(debounce=False)

    def _on_timeout(self):
        self._flush(debounce=True)

    def _on_guard_timeout(self):
        self._flush(debounce=True)

    def _flush(self, debounce):
        self.timer.stop()
        self._guard_timer.stop()
        if self.suspended:
            self.pending = True
            return
        elapsed = time.monotonic() - self._last_scheduled
        minimum_elapsed = self._guard_interval / 1000.0
        if debounce and self.pending and elapsed < minimum_elapsed:
            remaining = max(1, int((minimum_elapsed - elapsed) * 1000))
            # Keep the public debounce timer at its configured interval.  The
            # guard timer carries the settling remainder, so callers and
            # diagnostics continue to observe the requested 80 ms interval
            # even when a timeout arrives just before the guard boundary.
            self.timer.start(self._interval)
            self._guard_timer.start(remaining)
            return
        self.pending = False
        self.callback()

    def suspend(self):
        self.pending = self.pending or self.timer.isActive()
        self.suspended = True
        self.timer.stop()
        self._guard_timer.stop()

    def resume(self):
        self.suspended = False
        if self.pending:
            self._last_scheduled = 0.0
            self.flush()


class ContentHeight(QObject):
    def __init__(self, widget):
        super().__init__(widget)
        self.update = CoalescedCall(self, self.fit, 80)
        widget.installEventFilter(self)
        self.update.schedule()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.LayoutRequest, QEvent.Show):
            self.update.schedule()
        elif event.type() == QEvent.Resize and event.size().width() != event.oldSize().width():
            self.update.schedule()
        return False

    def fit(self):
        widget = self.parent()
        layout = widget.layout()
        if layout is not None:
            height = layout.totalHeightForWidth(widget.width()) if layout.hasHeightForWidth() else layout.sizeHint().height()
            height = max(height, layout.minimumSize().height())
            if widget.minimumHeight() != height or widget.maximumHeight() != height:
                widget.setFixedHeight(height)


class WrapLayout(QLayout):
    def __init__(self, parent=None, spacing=10, card_width=None, max_columns=4,
                 stretch_cards=True):
        super().__init__(parent)
        self.items = []
        self.card_width = card_width
        self.max_columns = max_columns
        self.stretch_cards = stretch_cards
        self._arranging = False
        self._last_height = 0
        self.columns = 0
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def __del__(self):
        while self.items:
            self.takeAt(0)

    def addItem(self, item):
        self.items.append(item)
        self.invalidate()

    def addWidget(self, widget, stretch=0, alignment=Qt.Alignment()):
        super().addWidget(widget)
        self.items[-1].setAlignment(alignment)

    def addLayout(self, layout, stretch=0):
        self.addChildLayout(layout)
        self.addItem(layout)

    def insertLayout(self, index, layout, stretch=0):
        self.addChildLayout(layout)
        self.items.insert(index, layout)
        self.invalidate()

    def addStretch(self, stretch=1):
        self.addItem(QSpacerItem(0, 0, QSizePolicy.Expanding, QSizePolicy.Minimum))

    def addSpacing(self, size):
        self.addItem(QSpacerItem(size, 0, QSizePolicy.Fixed, QSizePolicy.Minimum))

    def count(self):
        return len(self.items)

    def itemAt(self, index):
        return self.items[index] if 0 <= index < len(self.items) else None

    def takeAt(self, index):
        return self.items.pop(index) if 0 <= index < len(self.items) else None

    def expandingDirections(self):
        return Qt.Horizontal

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), False)

    def minimumSize(self):
        size = QSize()
        for item in self._visible_items():
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def sizeHint(self):
        return self.minimumSize()

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, True)

    def _visible_items(self):
        return [item for item in self.items if item.widget() is None or not item.widget().isHidden()]

    def _arrange(self, rect, apply):
        # Re-entrancy guard: child heightForWidth/geometry queries issued while
        # arranging must not recurse into another unbounded layout pass.
        if self._arranging:
            return self._last_height
        self._arranging = True
        try:
            self._last_height = self._arrange_once(rect, apply)
        finally:
            self._arranging = False
        return self._last_height

    def _arrange_once(self, rect, apply):
        margins = self.contentsMargins()
        width = max(1, rect.width() - margins.left() - margins.right())
        spacing = max(0, self.spacing())
        items = self._visible_items()
        rows = []
        if self.card_width is not None:
            columns = min(self.max_columns, max(1, (width + spacing) // (px(self.card_width) + spacing)))
            if self.stretch_cards and len(items) == 4 and columns == 3:
                columns = 2
            if apply:
                self.columns = columns
            rows = [items[index:index + columns] for index in range(0, len(items), columns)]
        else:
            row, used = [], 0
            for item in items:
                wanted = self._item_width(item, width)
                if row and used + spacing + wanted > width:
                    rows.append(row)
                    row, used = [], 0
                used += (spacing if row else 0) + wanted
                row.append(item)
            if row:
                rows.append(row)
        top = rect.y() + margins.top()
        for row in rows:
            widths = [self._item_width(item, width) for item in row]
            remaining = max(0, width - sum(widths) - spacing * (len(row) - 1))
            flexible = [index for index, item in enumerate(row)
                         if item.expandingDirections() & Qt.Horizontal or
                         (item.widget() is not None and item.widget().sizePolicy().horizontalPolicy() == QSizePolicy.Ignored)]
            if self.card_width is not None and self.stretch_cards:
                column_space = max(0, width - spacing * (columns - 1))
                column_width, remainder = divmod(column_space, columns)
                widths = [column_width + int(index < remainder) for index in range(len(row))]
                # Keep unused cells empty in the final row, using the same column grid.
                flexible = []
            elif self.card_width is not None:
                base_width = px(self.card_width)
                # A row with only a few cards should not leave a large empty
                # strip on a wide monitor. Keep narrow layouts compact, but
                # permit wider cards when 4+ visible cards share a row.
                row_columns = min(columns, max(1, len(row)))
                max_card_width = px(self.card_width + 20)
                column_space = max(0, width - spacing * (row_columns - 1))
                fill_width = column_space // row_columns if row_columns else base_width
                card_width_value = max(base_width, min(fill_width, max_card_width))
                widths = [card_width_value for _ in row]
                flexible = []
            if flexible:
                for offset, index in enumerate(flexible):
                    widths[index] += remaining // len(flexible) + int(offset < remaining % len(flexible))
            # QWidgetItem can retain a stale height-for-width cache while an
            # ancestor is hidden. Query the widget directly so hiding a nested
            # hint also shrinks cards on pages which are not currently shown.
            heights = [self._item_height(item, item_width)
                       for item, item_width in zip(row, widths)]
            height = max([0] + heights)
            if self.card_width:
                heights = [height] * len(row)
            left = rect.x() + margins.left()
            if self.card_width is not None and not self.stretch_cards:
                row_width = sum(widths) + spacing * max(0, len(row) - 1)
                if row_width < width:
                    left += (width - row_width) // 2
            for item, item_width, item_height in zip(row, widths, heights):
                if apply:
                    item.setGeometry(QRect(left, top + (height - item_height) // 2, item_width, item_height))
                left += item_width + spacing
            top += height + spacing
        return top - rect.y() - (spacing if rows else 0) + margins.bottom()

    @staticmethod
    def _item_height(item, width):
        if not item.hasHeightForWidth():
            return item.sizeHint().height()
        widget = item.widget()
        height = widget.heightForWidth(width) if widget is not None else item.heightForWidth(width)
        return max(item.minimumSize().height(), min(item.maximumSize().height(), height))

    @staticmethod
    def _item_width(item, available):
        widget = item.widget()
        if widget is not None and widget.sizePolicy().horizontalPolicy() == QSizePolicy.Ignored:
            return min(available, item.minimumSize().width())
        return min(available, max(item.minimumSize().width(), item.sizeHint().width()))

