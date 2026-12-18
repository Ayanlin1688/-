"""Persisted task records and manual download recovery in a Fluent table."""
from datetime import datetime
import logging
import os
from pathlib import Path

from PyQt5.QtCore import Qt, pyqtSignal, QTimer, QSize, QRect, QItemSelectionModel
from PyQt5.QtGui import QBrush, QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import QApplication, QAbstractItemView, QHBoxLayout, QVBoxLayout, QWidget, QHeaderView, QTableWidgetItem, QLabel, QStyle, QStyleOptionButton, QStyleOptionViewItem, QSizePolicy
from ..responsive import CoalescedCall, WrapLayout, fit_combo_width, scrollable_body
from ..tokens import px
from ui import tokens as _tokens
from qfluentwidgets import CheckBox, ComboBox, InfoBar, LineEdit, PushButton, TableWidget, TableItemDelegate, TitleLabel, CaptionLabel, TransparentToolButton, IconWidget, StrongBodyLabel, setCustomStyleSheet, FluentIcon as FIF, getFont
from core.background import BackgroundJobs
from core.task_manager import STATUS_TEXT
from core.i18n import tr
from ..i18n_extra import install as _install_extra_i18n
_install_extra_i18n()
from ..i18n_helpers import retranslate_tree
from ..file_actions import open_local
from ..history_cleanup import DELETABLE_STATUSES, output_summary
from ..components.history_dialog import DeleteHistoryDialog
from ..components.empty_state import EmptyStateWidget
from ..components.studio_dialog import is_dialog_alive, safe_delete_dialog
from ..tokens import interface_scale
from .. import materials

HISTORY_DISPLAY_LIMIT = 100  # 历史页只渲染最近 N 条（页脚文案同步承诺）
HISTORY_ROW_HEIGHT = 40      # px() 基准：spec-v3811-visual TABLE_ROW_H（F2）
# F1：任务名列吸收剩余宽的下限。Phase1 未给独立 token，按裁决表 F1「Stretch(≥240)」落地。
TASK_NAME_MIN = px(240)


def _metric(name, base):
    """Resolve a Phase-1 metric token. The px(base) branch is only a
    pre-landing fallback for the parallel foundation change; once the token
    exists it is already interface-scaled and used verbatim."""
    value = getattr(_tokens, name, None)
    return px(base) if value is None else value


def _font_px(name, base):
    value = _tokens.FONT.get(name) if isinstance(getattr(_tokens, 'FONT', None), dict) else None
    return px(base) if value is None else value


def _radius_badge():
    radius = getattr(_tokens, 'RADIUS', {})
    return radius.get('badge', px(4)) if isinstance(radius, dict) else px(4)


def _css_color(value):
    """QColor -> Qt stylesheet rgba string (keeps alpha, no literal colors)."""
    color = QColor(value)
    return materials.rgba((color.red(), color.green(), color.blue()),
                          round(color.alpha() / 255, 3))


def _stamp(value):
    """时间戳单行化：'2026-09-22T10:01:00' → '09-22 10:01'（列宽友好，不折行）。"""
    text = str(value or '').replace('T', ' ')
    return text[5:16] if len(text) >= 16 else (text or '—')


class SelectionCheckBox(CheckBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        rules = 'CheckBox { min-width: 0px; }'
        setCustomStyleSheet(self, rules, rules)
        self.ensurePolished()

    def nextCheckState(self):
        self.setCheckState(Qt.Unchecked if self.checkState() == Qt.Checked else Qt.Checked)


class _TagCellHost(QWidget):
    """状态/类型胶囊的单元格宿主。

    Qt 会按 sizeHint 的高度把 setCellWidget 挂入的控件在行内再居中一次；
    若 sizeHint 只有胶囊的 20px，实际胶囊会被压到行中心下方 10px，
    与时间列 20px 行盒错开。这里把 sizeHint 高度钉到行高，消除二次居中。
    """

    def __init__(self, row_height, parent=None):
        super().__init__(parent)
        self._row_height = row_height
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setHeight(max(hint.height(), self._row_height))
        return hint


class HistoryItemDelegate(TableItemDelegate):
    """F1/F2：产品列徽章 + 任务名 elide + 完成时间统一行盒的自绘委托。"""

    BADGE_GLYPH_ROLE = Qt.UserRole + 11
    BADGE_COLOR_ROLE = Qt.UserRole + 12
    # 与 refresh_colors() 的 QTableView::item padding 同源。
    CELL_PAD_X = px(6)

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        column = index.column()
        if column in (3, 8):
            # These columns draw their content after the base delegate.  Clear
            # the native text here because QStyledItemDelegate.paint() calls
            # initStyleOption() again and would otherwise restore DisplayRole.
            option.text = ''
            option.icon = QIcon()
        elif column == 4:
            option.textElideMode = Qt.ElideRight
            width = max(1, option.rect.width() - 2 * self.CELL_PAD_X)
            option.text = QFontMetrics(option.font).elidedText(
                str(index.data() or ''), Qt.ElideRight, width)

    def updateEditorGeometry(self, editor, option, index):
        if index.column() == 0:
            editor.setGeometry(option.rect)
        else:
            super().updateEditorGeometry(editor, option, index)

    def _drawIndicator(self, painter, option, index):
        if index.column() != 0:
            super()._drawIndicator(painter, option, index)

    @classmethod
    def badge_rect(cls, option, index):
        """产品列类型徽章矩形（F1 断言：徽章两两不相交）。"""
        if index.column() != 3:
            return QRect()
        glyph = str(index.data(cls.BADGE_GLYPH_ROLE) or '')
        metrics = QFontMetrics(option.font)
        width = max(px(24), metrics.width(glyph) + 2 * _metric('BADGE_PAD_X', 8))
        height = _metric('BADGE_H', 20)
        return QRect(option.rect.left() + cls.CELL_PAD_X,
                     option.rect.center().y() - height // 2,
                     width, height)

    @staticmethod
    def time_line_rect(option):
        """F2：完成时间统一 TABLE_CELL_LINE_H(20) 行盒，右内距 CONTENT_INSET(16)。"""
        height = _metric('TABLE_CELL_LINE_H', 20)
        return QRect(option.rect.left(),
                     option.rect.center().y() - height // 2,
                     max(1, option.rect.width() - _metric('CONTENT_INSET', 16)),
                     height)

    def paint(self, painter, option, index):
        if index.column() == 0:
            # 既有契约：仅选择列屏蔽默认焦点框，其它列保持原样。
            option = QStyleOptionViewItem(option)
            option.state &= ~QStyle.State_HasFocus
            super().paint(painter, option, index)
            return
        if index.column() == 3:
            opt = QStyleOptionViewItem(option)
            full_text = str(index.data() or '')
            glyph = str(index.data(self.BADGE_GLYPH_ROLE) or '')
            color = QColor(str(index.data(self.BADGE_COLOR_ROLE) or '#8B5CF6'))
            opt.text = ''
            opt.icon = QIcon()
            super().paint(painter, opt, index)

            badge = self.badge_rect(opt, index)
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            radius = _radius_badge()
            painter.drawRoundedRect(badge, radius, radius)
            badge_font = QFont(opt.font)
            badge_font.setPixelSize(_font_px('micro', 11))
            badge_font.setBold(True)
            painter.setFont(badge_font)
            painter.setPen(QColor('#FFFFFF'))
            painter.drawText(badge, Qt.AlignCenter, glyph)

            # 徽章 ↔ 文字 ≥BADGE_GAP(8)；item 保留全名，仅绘制时 elide。
            text_x = badge.right() + _metric('BADGE_GAP', 8)
            text_w = max(1, opt.rect.right() - text_x - self.CELL_PAD_X)
            text_font = QFont(index.data(Qt.FontRole) or getFont(13))
            elided = QFontMetrics(text_font).elidedText(full_text, Qt.ElideRight, text_w)
            painter.setFont(text_font)
            painter.setPen(QColor(materials.palette()['text1']))
            painter.drawText(QRect(text_x, opt.rect.top(), text_w, opt.rect.height()),
                             Qt.AlignLeft | Qt.AlignVCenter, elided)
            painter.restore()
            return
        if index.column() == 4:
            opt = QStyleOptionViewItem(option)
            opt.displayAlignment = (opt.displayAlignment | Qt.AlignVCenter) if opt.displayAlignment else (
                Qt.AlignLeft | Qt.AlignVCenter)
            metrics = QFontMetrics(opt.font)
            opt.text = metrics.elidedText(
                str(index.data() or ''), Qt.ElideRight,
                max(1, opt.rect.width() - 2 * self.CELL_PAD_X))
            super().paint(painter, opt, index)
            return
        if index.column() == 8:
            opt = QStyleOptionViewItem(option)
            full_text = str(index.data() or '')
            opt.text = ''
            opt.icon = QIcon()
            super().paint(painter, opt, index)
            painter.save()
            painter.setFont(opt.font)
            painter.setPen(QColor(materials.palette()['text1']))
            painter.drawText(self.time_line_rect(opt), Qt.AlignRight | Qt.AlignVCenter, full_text)
            painter.restore()
            return
        option = QStyleOptionViewItem(option)
        option.displayAlignment = (option.displayAlignment | Qt.AlignVCenter) if option.displayAlignment else Qt.AlignVCenter
        super().paint(painter, option, index)


class HistoryTable(TableWidget):
    """History table with HIG row navigation: Up/Down and Home/End."""

    def keyPressEvent(self, event):
        row = self.currentRow()
        count = self.rowCount()
        key = event.key()
        if key in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_End) and count:
            if key == Qt.Key_Up:
                row = max(0, row - 1)
            elif key == Qt.Key_Down:
                row = min(count - 1, row + 1 if row >= 0 else 0)
            elif key == Qt.Key_Home:
                row = 0
            else:
                row = count - 1
            column = max(0, self.currentColumn())
            flags = QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows
            self.setCurrentCell(row, column, flags)
            item = self.item(row, column)
            if item is not None:
                self.scrollToItem(item)
            event.accept()
            return
        super().keyPressEvent(event)


class SelectionHeader(QHeaderView):
    def __init__(self, parent):
        super().__init__(Qt.Horizontal, parent)
        self.checkBox = SelectionCheckBox(self.viewport())
        option = QStyleOptionButton()
        option.initFrom(self.checkBox)
        indicator = self.checkBox.style().subElementRect(QStyle.SE_CheckBoxIndicator, option, self.checkBox)
        self._checkbox_size = indicator.size() + QSize(2, 2)
        self.checkBox.setFixedSize(self._checkbox_size)
        self.checkBox.setTristate(True)
        self.checkBox.setToolTip(tr('全选当前显示且可删除的记录'))
        self.sectionResized.connect(self._position)
        self.sectionMoved.connect(self._position)
        self.geometriesChanged.connect(self._position)

    def setDefaultSectionSize(self, size):
        """Scale the default without resetting the fixed selection column."""
        selection_width = self.sectionSize(0) if self.count() else None
        super().setDefaultSectionSize(size)
        if (selection_width is not None
                and self.sectionResizeMode(0) == QHeaderView.Fixed):
            self.resizeSection(0, selection_width)

    def _position(self, *_):
        visible = self.count() > 0 and not self.isSectionHidden(0)
        self.checkBox.setVisible(visible)
        if not visible:
            return
        width = min(round(self._checkbox_size.width() * interface_scale()), self.sectionSize(0))
        height = min(round(self._checkbox_size.height() * interface_scale()), self.viewport().height())
        self.checkBox.setFixedSize(width, height)
        self.checkBox.move(self.sectionViewportPosition(0) + (self.sectionSize(0) - width) // 2,
                           (self.viewport().height() - height) // 2)

    def refresh_interface_scale(self):
        self._position()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position()

    def scrollContentsBy(self, horizontal, vertical):
        super().scrollContentsBy(horizontal, vertical)
        self._position()


class _HistoryActionHost(QWidget):
    """绘制历史操作列，并在访问按钮或需要交互时再创建真实按钮。"""

    def __init__(self, page, task, parent=None):
        super().__init__(parent)
        self._page = page
        self._task = dict(task)
        self._materialized_action = None
        self._hover_index = -1
        self.setObjectName('historyActionHost')
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        _, spacing = self._page._action_specs(self._task)
        if spacing is not None:
            layout.setSpacing(spacing)
        self._refresh_accessibility()

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setHeight(max(hint.height(), px(HISTORY_ROW_HEIGHT)))
        return hint

    def _refresh_accessibility(self):
        specs, _ = self._page._action_specs(self._task)
        self.setAccessibleName('；'.join(spec[2] for spec in specs))
        self.setToolTip('；'.join(spec[2] for spec in specs))

    def _button_rects(self):
        specs, _spacing = self._page._action_specs(self._task)
        if not specs:
            return []
        spacing = max(0, self.layout().spacing())
        margins = self.layout().contentsMargins()
        icon_size = min(px(32), max(1, self.height() - margins.top() - margins.bottom()))
        total = len(specs) * icon_size + max(0, len(specs) - 1) * spacing
        x = max(margins.left(), (self.width() - total) // 2)
        y = max(margins.top(), (self.height() - icon_size) // 2)
        return [QRect(x + index * (icon_size + spacing), y, icon_size, icon_size)
                for index in range(len(specs))]

    def _materialize(self):
        if self._materialized_action is not None:
            return self._materialized_action
        action = self._page._build_actions(self._task)
        self._materialized_action = action
        self.layout().addWidget(action)
        action.show()
        self.update()
        return action

    def _drop_materialized(self):
        action = self._materialized_action
        if action is None:
            return
        self.layout().removeWidget(action)
        action.setParent(None)
        action.deleteLater()
        self._materialized_action = None

    def set_task(self, task):
        self._task = dict(task)
        if self._materialized_action is not None:
            self._drop_materialized()
            self._materialize()
        else:
            _, spacing = self._page._action_specs(self._task)
            if spacing is not None:
                self.layout().setSpacing(spacing)
            self._refresh_accessibility()
            self.update()

    def set_recovery_busy(self, busy):
        if self._materialized_action is None:
            self._refresh_accessibility()
            self.update()
            return
        for button in self._materialized_action.findChildren(TransparentToolButton):
            if button.toolTip() in {tr('处理待确认提交'),
                                    tr('待确认弹窗打开中，请先完成或关闭当前核对')}:
                button.setEnabled(not busy)
                button.setToolTip(
                    tr('待确认弹窗打开中，请先完成或关闭当前核对') if busy else
                    tr('处理待确认提交'))

    def findChild(self, cls, name='', options=Qt.FindChildrenRecursively):
        self._materialize()
        return super().findChild(cls, name, options)

    def findChildren(self, cls, name='', options=Qt.FindChildrenRecursively):
        self._materialize()
        return super().findChildren(cls, name, options)

    def mouseMoveEvent(self, event):
        if self._materialized_action is not None:
            super().mouseMoveEvent(event)
            return
        index = next((i for i, rect in enumerate(self._button_rects())
                      if rect.contains(event.pos())), -1)
        self._hover_index = index
        specs, _ = self._page._action_specs(self._task)
        self.setToolTip(specs[index][2] if 0 <= index < len(specs) else '')
        self.setCursor(Qt.PointingHandCursor if index >= 0 else Qt.ArrowCursor)
        self.update()

    def leaveEvent(self, event):
        self._hover_index = -1
        self._refresh_accessibility()
        self.unsetCursor()
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if self._materialized_action is not None:
            super().mousePressEvent(event)
            return
        if event.button() == Qt.LeftButton:
            specs, _ = self._page._action_specs(self._task)
            for index, rect in enumerate(self._button_rects()):
                if rect.contains(event.pos()):
                    _icon, _name, _tooltip, enabled, callback = specs[index]
                    if enabled:
                        callback()
                    event.accept()
                    return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        if self._materialized_action is not None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        specs, _ = self._page._action_specs(self._task)
        for index, rect in enumerate(self._button_rects()):
            if index == self._hover_index:
                painter.fillRect(rect.adjusted(1, 1, -1, -1),
                                 QColor(128, 128, 128, 28))
            icon, _name, _tooltip, enabled, _callback = specs[index]
            icon.icon().paint(painter, rect, Qt.AlignCenter,
                              QIcon.Normal if enabled else QIcon.Disabled)
        painter.end()


class HistoryPage(QWidget):
    redownload_requested = pyqtSignal(object)
    resolve_requested = pyqtSignal(object)
    batch_resolve_requested = pyqtSignal(object)
    regenerate_requested = pyqtSignal(object)
    create_requested = pyqtSignal()
    delete_requested = pyqtSignal(object, bool)
    view_ecommerce_group = pyqtSignal(str)
    view_replica_project = pyqtSignal(str)
    ecommerce_delete_requested = pyqtSignal(list)
    clean_cache_requested = pyqtSignal()

    def __init__(self, log_callback, config_manager, parent=None):
        super().__init__(parent)
        self.setObjectName('historyPage')
        self.log_callback = log_callback
        self.config_manager = config_manager
        self._recovery_busy = False
        self._maintenance_busy = False
        self._selected_ids = set()
        hidden_replica_ids = config_manager.config.get('history_hidden_replica_ids', [])
        if not isinstance(hidden_replica_ids, (list, tuple, set)):
            hidden_replica_ids = []
        self._hidden_replica_ids = {str(value) for value in hidden_replica_ids if value}
        self._all_records = []
        self.jobs = BackgroundJobs(self)
        root = scrollable_body(self); root.setContentsMargins(26, 16, 26, 20); root.setSpacing(16)
        header = WrapLayout()
        from ..shell.page_header import PageHeader
        self.page_header = PageHeader(
            title=tr('任务历史'),
            caption=tr('查看生成记录 · 重新下载会沿用 task_id，不重复提交'))
        self.title_label = self.page_header.title_label
        self.caption_label = self.page_header.caption_label
        header.addWidget(self.page_header, 1); header.addStretch(1)
        self.search_edit = LineEdit()
        self.search_edit.setPlaceholderText(tr('搜索任务名 / 产品 / 模型'))
        self.search_edit.setFixedHeight(px(34))
        self.search_edit.setMinimumWidth(px(180))
        self.search_edit.setMaximumWidth(px(280))
        self.search_edit.textChanged.connect(lambda *_: self._filter(self.filter_box.currentText()))
        header.addWidget(self.search_edit)
        self.filter_box = ComboBox(); self.filter_box.addItems([tr('全部状态'), tr('等待中'), tr('生成中'), tr('上传中'), tr('提交中'), tr('下载中'), tr('重试中'), tr('等待冷却'), tr('已暂停'), tr('已完成'), tr('失败'), tr('重复'), tr('提交待确认'), tr('已取消'), tr('已跳过'), tr('部分完成')]); fit_combo_width(self.filter_box); self.filter_box.setFixedHeight(32); header.addWidget(self.filter_box)
        self.type_filter_box = ComboBox(); self.type_filter_box.addItems([tr('全部类型'), tr('自动化视频'), tr('图片生成'), tr('视频制作'), tr('电商图制作'), tr('爆款复刻')]); fit_combo_width(self.type_filter_box); self.type_filter_box.setFixedHeight(32); header.addWidget(self.type_filter_box)
        self.open_button = PushButton(FIF.FOLDER, tr('打开输出文件夹'))
        self.open_button.clicked.connect(self.open_output)
        self.batch_resolve_button = PushButton(FIF.INFO, tr('批量处理待确认提交'))
        self.batch_resolve_button.setToolTip(tr('当前没有待确认提交'))
        self.batch_resolve_button.clicked.connect(self._request_batch_resolve)
        header.addWidget(self.batch_resolve_button)
        header.addWidget(self.open_button)
        # F6：批量删除/清理缓存并入同一 WrapLayout，≥1280 单行、<1280 自动折到第二行，
        # 不隐藏任何按钮（保留测试可见性与信号契约），仅靠流式布局实现断点换行。
        self.delete_button = PushButton(FIF.DELETE, tr('批量删除（0）'))
        self.delete_button.setObjectName('historyBatchDelete')
        self.delete_button.setAccessibleName(tr('删除已选中的 0 项'))
        self.delete_button.clicked.connect(self._request_delete)
        self.clean_cache_button = PushButton(FIF.SYNC, tr('清理缓存'))
        self.clean_cache_button.setToolTip(tr('清理输出、参考图目录及临时目录中超过1天的缓存；保留视频和参考图片'))
        self.clean_cache_button.clicked.connect(self.clean_cache_requested.emit)
        header.addWidget(self.delete_button)
        header.addWidget(self.clean_cache_button)
        root.addLayout(header)
        # 高保真筛选胶囊：全部 / 视频 / 图片 / 电商 / 复刻。
        from ..components import filter_pill as hf
        # F6：页签从单行 QHBoxLayout 改为 WrapLayout——窄屏自动换行而非裁切，
        # 所有页签始终可达（"可滚到最后一项"由换行保证），无需遮罩即可避免裁切。
        pills_row = WrapLayout(spacing=px(8))
        self.type_pills = {}
        for label, value in (
                (tr('全部'), tr('全部类型')),
                (tr('视频'), tr('自动化视频')),
                (tr('图片'), tr('图片生成')),
                (tr('电商'), tr('电商图制作')),
                (tr('复刻'), tr('爆款复刻'))):
            button = hf.pill(label)
            button.clicked.connect(lambda checked=False, v=value: self._select_type_pill(v))
            self.type_pills[value] = button
            pills_row.addWidget(button)
        root.addLayout(pills_row)
        columns = ['', tr('序号'), tr('类型'), tr('产品'), tr('任务名'), tr('模型'), tr('状态'), tr('提交时间'), tr('完成时间'), tr('文件大小'), tr('操作')]
        self.table = HistoryTable()
        self.table.setObjectName('historyTaskTable')
        self.table.setItemDelegate(HistoryItemDelegate(self.table))
        self.selection_header = SelectionHeader(self.table)
        self.table.setHorizontalHeader(self.selection_header)
        self.select_all = self.selection_header.checkBox
        self.select_all.stateChanged.connect(self._select_all)
        self.table.setColumnCount(len(columns)); self.table.setHorizontalHeaderLabels(columns)
        # 对齐规范：产品/任务名/模型左、提交/完成/大小右、其余居中（与数据行一致）。
        for column in range(len(columns)):
            header_item = self.table.horizontalHeaderItem(column)
            if header_item is None:
                continue
            if column in (3, 4, 5):
                header_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            elif column in (7, 8, 9):
                header_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            else:
                header_item.setTextAlignment(Qt.AlignCenter)
        # 卡片化列表：关闭原生边框/网格/行号列，避免出现白色残留块与文字叠影。
        self.table.setBorderVisible(False); self.table.setBorderRadius(14)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setIconSize(QSize(px(32), px(32)))
        self.table.setEditTriggers(self.table.NoEditTriggers)
        self.table.setWordWrap(False)  # 单行显示：长内容截断而不折行（行高由 HISTORY_ROW_HEIGHT 统一）
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setMinimumSectionSize(px(44))
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setDefaultSectionSize(px(HISTORY_ROW_HEIGHT))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self._selection_scale = interface_scale()
        self.table.setColumnWidth(0, px(92))
        # F6：表格水平撑满内容区（此前 sizeHint 把它钉在 640，列宽与断点判断失真）。
        self.table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.table.setMinimumWidth(0)
        self.table.setMinimumHeight(240)
        self._column_relayout = CoalescedCall(self, self._fit_columns)
        root.addWidget(self.table, 1)
        self.empty_view = self._build_empty_view()
        root.addWidget(self.empty_view, 1)
        self.footer = QWidget(); footer_row = WrapLayout(self.footer); footer_row.setContentsMargins(2, 0, 2, 0)
        self.footer_left = CaptionLabel(''); footer_row.addWidget(self.footer_left); footer_row.addStretch(1)
        from core.version import APP_VERSION
        self.footer_right = CaptionLabel(tr('显示最近 100 条') + f' · v{APP_VERSION}'); footer_row.addWidget(self.footer_right)
        root.addWidget(self.footer)
        self.filter_box.currentTextChanged.connect(self._filter)
        self.type_filter_box.currentTextChanged.connect(lambda *_: self._filter(self.filter_box.currentText()))
        self.refresh_records()
        self.refresh_colors()
        materials.register_theme_callback(self.refresh_colors)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, '_column_relayout'):
            self._column_relayout.schedule()

    def refresh_interface_scale(self):
        scale = interface_scale()
        if self._selection_scale != scale:
            self._selection_scale = scale
        self.table.horizontalHeader().setMinimumSectionSize(px(44))
        self.table.verticalHeader().setDefaultSectionSize(px(HISTORY_ROW_HEIGHT))
        # F2：缩放后同步胶囊宿主的 sizeHint，避免行高变化引发二次居中。
        for row in range(self.table.rowCount()):
            for column in (2, 6):
                host = self.table.cellWidget(row, column)
                if isinstance(host, _TagCellHost):
                    host._row_height = px(HISTORY_ROW_HEIGHT)
                    host.updateGeometry()
        self._column_relayout.schedule()

    def _fit_columns(self):
        # F6：断点用窗口逻辑宽度（viewport 受列宽反馈影响，不适合作断点基准）。
        # 列索引：3=产品 4=任务名 5=模型 8=完成时间（见 columns 定义）。
        from ui.tokens import logical_width
        window_logical = logical_width(self.window().width() if self.window() else self.width())
        hide_finished = window_logical < 1280        # <1280 隐藏「完成时间」
        hide_product = window_logical < 1024         # <1024 再隐藏「产品」
        for index, hidden in ((8, hide_finished), (3, hide_product)):
            if self.table.isColumnHidden(index) != hidden:
                self.table.setColumnHidden(index, hidden)

        # F6：强制表格横向撑满内容区（此前 sizeHint 把 table 钉在 640，列宽反馈卡死）。
        margins = self.layout().contentsMargins()
        page_avail = max(320, self.width() - margins.left() - margins.right())
        if self.table.minimumWidth() != page_avail:
            self.table.setMinimumWidth(page_avail)
        # viewport().width() 是列宽反馈值（设列宽会反向改变它），不能作分配基准；
        # 用稳定的页面可用宽减去垂直滚动条预留（px(16)），保证列宽总和 < 可视宽、横滚为 0。
        avail = max(320, page_avail - px(16))

        base = [px(value) for value in (92, 72, 76, 120, 180, 120, 110, 166, 166, 100, 160)]
        # F1：类型/产品/任务名最小值来自 Phase1 token；断点数值保持原样。
        base[2] = max(base[2], _metric('COL_TYPE_MIN', 96))
        base[3] = max(base[3], _metric('COL_PRODUCT_MIN', 120))
        base[4] = max(base[4], TASK_NAME_MIN)
        # F6 回归修复：第 0 列（选择列）宽度由用户手调决定，resize 不得重置。
        # 对齐 F6 前 widths[0] = columnWidth(0) 语义；构造时已置 px(92) 作默认。
        base[0] = self.table.columnWidth(0)
        visible = [i for i in range(len(base)) if not self.table.isColumnHidden(i)]
        floors = {0: px(60), 1: px(44), 2: _metric('COL_TYPE_MIN', 96),
                  3: _metric('COL_PRODUCT_MIN', 120), 4: TASK_NAME_MIN,
                  5: px(56), 6: px(56), 7: px(80), 8: px(80), 9: px(52), 10: px(96)}
        # F6 无横滚优先：所有下限（含第 0 列用户宽度）相加超过可用宽时，
        # 只放宽任务名列下限；类型/产品下限与 1280/1024 断点保持不变。
        if sum(floors.values()) + max(0, base[0] - floors[0]) > avail:
            floors[4] = TASK_NAME_MIN // 2
        widths = {i: base[i] for i in visible}
        # 收缩到可用宽（优先压文本/时间列，保留各列可读下限）。
        deficit = sum(widths.values()) - avail
        if deficit > 0:
            for index in (4, 3, 8, 7, 5, 6, 9, 2, 1, 10):
                if index not in widths or deficit <= 0:
                    continue
                take = min(deficit, max(0, widths[index] - floors[index]))
                widths[index] -= take
                deficit -= take
        # 任务名列（4）吸收剩余宽（Stretch）。
        remainder = avail - sum(widths.values())
        if remainder > 0 and 4 in widths:
            widths[4] += remainder
        # 极端窄窗仍超宽时按比例再压，杜绝横向滚动条；第 0 列（选择列）
        # 是用户手调宽度，跳过不压，与上面保留语义一致。
        overflow = sum(widths.values()) - avail
        if overflow > 0:
            for index in sorted((i for i in widths if i != 0),
                                key=lambda i: widths[i], reverse=True):
                cut = min(max(0, widths[index] - floors[index]), overflow)
                if cut > 0:
                    widths[index] -= cut
                    overflow -= cut
                if overflow <= 0:
                    break
        for index, width in widths.items():
            if self.table.columnWidth(index) != width:
                self.table.setColumnWidth(index, width)

    def _build_empty_view(self):
        """Four-piece empty state: icon, title, caption and a real action."""
        view = EmptyStateWidget(
            FIF.HISTORY,
            tr('暂无历史记录'),
            tr('完成的任务会显示在这里，可先到工作台开始创作'),
            tr('去工作台创建任务'),
            action_slot=lambda: self.create_requested.emit())
        view.setObjectName('historyEmptyState')
        self.empty_action = view.action_button
        return view

    @staticmethod
    def _type_glyph(task):
        """F1：类型徽章字形与颜色（delegate 自绘与缩略图共用同一来源）。"""
        if HistoryPage._is_replica(task):
            return '复', '#8B5CF6'
        if HistoryPage._is_ecommerce(task):
            return '电', '#F59E0B'
        if HistoryPage._is_manual_image(task):
            return '图', '#2563EB'
        if HistoryPage._is_manual_video(task):
            return '视', '#0D9488'
        return '视', '#3B82F6'

    @staticmethod
    def _thumbnail_icon(task):
        """圆角类型缩略方块：保留给既有调用方，表格内已由 delegate 绘制徽章。"""
        glyph, color = HistoryPage._type_glyph(task)
        size = 32
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QBrush(QColor(color)))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(0, 0, size, size, 8, 8)
        font = QFont()
        font.setPixelSize(14)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor('#FFFFFF'))
        painter.drawText(pixmap.rect(), Qt.AlignCenter, glyph)
        painter.end()
        return QIcon(pixmap)

    @staticmethod
    def _tag_colors(status):
        """状态胶囊配色：与样张一致的浅底深字标签（全程 rgba，避免颜色字面量）。"""
        mapping = {
            'completed': ('rgba(52,199,89,0.16)', 'rgba(30,140,70,1)'),
            'duplicate': ('rgba(139,92,246,0.14)', 'rgba(124,80,230,1)'),
            'failed': ('rgba(239,68,68,0.14)', 'rgba(200,55,55,1)'),
            'submission_unknown': ('rgba(240,169,59,0.18)', 'rgba(170,110,25,1)'),
            'ec_partial': ('rgba(240,169,59,0.18)', 'rgba(170,110,25,1)'),
            'ec_running': ('rgba(74,141,255,0.15)', 'rgba(52,110,210,1)'),
            'cancelled': ('rgba(122,130,148,0.14)', 'rgba(105,113,130,1)'),
            'skipped': ('rgba(122,130,148,0.14)', 'rgba(105,113,130,1)'),
        }
        return mapping.get(status, ('rgba(74,141,255,0.15)', 'rgba(52,110,210,1)'))

    def _ecommerce_records(self):
        store = self.config_manager.ecommerce_store()
        groups = store.list_groups(limit=100)
        result = []
        terminal = {'succeeded', 'partial', 'failed', 'cancelled'}
        for group in groups:
            config = group.get('config') if isinstance(group.get('config'), dict) else {}
            totals = group.get('totals') if isinstance(group.get('totals'), dict) else {}
            count_config = (group.get('manifest') if isinstance(group.get('manifest'), dict) else {})
            carousel = totals.get('carousel_count', count_config.get('carousel_count', config.get('carousel_count', 0)))
            detail = totals.get('detail_count', count_config.get('detail_count', config.get('detail_count', 0)))
            names = [platform.get('name') for platform in group.get('platforms', [])
                     if isinstance(platform, dict) and platform.get('name')]
            items = store.list_items(group.get('group_id', ''))
            size_bytes = 0
            for item in items:
                path = item.get('file_path')
                if item.get('status') != 'succeeded' or not path:
                    continue
                try:
                    size_bytes += os.path.getsize(path)
                except OSError:
                    pass
            status = group.get('status')
            mapped_status = {
                'succeeded': 'completed', 'partial': 'ec_partial', 'failed': 'failed',
                'analyzing': 'ec_running', 'generating': 'ec_running', 'cancelled': 'cancelled',
            }.get(status, 'ec_running')
            created = self._iso_timestamp(group.get('created_at'))
            finished = self._iso_timestamp(group.get('updated_at')) if status in terminal else ''
            image_model = config.get('image_model') or count_config.get('image_model', '')
            analysis_model = config.get('analysis_model') or count_config.get('analysis_model', '')
            result.append(dict(
                kind='ec', local_id='ec:' + str(group.get('group_id', '')),
                group_id=group.get('group_id', ''), group_status=status,
                product=group.get('product_name') or '',
                prompt_name='、'.join(names) + tr('（轮{carousel}/详{detail}）').format(
                    carousel=carousel, detail=detail),
                model=image_model, model_tooltip=tr('分析：{analysis_model} / 生图：{image_model}').format(
                    analysis_model=analysis_model, image_model=image_model),
                status=mapped_status, created_at=created, finished_at=finished,
                size_bytes=size_bytes, result_path=group.get('output_dir') or '',
                output_dir=group.get('output_dir') or '', task_id='', error=group.get('error') or '',
            ))
        return result

    def _manual_store(self):
        cached = getattr(self.config_manager, '_manual_image_store', None)
        if cached is not None:
            return cached
        from core.manual_image import get_manual_image_store
        return get_manual_image_store(self.config_manager)

    def _manual_records(self):
        """Map standalone image tasks into the history table's common row shape."""
        try:
            store = self._manual_store()
        except Exception:
            return []
        try:
            records = store.list(limit=HISTORY_DISPLAY_LIMIT)
        except TypeError:
            try:
                records = store.list()
            except Exception:
                return []
        except Exception:
            return []
        result = []
        for record in records or []:
            if not isinstance(record, dict):
                continue
            local_id = str(record.get('local_id') or '')
            if not local_id:
                continue
            raw_files = record.get('files') or []
            files = []
            for value in raw_files:
                if isinstance(value, dict):
                    path = value.get('path') or value.get('file_path')
                else:
                    path = value
                if path:
                    files.append(str(path))
            if not files and record.get('file_path'):
                files = [str(record['file_path'])]
            size_bytes = 0
            for path in files:
                try:
                    size_bytes += os.path.getsize(path)
                except OSError:
                    pass
            prompt = str(record.get('prompt') or '')
            prompt_name = str(record.get('prompt_name') or prompt)  # F1：不预截断，靠 elide+tooltip
            raw_status = str(record.get('status') or 'pending')
            status = {
                'pending': 'waiting', 'running': 'processing', 'succeeded': 'completed',
                'failed': 'failed', 'cancelled': 'cancelled',
            }.get(raw_status, raw_status)
            result.append(dict(
                kind='manual_image', local_id='image:' + local_id, manual_id=local_id,
                product=prompt_name, prompt_name=prompt, model=record.get('model_version') or record.get('model') or '',
                status=status, manual_status=raw_status,
                created_at=self._iso_timestamp(record.get('created_at')),
                finished_at=self._iso_timestamp(record.get('finished_at')) if record.get('finished_at') else '',
                size_bytes=size_bytes, result_path=files[0] if files else '',
                output_dir=record.get('output_dir') or '', task_id='', error=record.get('error') or '',
            ))
        return result

    def _manual_video_store(self):
        cached = getattr(self.config_manager, '_manual_video_store', None)
        if cached is not None:
            return cached
        from core.manual_video import get_manual_video_store
        return get_manual_video_store(self.config_manager)

    def _manual_video_records(self):
        """Map standalone video tasks into the common history row shape."""
        try:
            store = self._manual_video_store()
            records = store.list(limit=HISTORY_DISPLAY_LIMIT)
        except TypeError:
            try:
                records = store.list()
            except Exception:
                return []
        except Exception:
            return []
        result = []
        for record in records or []:
            if not isinstance(record, dict):
                continue
            local_id = str(record.get('local_id') or '')
            if not local_id:
                continue
            path = str(record.get('file_path') or '')
            size_bytes = 0
            try:
                size_bytes = max(0, int(record.get('size_bytes') or 0))
            except (TypeError, ValueError, OverflowError):
                size_bytes = 0
            if not size_bytes and path:
                try:
                    size_bytes = os.path.getsize(path)
                except OSError:
                    pass
            prompt = str(record.get('prompt') or '')
            prompt_name = str(record.get('prompt_name') or prompt)  # F1：不预截断，靠 elide+tooltip
            raw_status = str(record.get('status') or 'pending')
            status = {
                'pending': 'waiting', 'running': 'processing', 'succeeded': 'completed',
                'downloading': 'downloading', 'failed': 'failed', 'cancelled': 'cancelled',
            }.get(raw_status, raw_status)
            result.append(dict(
                kind='manual_video', local_id='video:' + local_id, manual_id=local_id,
                product=prompt_name, prompt_name=prompt, model=record.get('model') or '',
                status=status, manual_status=raw_status,
                created_at=self._iso_timestamp(record.get('created_at')),
                finished_at=self._iso_timestamp(record.get('finished_at')) if record.get('finished_at') else '',
                size_bytes=size_bytes, result_path=path, output_dir=record.get('output_dir') or '',
                task_id=record.get('task_id') or '', video_url=record.get('video_url') or '',
                error=record.get('error') or '', duration=record.get('duration'),
                output_size=record.get('output_size') or '',
                download_ms=record.get('download_ms'), throughput_bps=record.get('throughput_bps'),
            ))
        return result

    @staticmethod
    def _replica_size(path):
        if not path:
            return 0
        try:
            return max(0, os.path.getsize(path))
        except OSError:
            return 0

    @staticmethod
    def _replica_directory_size(path):
        if not path:
            return 0

        def is_link_or_junction(candidate):
            candidate = Path(candidate)
            is_junction = getattr(candidate, 'is_junction', lambda: False)
            return candidate.is_symlink() or is_junction()

        directory = Path(path)
        if is_link_or_junction(directory) or not directory.is_dir():
            return 0
        total = 0
        for root, directories, files in os.walk(path, followlinks=False):
            directories[:] = [name for name in directories
                              if not is_link_or_junction(os.path.join(root, name))]
            for name in files:
                file_path = os.path.join(root, name)
                try:
                    if not is_link_or_junction(file_path):
                        total += os.path.getsize(file_path)
                except OSError:
                    continue
        return total

    @staticmethod
    def _record_storage_bytes(task):
        return task.get('storage_bytes', task.get('size_bytes') or 0) or 0

    def _replica_storage_total(self):
        """Count every replica project's owned files, including hidden history rows."""
        try:
            from core.replica_repository import get_replica_repository
            repository = get_replica_repository(self.config_manager)
            projects = repository.list_projects()
        except Exception:
            logging.getLogger(__name__).warning('复刻项目容量统计失败，已跳过复刻占用')
            return 0

        total = 0
        for project in projects or []:
            if not isinstance(project, dict):
                continue
            project_id = str(project.get('id') or '').strip()
            if not project_id:
                continue
            try:
                output_dir = repository.project_dir(project_id)
            except (ValueError, OSError):
                output_dir = ''
            project_size = self._replica_directory_size(output_dir)
            result_path = str(project.get('result_path') or '')
            result_size = self._replica_size(result_path)
            if result_size and output_dir:
                try:
                    result_in_project = Path(result_path).resolve().is_relative_to(
                        Path(output_dir).resolve())
                except (OSError, RuntimeError, ValueError):
                    result_in_project = False
                if result_in_project:
                    result_size = 0
            total += project_size + result_size
        return total

    def _history_storage_bytes(self, records):
        visible_storage = sum(self._record_storage_bytes(record) for record in records
                              if not self._is_replica(record))
        return visible_storage + self._replica_storage_total()

    def _replica_records(self):
        """Read replica project state as a single, stable history row per project."""
        try:
            from core.replica_repository import get_replica_repository
            repository = get_replica_repository(self.config_manager)
            projects = repository.list_projects()
        except Exception:
            # Replica history is optional for this view. A damaged or unavailable
            # replica database must not prevent the other history sources loading.
            logging.getLogger(__name__).warning('复刻历史读取失败，已跳过复刻记录')
            return []

        status_map = {
            'draft': 'waiting', 'uploading': 'uploading', 'submitting': 'submitting',
            'queued': 'queued', 'processing': 'processing', 'saving': 'downloading',
            'succeeded': 'completed', 'failed': 'failed', 'cancelled': 'cancelled',
            'uncertain': 'submission_unknown',
        }
        terminal = {'succeeded', 'failed', 'cancelled'}
        result = []
        for project in projects or []:
            if not isinstance(project, dict):
                continue
            project_id = str(project.get('id') or '').strip()
            if not project_id or project_id in self._hidden_replica_ids:
                continue
            task_history = project.get('task_history')
            latest_job = task_history[-1] if isinstance(task_history, list) and task_history else {}
            if not isinstance(latest_job, dict):
                latest_job = {}
            task_id = str(project.get('task_id') or latest_job.get('task_id') or '')
            raw_status = str(project.get('status') or 'draft')
            result_path = str(project.get('result_path') or '')
            try:
                output_dir = str(repository.project_dir(project_id))
            except (ValueError, OSError):
                output_dir = os.path.dirname(result_path) if result_path else ''
            prompt = str(project.get('prompt') or '')
            result_size = self._replica_size(result_path)
            project_size = self._replica_directory_size(output_dir) or result_size
            result.append(dict(
                kind='replica', local_id='replica:' + project_id,
                project_id=project_id,
                job_id=str(latest_job.get('job_id') or task_id), task_id=task_id,
                product=str(project.get('title') or ''),
                prompt_name=prompt or project.get('title') or '—',
                model=str(project.get('model') or ''),
                status=status_map.get(raw_status, raw_status), replica_status=raw_status,
                created_at=self._iso_timestamp(
                    latest_job.get('created_at') or project.get('created_at')),
                finished_at=self._iso_timestamp(project.get('updated_at')) if raw_status in terminal else '',
                result_path=result_path, output_dir=output_dir,
                size_bytes=result_size, storage_bytes=project_size,
                error=str(project.get('error') or ''),
                ratio=str(project.get('ratio') or ''), duration=project.get('duration'),
                resolution=str(project.get('resolution') or ''),
            ))
        return result

    def _hide_replica_history(self, records):
        ids = {str(record.get('project_id') or '') for record in records if record.get('project_id')}
        if not ids:
            return True
        hidden = self._hidden_replica_ids | ids
        try:
            saved = self.config_manager.update(('history_hidden_replica_ids',), sorted(hidden))
        except Exception:
            return False
        if saved is False:
            return False
        self._hidden_replica_ids = hidden
        return True

    @staticmethod
    def _iso_timestamp(value):
        try:
            return datetime.fromtimestamp(float(value)).isoformat(timespec='seconds')
        except (TypeError, ValueError, OSError, OverflowError):
            return str(value or '')

    @staticmethod
    def _sort_timestamp(record):
        value = record.get('created_at')
        try:
            return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
        except (TypeError, ValueError, OSError, OverflowError):
            try:
                return float(value)
            except (TypeError, ValueError):
                return 0.0

    def refresh_records(self):
        self.update_history(self.config_manager.history_records())

    def retranslate_ui(self):
        """语言切换后重翻历史页（标题/按钮/表头/筛选/空态），并按当前语言重建数据行。"""
        self.title_label.setText(tr('任务历史'))
        self.page_header.set_caption(tr('查看生成记录 · 重新下载会沿用 task_id，不重复提交'))
        retranslate_tree(self)
        # F3：语言切换后 item 文案已重翻，按最宽项重算筛选框宽度防截断。
        fit_combo_width(self.filter_box)
        fit_combo_width(self.type_filter_box)
        from core.version import APP_VERSION
        try:
            self.footer_right.setText(tr('显示最近 100 条') + f' · v{APP_VERSION}')
        except Exception:
            pass
        self._row_status = [self._status_text(task) for task in self.records]
        for row, task in enumerate(self.records):
            for column, text in ((2, self._type_text(task)), (6, self._status_text(task))):
                wrapper = self.table.cellWidget(row, column)
                if wrapper is not None:
                    wrapper.findChild(QLabel).setText(text)
        gb = self._history_storage_bytes(self._all_records) / 1024**3
        self.footer_left.setText(tr('共 {n} 条记录 · 存储占用 {gb:.1f} GB').format(n=len(self._all_records), gb=gb))
        try:
            self._filter(self.filter_box.currentText())
        except Exception:
            pass

    def update_history(self, records):
        # 只渲染最近 100 条（页脚已承诺）；数据未变化时短路，避免整表重建与控件重挂。
        videos = list(reversed(records))
        combined = (videos + self._ecommerce_records() + self._manual_records()
                    + self._manual_video_records() + self._replica_records())
        combined.sort(key=self._sort_timestamp, reverse=True)
        total = len(combined)
        self._all_records = combined
        display = combined[:HISTORY_DISPLAY_LIMIT]
        keys = [(r.get('local_id'), r.get('product'), r.get('prompt_name'), r.get('model'),
                 r.get('status'), r.get('created_at'), r.get('finished_at'), r.get('result_path'),
                 r.get('task_id'), r.get('error'), r.get('size_bytes') or 0, r.get('kind'),
                 r.get('group_id'), r.get('model_tooltip'), r.get('output_dir'),
                 r.get('project_id'), r.get('job_id'), r.get('ratio'), r.get('duration'),
                 r.get('resolution'), r.get('storage_bytes')) for r in display]
        if keys == getattr(self, '_display_keys', None) and total == getattr(self, '_total', -1):
            gb = self._history_storage_bytes(combined) / 1024**3
            self.footer_left.setText(tr('共 {n} 条记录 · 存储占用 {gb:.1f} GB').format(n=total, gb=gb))
            self._sync_selection()
            return
        self._display_keys = keys
        self._total = total
        has_records = bool(display)
        self.table.setVisible(has_records)
        self.empty_view.setVisible(not has_records)
        gb = self._history_storage_bytes(combined) / 1024**3
        self.footer_left.setText(tr('共 {n} 条记录 · 存储占用 {gb:.1f} GB').format(n=total, gb=gb))
        self.footer.setVisible(has_records)
        has_pending = any(t.get('status') == 'submission_unknown' for t in records)
        self.batch_resolve_button.setEnabled(has_pending and not self._recovery_busy)
        self.batch_resolve_button.setToolTip(
            tr('待确认弹窗打开中，请先完成或关闭当前核对') if self._recovery_busy else
            tr('处理所有待确认提交；每条都需明确选择，不会静默重复提交')
            if has_pending else tr('当前没有待确认提交'))
        if self._try_update_existing_rows(display):
            self._filter(self.filter_box.currentText())
            return
        self.records = display
        # 显式销毁旧单元格控件：setCellWidget 挂载的部件不随 setRowCount(0) 释放。
        for row in range(self.table.rowCount()):
            for column in range(self.table.columnCount()):
                widget = self.table.cellWidget(row, column)
                if widget is not None:
                    widget.setParent(None); widget.deleteLater()
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.records))
        # F2：显式钉住每一行 TABLE_ROW_H(40)，不依赖 defaultSectionSize 的时序。
        for row in range(self.table.rowCount()):
            self.table.setRowHeight(row, px(HISTORY_ROW_HEIGHT))
        self._row_status = []
        for row, task in enumerate(self.records):
            status = self._status_text(task)
            self._row_status.append(status)
            values = [str(len(self.records)-row), self._type_text(task), task.get('product', '') or '—', task.get('prompt_name', ''), task.get('model', ''), status,
                      _stamp(task.get('created_at')), _stamp(task.get('finished_at')),
                      f"{task['size_bytes']/1024/1024:.1f} MB" if task.get('size_bytes') else '—']
            self._add_selection(row, task)
            for column, value in enumerate(values, 1):
                if column in (2, 6):
                    tag = QLabel(value); tag.setAlignment(Qt.AlignCenter)
                    if column == 2:
                        bg, fg = self._type_colors(task)
                        tag.setObjectName('historyTypeTag')
                        # F1：类型胶囊与自绘徽章同高 BADGE_H(20)。
                        tag_height = _metric('BADGE_H', 20)
                    else:
                        bg, fg = self._tag_colors(task.get('status'))
                        tag.setObjectName('historyStatusTag')
                        # F2：状态胶囊统一 TABLE_CELL_LINE_H(20) 行盒。
                        tag_height = _metric('TABLE_CELL_LINE_H', 20)
                    tag.setStyleSheet(f'color:{fg}; background:{bg}; border-radius:6px; padding:2px 10px; font-size:{px(12)}px; font-weight:500;')
                    tag.setFixedHeight(tag_height)
                    wrap = _TagCellHost(px(HISTORY_ROW_HEIGHT))
                    # F2：行盒与行高同心，徽章/状态胶囊统一 TABLE_CELL_LINE_H(20)。
                    wrap_row = QHBoxLayout(wrap); wrap_row.setContentsMargins(0, 0, 0, 0)
                    wrap_row.addWidget(tag, 0, Qt.AlignCenter)
                    self.table.setCellWidget(row, column, wrap)
                    continue
                item = QTableWidgetItem(value)
                if column == 3:
                    # F1：类型徽章由 delegate 绘制在独立矩形内（不再叠在文字上）。
                    glyph, badge_color = self._type_glyph(task)
                    item.setData(HistoryItemDelegate.BADGE_GLYPH_ROLE, glyph)
                    item.setData(HistoryItemDelegate.BADGE_COLOR_ROLE, badge_color)
                if column in (3, 4, 5):
                    alignment = Qt.AlignLeft
                elif column in (7, 8, 9):
                    alignment = Qt.AlignRight
                else:
                    alignment = Qt.AlignHCenter
                # F2：所有单元格垂直居中。
                item.setTextAlignment(alignment | Qt.AlignVCenter)
                item.setToolTip(self._cell_tooltip(task, column))
                self.table.setItem(row, column, item)
            self.table.setCellWidget(row, len(values) + 1, _HistoryActionHost(self, task))
        self._filter(self.filter_box.currentText())

    @staticmethod
    def _is_ecommerce(task):
        return task.get('kind') == 'ec'

    @staticmethod
    def _is_manual_image(task):
        return task.get('kind') == 'manual_image'

    @staticmethod
    def _is_manual_video(task):
        return task.get('kind') == 'manual_video'

    @staticmethod
    def _is_replica(task):
        return task.get('kind') == 'replica'

    @classmethod
    def _is_resolvable_submission(cls, task):
        return not cls._is_replica(task) and task.get('status') == 'submission_unknown'

    @classmethod
    def _status_text(cls, task):
        raw = str(task.get('status') or '')
        if raw == 'succeeded':
            return tr('已完成')
        if cls._is_manual_image(task):
            return tr(STATUS_TEXT.get(raw, raw or '—'))
        if cls._is_manual_video(task):
            return tr(STATUS_TEXT.get(raw, raw or '—'))
        if cls._is_replica(task) and raw == 'waiting':
            return tr('等待中')
        if cls._is_ecommerce(task):
            if raw == 'ec_partial':
                return tr('部分完成')
            if raw == 'ec_running':
                return tr('生成中')
        return tr(STATUS_TEXT.get(raw, raw or '—'))

    @classmethod
    def _type_text(cls, task):
        if cls._is_ecommerce(task):
            return tr('电商图制作')
        if cls._is_manual_image(task):
            return tr('图片生成')
        if cls._is_manual_video(task):
            return tr('视频制作')
        if cls._is_replica(task):
            return tr('爆款复刻')
        return tr('自动化视频')

    @staticmethod
    def _type_colors(task):
        if HistoryPage._is_replica(task):
            return (materials.ecommerce_color('history_replica_type_bg'),
                    materials.ecommerce_color('history_replica_type_fg'))
        return (materials.ecommerce_color('history_type_bg'),
                materials.ecommerce_color('history_type_fg'))

    def refresh_colors(self):
        self.table.setAlternatingRowColors(True)
        colors = materials.palette()
        fill = _css_color(materials.surface_fill(0))
        zebra = _css_color(materials.surface_fill(1))
        hover = _css_color(materials.surface_fill(2))
        accent = materials.rgba(materials.accent_rgb(), 0.16)
        # One mechanism only: QSS owns zebra / hover / persistent selection.
        # ::item must not set a background, otherwise alternate-background-color
        # on the view is masked by the item style.
        self.table.setStyleSheet(
            'TableWidget {background:%s; alternate-background-color:%s;'
            ' border:1px solid %s; border-radius:%dpx; selection-background-color:%s;}'
            ' QHeaderView::section {background:transparent; color:%s; border:0; '
            'border-bottom:1px solid %s; padding:%dpx %dpx; font-weight:600;}'
            ' QTableView::item {color:%s; border:0; '
            'border-bottom:1px solid %s; padding:2px %dpx;}'
            ' QTableView::item:hover:!selected {background:%s;}'
            ' QTableView::item:selected {background:%s;}'
            ' QScrollBar:vertical {width:%dpx; background:transparent; margin:0;}'
            ' QScrollBar::handle:vertical {background:%s; border-radius:%dpx; min-height:%dpx;}'
            ' QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,'
            ' QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical'
            ' {height:0; background:transparent;}'
            % (fill, zebra, _css_color(materials.surface_border(1)), px(14), accent,
               colors['text3'], _css_color(materials.surface_border(1)), px(10), px(6),
               colors['text1'], _css_color(materials.surface_border(0)), px(6),
               hover, accent, px(6), _css_color(materials.surface_border(2)),
               px(3), px(24)))
        for row, task in enumerate(self.records):
            for column, colors in ((2, self._type_colors(task)), (6, self._tag_colors(task.get('status')))):
                wrapper = self.table.cellWidget(row, column)
                if wrapper is not None:
                    bg, fg = colors
                    wrapper.findChild(QLabel).setStyleSheet(
                        f'color:{fg}; background:{bg}; border-radius:6px; padding:2px 10px; font-size:{px(12)}px; font-weight:500;')
        # V6：胶囊 QSS 是按当前调色板生成的字符串，切主题必须重新生成，
        # 否则深色下仍是浅色底/字。
        self._sync_type_pills()

    @staticmethod
    def _cell_tooltip(task, column):
        if HistoryPage._is_replica(task):
            details = []
            if column == 4:
                # F1：任务名 elide 后 tooltip 必须给出全名。
                details.append(str(task.get('prompt_name') or ''))
            if task.get('ratio'):
                details.append(tr('画幅：{value}').format(value=task['ratio']))
            if task.get('duration') not in (None, ''):
                details.append(tr('时长：{value}秒').format(value=task['duration']))
            if task.get('resolution'):
                details.append(tr('分辨率：{value}').format(value=task['resolution']))
            if task.get('task_id'):
                details.append(tr('任务 ID：{value}').format(value=task['task_id']))
            if task.get('error'):
                details.append(str(task['error']))
            return '\n'.join(details)
        if column == 4:
            # F1：任务名 elide 后 tooltip=全名，不落在 error/task_id 兜底上。
            return str(task.get('prompt_name') or task.get('product') or '')
        if column == 3:
            return str(task.get('product') or '')
        if column == 5:
            # F6：模型列无论类型都给出完整模型名（elide 后靠 tooltip 看全名）。
            full = task.get('model_tooltip') or task.get('model_version') or task.get('model') or ''
            return full or (task.get('error', '') or task.get('task_id', ''))
        return task.get('error', '') or task.get('task_id', '')

    def _action_specs(self, task):
        specs = []

        def add(icon, object_name, tooltip, enabled, callback):
            specs.append((icon, object_name, tooltip, bool(enabled), callback))

        if self._is_replica(task):
            add(FIF.VIDEO, 'replicaOpenFile',
                tr('打开文件') if task.get('result_path') else tr('暂无生成结果'),
                bool(task.get('result_path')),
                lambda t=task: open_local(t.get('result_path'), self.log_callback))
            add(FIF.FOLDER, 'replicaOpenFolder', tr('打开文件夹'),
                bool(task.get('output_dir')),
                lambda t=task: open_local(t.get('output_dir'), self.log_callback, folder=True))
            add(FIF.VIEW, 'replicaViewProject', tr('查看复刻项目'), True,
                lambda project_id=task.get('project_id', ''):
                self.view_replica_project.emit(project_id))
            add(FIF.DELETE, 'replicaHistoryDelete', tr('从历史中删除'),
                self._is_deletable(task),
                lambda t=task: self._request_replica_history_delete(t))
            return specs, 4
        if self._is_ecommerce(task):
            add(FIF.FOLDER, 'ecommerceOpenFolder', tr('打开文件夹'),
                bool(task.get('output_dir')),
                lambda t=task: open_local(t.get('output_dir'), self.log_callback, folder=True))
            add(FIF.PHOTO, 'ecommerceViewResult', tr('查看电商图结果'), True,
                lambda group_id=task.get('group_id', ''):
                self.view_ecommerce_group.emit(group_id))
            return specs, None
        if self._is_manual_image(task):
            add(FIF.FOLDER, 'manualImageOpenFile', tr('打开文件'),
                bool(task.get('result_path')),
                lambda t=task: open_local(t.get('result_path'), self.log_callback))
            add(FIF.FOLDER, 'manualImageOpenFolder', tr('打开文件夹'),
                bool(task.get('output_dir')),
                lambda t=task: open_local(t.get('output_dir'), self.log_callback, folder=True))
            add(FIF.DELETE, 'manualImageDelete', tr('删除记录'),
                self._is_deletable(task),
                lambda t=task: self._request_manual_delete(t))
            return specs, 4
        if self._is_manual_video(task):
            add(FIF.VIDEO, 'manualVideoOpenFile', tr('打开文件'),
                bool(task.get('result_path')),
                lambda t=task: open_local(t.get('result_path'), self.log_callback))
            add(FIF.FOLDER, 'manualVideoOpenFolder', tr('打开文件夹'),
                bool(task.get('output_dir')),
                lambda t=task: open_local(t.get('output_dir'), self.log_callback, folder=True))
            add(FIF.LINK, 'manualVideoCopyLink', tr('复制链接'),
                bool(task.get('video_url')),
                lambda t=task: self._copy_video_link(t))
            add(FIF.DELETE, 'manualVideoDelete', tr('删除记录'),
                self._is_deletable(task),
                lambda t=task: self._request_manual_delete(t))
            return specs, 4
        add(FIF.FOLDER, '',
            tr('打开文件') if task.get('result_path') else
            tr('打开文件（暂无本地文件，任务完成下载后可打开）'),
            bool(task.get('result_path')),
            lambda t=task: open_local(t.get('result_path'), self.log_callback))
        add(FIF.SYNC, '',
            tr('重新查询并下载（不创建新任务）') if task.get('task_id') else
            tr('当前没有可查询的远端 task_id'),
            bool(task.get('task_id')),
            lambda t=task: self.redownload_requested.emit(t))
        if task.get('status') == 'submission_unknown':
            add(FIF.INFO, '',
                tr('待确认弹窗打开中，请先完成或关闭当前核对') if self._recovery_busy else
                tr('处理待确认提交'), not self._recovery_busy,
                lambda t=task: self.resolve_requested.emit(t))
        elif task.get('status') in {'completed', 'duplicate'}:
            add(FIF.PLAY, '', tr('重新生成（需确认，会创建新任务）'), True,
                lambda t=task: self.regenerate_requested.emit(t))
        return specs, None

    def _build_actions(self, task):
        action = QWidget(); layout = QHBoxLayout(action); layout.setContentsMargins(4, 2, 4, 2)
        specs, spacing = self._action_specs(task)
        if spacing is not None:
            layout.setSpacing(spacing)
        for icon, object_name, tooltip, enabled, callback in specs:
            button = TransparentToolButton(icon)
            if object_name:
                button.setObjectName(object_name)
            button.setToolTip(tooltip)
            button.setEnabled(enabled)
            button.clicked.connect(lambda _checked=False, cb=callback: cb())
            layout.addWidget(button)
        return action

    def _try_update_existing_rows(self, records):
        """Update table cell contents in place when the displayed task identities are stable."""
        if len(records) != self.table.rowCount() or not records:
            return False
        previous = getattr(self, 'records', [])
        if len(previous) != len(records) or any(
                old.get('local_id') != new.get('local_id')
                for old, new in zip(previous, records)):
            return False
        self.records = records
        self._row_status = []
        for row, task in enumerate(records):
            if self._is_manual_image(task) or self._is_manual_video(task) or self._is_replica(task):
                return False
            status = self._status_text(task)
            self._row_status.append(status)
            values = [str(len(records)-row), self._type_text(task), task.get('product', '') or '—', task.get('prompt_name', ''), task.get('model', ''), status,
                      _stamp(task.get('created_at')), _stamp(task.get('finished_at')),
                      f"{task['size_bytes']/1024/1024:.1f} MB" if task.get('size_bytes') else '—']
            self._update_selection(row, task)
            for column, value in enumerate(values, 1):
                if column in (2, 6):
                    tag_host = self.table.cellWidget(row, column)
                    tag = tag_host.findChild(QLabel) if tag_host else None
                    if tag is not None:
                        tag.setText(value)
                        if column == 2:
                            bg, fg = self._type_colors(task)
                        else:
                            bg, fg = self._tag_colors(task.get('status'))
                        tag.setStyleSheet(f'color:{fg}; background:{bg}; border-radius:6px; padding:2px 10px;')
                    continue
                item = self.table.item(row, column)
                if item is not None:
                    item.setText(value)
                    if column == 3:
                        glyph, badge_color = self._type_glyph(task)
                        item.setData(HistoryItemDelegate.BADGE_GLYPH_ROLE, glyph)
                        item.setData(HistoryItemDelegate.BADGE_COLOR_ROLE, badge_color)
                    item.setToolTip(self._cell_tooltip(task, column))
            action = self.table.cellWidget(row, len(values) + 1)
            if isinstance(action, _HistoryActionHost):
                action.set_task(task)
                continue
            if action is not None:
                if self._is_ecommerce(task):
                    open_folder = action.findChild(TransparentToolButton, 'ecommerceOpenFolder')
                    view = action.findChild(TransparentToolButton, 'ecommerceViewResult')
                    if open_folder is None or view is None:
                        return False
                    for button in (open_folder, view):
                        try:
                            button.clicked.disconnect()
                        except TypeError:
                            pass
                    open_folder.setEnabled(bool(task.get('output_dir')))
                    open_folder.setToolTip(tr('打开文件夹'))
                    open_folder.clicked.connect(lambda _, t=task: open_local(t.get('output_dir'), self.log_callback, folder=True))
                    view.setToolTip(tr('查看电商图结果'))
                    view.clicked.connect(lambda _, group_id=task.get('group_id', ''): self.view_ecommerce_group.emit(group_id))
                    continue
                buttons = action.findChildren(TransparentToolButton)
                if len(buttons) >= 2:
                    open_file, retry = buttons[:2]
                    for button in (open_file, retry):
                        try:
                            button.clicked.disconnect()
                        except TypeError:
                            pass
                    open_file.setEnabled(bool(task.get('result_path')))
                    open_file.setToolTip(tr('打开文件') if task.get('result_path') else tr('打开文件（暂无本地文件，任务完成下载后可打开）'))
                    open_file.clicked.connect(lambda _, t=task: open_local(t.get('result_path'), self.log_callback))
                    retry.setEnabled(bool(task.get('task_id')))
                    retry.setToolTip(tr('重新查询并下载（不创建新任务）') if task.get('task_id') else tr('当前没有可查询的远端 task_id'))
                    retry.clicked.connect(lambda _, t=task: self.redownload_requested.emit(t))
                current_resolve = task.get('status') == 'submission_unknown'
                resolve = next((button for button in buttons if button.toolTip() == tr('处理待确认提交')), None)
                if resolve is None:
                    resolve = next((button for button in buttons if button.toolTip() ==
                                    tr('待确认弹窗打开中，请先完成或关闭当前核对')), None)
                if current_resolve and resolve is None:
                    resolve = TransparentToolButton(FIF.INFO, action)
                    action.layout().addWidget(resolve)
                if current_resolve and resolve is not None:
                    resolve.setEnabled(not self._recovery_busy)
                    resolve.setToolTip(
                        tr('待确认弹窗打开中，请先完成或关闭当前核对') if self._recovery_busy else
                        tr('处理待确认提交'))
                    try:
                        resolve.clicked.disconnect()
                    except TypeError:
                        pass
                    resolve.clicked.connect(lambda _, t=task: self.resolve_requested.emit(t))
                elif not current_resolve and resolve is not None:
                    resolve.setParent(None); resolve.deleteLater()
                regenerate = next((button for button in buttons if button.toolTip() == tr('重新生成（需确认，会创建新任务）')), None)
                if task.get('status') in {'completed', 'duplicate'} and regenerate is None:
                    regenerate = TransparentToolButton(FIF.PLAY, action)
                    regenerate.setToolTip(tr('重新生成（需确认，会创建新任务）'))
                    regenerate.clicked.connect(lambda _, t=task: self.regenerate_requested.emit(t))
                    action.layout().addWidget(regenerate)
                elif task.get('status') not in {'completed', 'duplicate'} and regenerate is not None:
                    regenerate.setParent(None); regenerate.deleteLater()
                elif regenerate is not None:
                    try:
                        regenerate.clicked.disconnect()
                    except TypeError:
                        pass
                    regenerate.clicked.connect(lambda _, t=task: self.regenerate_requested.emit(t))
        return True

    def set_recovery_busy(self, busy):
        """Disable history-page recovery entry points while a dialog is open."""
        self._recovery_busy = bool(busy)
        for row, task in enumerate(getattr(self, 'records', [])):
            self._update_selection(row, task)
        self._sync_selection()
        has_pending = any(self._is_resolvable_submission(t)
                          for t in self._all_records)
        self.batch_resolve_button.setEnabled(has_pending and not self._recovery_busy)
        self.batch_resolve_button.setToolTip(
            tr('待确认弹窗打开中，请先完成或关闭当前核对') if self._recovery_busy else
            tr('处理所有待确认提交；每条都需明确选择，不会静默重复提交')
            if has_pending else tr('当前没有待确认提交'))
        for row in range(self.table.rowCount()):
            action = self.table.cellWidget(row, self.table.columnCount() - 1)
            if action is None:
                continue
            if isinstance(action, _HistoryActionHost):
                action.set_recovery_busy(self._recovery_busy)
                continue
            for button in action.findChildren(TransparentToolButton):
                if button.toolTip() in {tr('处理待确认提交'),
                                        tr('待确认弹窗打开中，请先完成或关闭当前核对')}:
                    button.setEnabled(not self._recovery_busy)
                    button.setToolTip(
                        tr('待确认弹窗打开中，请先完成或关闭当前核对') if self._recovery_busy else
                        tr('处理待确认提交'))

    def _request_batch_resolve(self):
        pending = [task for task in self._all_records
                   if self._is_resolvable_submission(task)]
        if not pending:
            self.batch_resolve_button.setToolTip(tr('当前没有待确认提交；队列结束并产生待确认记录后可使用'))
            InfoBar.info(tr('没有待确认提交'), tr('当前无需核对；可继续创建新任务'), parent=self, duration=3500)
            return
        self.batch_resolve_requested.emit(None)

    def _add_selection(self, row, task):
        self.table.setItem(row, 0, QTableWidgetItem(''))
        host = QWidget()
        host.setObjectName('historySelectionHost')
        host.setAutoFillBackground(False)
        host.setStyleSheet('QWidget#historySelectionHost { background: transparent; border: none; }')
        layout = QHBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        checkbox = SelectionCheckBox()
        checkbox.setObjectName('historySelection')
        checkbox.setFixedSize(self.selection_header._checkbox_size)
        layout.addWidget(checkbox, 0, Qt.AlignCenter)
        self.table.setCellWidget(row, 0, host)
        checkbox.stateChanged.connect(lambda state, key=task.get('local_id'): self._selection_changed(key, state))
        self._update_selection(row, task)

    def _update_selection(self, row, task):
        checkbox = self.table.cellWidget(row, 0).findChild(CheckBox)
        eligible = self._is_deletable(task)
        if not eligible:
            self._selected_ids.discard(task.get('local_id'))
        checkbox.blockSignals(True)
        checkbox.setChecked(task.get('local_id') in self._selected_ids)
        checkbox.blockSignals(False)
        checkbox.setEnabled(eligible and not self._maintenance_busy and not self._recovery_busy)
        checkbox.setToolTip(tr('正在清理或核对，请等待完成') if self._maintenance_busy or self._recovery_busy else
                            tr('选择此记录进行删除') if eligible else tr('任务仍在运行或排队，请先结束/暂停并结束队列后删除'))

    def _selection_changed(self, local_id, state):
        if state == Qt.Checked:
            self._selected_ids.add(local_id)
        else:
            self._selected_ids.discard(local_id)
        self._sync_selection()

    @classmethod
    def _is_deletable(cls, task):
        if cls._is_replica(task):
            return bool(task.get('project_id') and task.get('local_id'))
        if cls._is_ecommerce(task):
            return bool(task.get('local_id')) and task.get('status') in {
                'completed', 'ec_partial', 'failed', 'cancelled'}
        if cls._is_manual_image(task):
            return bool(task.get('manual_id')) and task.get('manual_status') in {
                'succeeded', 'failed', 'cancelled'}
        if cls._is_manual_video(task):
            return bool(task.get('manual_id')) and task.get('manual_status') in {
                'succeeded', 'failed', 'cancelled'}
        return bool(task.get('local_id')) and task.get('status') in DELETABLE_STATUSES

    def _select_all(self, state):
        if state == Qt.PartiallyChecked:
            return
        for row, task in enumerate(getattr(self, 'records', [])):
            if not self.table.isRowHidden(row):
                checkbox = self.table.cellWidget(row, 0).findChild(CheckBox)
                if checkbox.isEnabled():
                    checkbox.setChecked(state == Qt.Checked)

    def _sync_selection(self):
        eligible = {task.get('local_id') for row, task in enumerate(getattr(self, 'records', []))
                    if not self.table.isRowHidden(row) and self._is_deletable(task)}
        self._selected_ids.intersection_update(eligible)
        for row, task in enumerate(getattr(self, 'records', [])):
            self._update_selection(row, task)
        count = len(self._selected_ids)
        busy = self._maintenance_busy or self._recovery_busy
        self.delete_button.setText(tr('批量删除（{count}）').format(count=count))
        # a11y：读屏按最新计数播报（spec-v3811-ux §4.4）。
        self.delete_button.setAccessibleName(tr('删除已选中的 {count} 项').format(count=count))
        self.delete_button.setEnabled(bool(count) and not busy)
        self.delete_button.setToolTip(tr('正在清理或核对，请等待完成') if busy else
                                     tr('请先勾选可删除的历史记录') if not count else tr('确认删除已选择的记录'))
        self.clean_cache_button.setEnabled(not busy)
        self.clean_cache_button.setToolTip(tr('正在清理或核对，请等待完成') if busy else
                                          tr('清理超过1天的临时缓存，保留视频、参考图片及爆款复刻项目素材和结果'))
        self.select_all.blockSignals(True)
        self.select_all.setCheckState(Qt.Checked if eligible and count == len(eligible) else
                                     Qt.PartiallyChecked if count else Qt.Unchecked)
        self.select_all.setEnabled(bool(eligible) and not busy)
        self.select_all.setToolTip(tr('正在清理或核对，请等待完成') if busy else
                                  tr('全选当前显示且可删除的记录') if eligible else tr('当前没有可删除的记录'))
        self.select_all.blockSignals(False)
        has_resolvable_submissions = any(
            self._is_resolvable_submission(task) for task in self._all_records)
        self.batch_resolve_button.setEnabled(not busy and has_resolvable_submissions)
        self.batch_resolve_button.setToolTip(tr('正在清理或核对，请等待完成') if busy else
                                            tr('处理所有待确认提交；每条都需明确选择') if any(
                                                self._is_resolvable_submission(task)
                                                for task in self._all_records)
                                            else tr('当前没有待确认提交'))

    def set_maintenance_busy(self, busy):
        self._maintenance_busy = bool(busy)
        for row, task in enumerate(getattr(self, 'records', [])):
            self._update_selection(row, task)
        self._sync_selection()

    def _request_delete(self):
        if self._maintenance_busy or self._recovery_busy:
            InfoBar.info(tr('当前无法删除'), tr('请等待当前清理或核对完成'), parent=self, duration=4000)
            return
        records = [dict(task) for task in getattr(self, 'records', []) if task.get('local_id') in self._selected_ids]
        if not records:
            InfoBar.info(tr('未选择记录'), tr('请先勾选可删除的历史记录'), parent=self, duration=4000)
            return
        workspace = getattr(self.window(), 'workspace_page', None)
        if workspace is not None and not workspace._maintenance_allowed():
            return
        if workspace is not None and not workspace._prepare_recovery_dialog(self._request_delete):
            return
        self.set_maintenance_busy(True)
        if workspace is not None:
            workspace._set_history_maintenance_busy(True)
            workspace._set_recovery_entry_busy(True)

        replica_records = [record for record in records if self._is_replica(record)]
        video_records = [record for record in records
                         if not self._is_ecommerce(record) and not self._is_manual_image(record)
                         and not self._is_manual_video(record) and not self._is_replica(record)]
        ecommerce_ids = [record['group_id'] for record in records
                         if self._is_ecommerce(record) and record.get('group_id')]
        manual_ids = [record['manual_id'] for record in records
                      if self._is_manual_image(record) and record.get('manual_id')]
        manual_video_ids = [record['manual_id'] for record in records
                            if self._is_manual_video(record) and record.get('manual_id')]

        def done(summary):
            delete_files = False
            accepted = False
            dialog = None
            try:
                if workspace is not None and workspace.closing.is_set():
                    return
                dialog = DeleteHistoryDialog(records, summary, self.window())
                replica_only = bool(replica_records) and not (
                    video_records or ecommerce_ids or manual_ids or manual_video_ids)
                if (ecommerce_ids or manual_ids or manual_video_ids or replica_only) and not video_records:
                    dialog.keep_files.setText(
                        tr('仅从历史中隐藏，不删除项目、素材或结果') if replica_only else
                        tr('仅删除记录，不删除已生成文件'))
                    dialog.delete_files.setEnabled(False)
                    dialog.keep_files.setChecked(True)
                if replica_records:
                    dialog.hint_label.setText(
                        dialog.hint_label.text() + '\n' +
                        tr('爆款复刻仅从历史中隐藏，项目、素材和生成结果会保留。'))
                accepted = bool(dialog.exec()) and is_dialog_alive(dialog)
                if accepted:
                    delete_files = dialog.delete_files.isChecked()
                    accepted = not dialog.has_uncertain or dialog.uncertain_confirm.isChecked()
            finally:
                safe_delete_dialog(dialog)
                self.set_maintenance_busy(False)
                if workspace is not None:
                    workspace._set_recovery_entry_busy(False)
                    workspace._set_history_maintenance_busy(False)
            if accepted:
                replica_hidden = self._hide_replica_history(replica_records)
                if replica_records and not replica_hidden:
                    InfoBar.error(tr('历史记录未隐藏'), tr('隐藏索引保存失败，请稍后重试'),
                                  parent=self, duration=5000)
                if video_records:
                    self.delete_requested.emit(video_records, delete_files)
                if ecommerce_ids:
                    self.ecommerce_delete_requested.emit(ecommerce_ids)
                if manual_ids:
                    store = self._manual_store()
                    for local_id in manual_ids:
                        store.delete(local_id)
                if manual_video_ids:
                    store = self._manual_video_store()
                    for local_id in manual_video_ids:
                        store.delete(local_id)
                if manual_ids or manual_video_ids:
                    self.refresh_records()
                elif replica_hidden and replica_records:
                    self.refresh_records()

        def failed(message):
            self.set_maintenance_busy(False)
            if workspace is not None:
                workspace._set_recovery_entry_busy(False)
                workspace._set_history_maintenance_busy(False)
            InfoBar.error(tr('未打开删除确认'), message, parent=self, duration=6000)

        output_root = self.config_manager.config['paths'].get('output')
        try:
            self.jobs.start(lambda: output_summary(video_records, output_root), done, failed)
        except Exception as error:
            failed(str(error))

    def open_output(self):
        row = self.table.currentRow()
        task = self.records[row] if 0 <= row < len(self.records) else {}
        folder = task.get('output_dir') or task.get('result_path') or self.config_manager.config['paths']['output']
        open_local(folder, self.log_callback, folder=True)

    def _request_manual_delete(self, task):
        if not self._is_deletable(task):
            return
        try:
            store = self._manual_video_store() if self._is_manual_video(task) else self._manual_store()
            store.delete(task.get('manual_id'))
        except Exception as error:
            InfoBar.error(tr('删除记录失败'), str(error), parent=self, duration=4000)
            return
        self.refresh_records()

    def _request_replica_history_delete(self, task):
        if not self._is_deletable(task):
            return
        self._selected_ids.add(task.get('local_id'))
        self._sync_selection()
        self._request_delete()

    def _copy_video_link(self, task):
        value = str(task.get('video_url') or '').strip()
        if not value:
            return
        QApplication.clipboard().setText(value)
        InfoBar.success(tr('链接已复制'), tr('视频链接已复制到剪贴板'), parent=self, duration=2500)

    def _select_type_pill(self, value):
        self.type_filter_box.setCurrentText(value)
        self._sync_type_pills()

    def _sync_type_pills(self):
        from ..components import filter_pill as hf
        selected = self.type_filter_box.currentText()
        for value, button in getattr(self, 'type_pills', {}).items():
            hf.repaint_pill(button, value == selected or selected not in self.type_pills)

    def _filter(self, status):
        statuses = getattr(self, '_row_status', [])
        selected_type = self.type_filter_box.currentText()
        needle = (self.search_edit.text() if hasattr(self, 'search_edit') else '').strip().lower()
        for row in range(self.table.rowCount()):
            text = statuses[row] if row < len(statuses) else ''
            task = self.records[row] if row < len(self.records) else {}
            type_text = self._type_text(task)
            status_matches = status == tr('全部状态') or text == status
            type_matches = selected_type == tr('全部类型') or type_text == selected_type
            haystack = ' '.join(str(task.get(key) or '') for key in
                                ('product', 'prompt_name', 'model', 'task_id', 'prompt'))
            search_matches = not needle or needle in haystack.lower()
            self.table.setRowHidden(row, not (status_matches and type_matches and search_matches))
        self._sync_type_pills()
        self._sync_selection()

    def showEvent(self, event):
        super().showEvent(event)
