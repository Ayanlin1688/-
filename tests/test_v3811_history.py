"""v3.8.11 定向断言：反推历史 C1（清空记录）+ 任务历史 F1/F2（列宽/徽章/基线）。

沿用 spec-v3811-ux §5 的 unittest + PyQt5 offscreen 基座；C1 用注入
confirm_fn 覆盖确认/取消/空历史三条路径，不 patch 全局 exec_，不阻塞事件循环。
"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint, QRect, Qt
from PyQt5.QtGui import QFontMetrics
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog, QLabel, QStyleOptionViewItem

from core.config_manager import ConfigManager
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui import tokens
from ui.pages.history_page import TASK_NAME_MIN, HistoryItemDelegate, HistoryPage
from ui.pages.media_reverse_page import MediaReversePage


class _QtCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _settle(self, widget):
        widget.resize(1400, 880)
        widget.show()
        QTest.qWait(60)
        flush_layout(self.app, widget)
        QTest.qWait(20)


class C1ClearHistoryTests(_QtCase):
    """spec-v3811-ux §2 C1 + §6.1：可注入确认 + 三路径状态机。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        mgr = ConfigManager(Path(self.temp.name) / 'config.json')
        mgr.load_config()
        self.page = MediaReversePage(mgr)
        self.addCleanup(self._cleanup)
        self._settle(self.page)

    def _cleanup(self):
        self.page.deleteLater()
        QTest.qWait(20)
        reset_interface_scaling(self.app)

    def _seed(self, count=3):
        self.page._history = [
            {'time': f'2026-12-11 10:{index:02d}:00', 'mode': 'video',
             'source': f'src-{index}', 'text': f'result-{index}', 'artifact_path': ''}
            for index in range(count)
        ]
        self.page._save_history()
        self.page._refresh_history()

    @staticmethod
    def _text_baseline(widget):
        metrics = QFontMetrics(widget.font())
        rect = widget.geometry()
        return rect.top() + (rect.height() - metrics.height()) // 2 + metrics.ascent()

    def test_clear_button_visual_contract(self):
        button = self.page.clear_history_button
        self.assertEqual(button.text(), '清空记录')
        self.assertGreaterEqual(button.minimumHeight(), tokens.CONTROL_H)
        self.assertEqual(button.font().pixelSize(), tokens.FONT['caption'])
        # 右内距 CONTENT_INSET(16)，与标题基线差 ≤BASELINE_TOL(1)。
        rail = self.page.history_rail
        right_gap = rail.contentsRect().right() - button.geometry().right()
        self.assertLessEqual(abs(right_gap - tokens.CONTENT_INSET), tokens.INSET_TOL)
        title = self.page.findChild(QLabel, 'mediaReverseSection')
        self.assertIsNotNone(title)
        self.assertLessEqual(
            abs(self._text_baseline(button) - self._text_baseline(title)),
            tokens.BASELINE_TOL,
        )

    def test_confirm_path_clears_records_persists_and_shows_empty_state(self):
        self._seed(3)
        self.assertTrue(self.page.clear_history(
            3, confirm_fn=lambda count: QDialog.Accepted))
        self.assertEqual(self.page._history, [])
        self.assertEqual(json.loads(self.page._history_path.read_text(encoding='utf-8')), [])
        self.assertEqual(self.page.history_list.count(), 0)
        self.assertTrue(self.page.history_empty.isVisible())
        self.assertIn('暂无历史记录', self.page.empty_label.text())
        self.assertEqual(self.page.empty_label.font().pixelSize(), tokens.FONT['caption'])
        self.assertFalse(self.page.clear_history_button.isEnabled())

    def test_cancel_path_keeps_state_byte_for_byte(self):
        self._seed(3)
        before = json.dumps(self.page._history, ensure_ascii=False)
        cleared = []

        def on_clear():
            cleared.append(True)

        self.assertFalse(self.page.clear_history(
            3, confirm_fn=lambda count: QDialog.Rejected, on_clear=on_clear))
        self.assertEqual(cleared, [])
        self.assertEqual(json.dumps(self.page._history, ensure_ascii=False), before)
        self.assertEqual(json.loads(self.page._history_path.read_text(encoding='utf-8')),
                         json.loads(before))
        self.assertEqual(self.page.history_list.count(), 4)  # 3 行 + 1 日期头
        self.assertTrue(self.page.clear_history_button.isEnabled())

    def test_empty_history_disables_button_and_never_calls_confirm(self):
        self._seed(0)
        seen = []
        self.assertFalse(self.page.clear_history(
            0, confirm_fn=lambda count: seen.append(count) or QDialog.Accepted))
        self.assertEqual(seen, [])
        self.assertFalse(self.page.clear_history_button.isEnabled())
        self.assertIn('暂无记录', self.page.clear_history_button.toolTip())
        self.assertTrue(self.page.history_empty.isVisible())

    def test_default_confirm_dialog_defaults_to_cancel(self):
        """只构造对话框，不 exec_()：断言危险按钮文案与默认焦点在安全项。"""
        self._seed(2)
        dialog = self.page._build_clear_confirm_dialog(2)
        try:
            self.assertEqual(dialog.windowTitle(), '清空历史记录？')
            self.assertEqual(dialog.clearButton.text(), '清空记录')
            self.assertEqual(dialog.cancelButton.text(), '取消')
            self.assertIs(dialog.focusWidget(), dialog.cancelButton)
            body = dialog.findChild(QLabel, 'mediaReverseClearConfirmBody')
            self.assertIn('2', body.text())
        finally:
            dialog.deleteLater()
            QTest.qWait(10)


class _HistoryCase(_QtCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        cfg = ConfigManager(Path(self.temp.name) / 'config.json')
        cfg.load_config()
        self.page = HistoryPage(Mock(), cfg)
        self.addCleanup(self._cleanup)
        self._settle(self.page)
        self.long_name = '这是一个非常非常长的任务名称，用来验证 elide 与 tooltip 全名'
        now = time.time()
        self.page.update_history([
            dict(local_id='v1', kind='video', product='测试产品甲',
                 prompt_name=self.long_name, model='video-v2', status='completed',
                 created_at=now, finished_at=now, size_bytes=1024,
                 output_dir='', result_path='', task_id='task-1', error=''),
            dict(local_id='r1', kind='replica', project_id='p1', product='复刻项目乙',
                 prompt_name='爆款复刻任务名用于验证徽章不重叠' + self.long_name,
                 model='model-x', status='completed',
                 created_at=now - 1, finished_at=now - 1, size_bytes=2048,
                 output_dir='', result_path='', task_id='', error=''),
        ])
        QTest.qWait(40)
        flush_layout(self.app, self.page)
        self.page._column_relayout.flush()
        QTest.qWait(20)

    def _cleanup(self):
        self.page.deleteLater()
        QTest.qWait(20)
        reset_interface_scaling(self.app)

    def _option(self, column):
        index = self.page.table.model().index(0, column)
        option = QStyleOptionViewItem()
        option.rect = self.page.table.visualRect(index)
        option.font = self.page.table.font()
        return option, index

    def _label_rect_in_viewport(self, label):
        viewport = self.page.table.viewport()
        return QRect(label.mapTo(viewport, QPoint(0, 0)), label.size())


class F1ColumnBadgeTests(_HistoryCase):
    """spec-v3811-visual F1：列下限 + 徽章不相交 + tooltip 全名。"""

    def test_column_min_widths_and_task_name_stretch(self):
        header = self.page.table.horizontalHeader()
        self.assertGreaterEqual(header.sectionSize(2), tokens.COL_TYPE_MIN)
        self.assertGreaterEqual(header.sectionSize(3), tokens.COL_PRODUCT_MIN)
        self.assertGreaterEqual(header.sectionSize(4), TASK_NAME_MIN)

    def test_delete_button_accessible_name_tracks_count(self):
        button = self.page.delete_button
        self.page._selected_ids = set()
        self.page._sync_selection()
        self.assertEqual(button.accessibleName(), '删除已选中的 0 项')
        self.assertFalse(button.isEnabled())
        self.page._selected_ids = {self.page.records[0]['local_id']}
        self.page._sync_selection()
        self.assertEqual(button.accessibleName(), '删除已选中的 1 项')
        self.assertTrue(button.isEnabled())

    def test_user_resized_selection_column_survives_relayout(self):
        header = self.page.table.horizontalHeader()
        header.resizeSection(0, 120)
        self.page._fit_columns()
        self.assertEqual(header.sectionSize(0), 120)
        self.assertGreaterEqual(header.sectionSize(2), tokens.COL_TYPE_MIN)
        self.assertGreaterEqual(header.sectionSize(3), tokens.COL_PRODUCT_MIN)

    def test_badge_rects_do_not_intersect(self):
        option, index = self._option(3)
        badge = HistoryItemDelegate.badge_rect(option, index)
        self.assertEqual(badge.height(), tokens.BADGE_H)
        self.assertEqual(index.data(HistoryItemDelegate.BADGE_GLYPH_ROLE), '视')
        # 类型胶囊（第 2 列）与自绘徽章（第 3 列）两两不相交。
        type_tag = self.page.table.cellWidget(0, 2).findChild(QLabel)
        self.assertFalse(badge.intersects(self._label_rect_in_viewport(type_tag)))
        # 徽章↔文字 ≥BADGE_GAP，且不越出单元格右边界。
        self.assertLessEqual(badge.right() + tokens.BADGE_GAP, option.rect.right())
        # 跨行徽章也不相交。
        second, second_index = self._option(3)
        second.rect = self.page.table.visualRect(
            self.page.table.model().index(1, 3))
        second_badge = HistoryItemDelegate.badge_rect(second, second_index)
        self.assertFalse(badge.intersects(second_badge))

    def test_task_name_tooltip_is_full_name(self):
        for row in range(self.page.table.rowCount()):
            item = self.page.table.item(row, 4)
            self.assertIsNotNone(item)
            self.assertIn('任务名称', item.toolTip())
            self.assertGreaterEqual(len(item.toolTip()), 12)
        self.assertTrue(self.long_name in [
            self.page.table.item(row, 4).toolTip()
            for row in range(self.page.table.rowCount())])


class F2RowBaselineTests(_HistoryCase):
    """spec-v3811-visual F2：行高 40 + 垂直居中 + 徽章/时间同基线。"""

    def test_row_height_and_vertical_alignment(self):
        self.assertEqual(self.page.table.rowHeight(0), tokens.TABLE_ROW_H)
        for row in range(self.page.table.rowCount()):
            for column in range(1, self.page.table.columnCount()):
                item = self.page.table.item(row, column)
                if item is not None:
                    self.assertTrue(item.textAlignment() & Qt.AlignVCenter,
                                    f'cell({row},{column}) 未垂直居中')

    def test_status_tag_and_time_line_share_baseline(self):
        status_tag = self.page.table.cellWidget(0, 6).findChild(QLabel)
        self.assertEqual(status_tag.height(), tokens.TABLE_CELL_LINE_H)
        status_bottom = self._label_rect_in_viewport(status_tag).bottom()
        option, _ = self._option(8)
        time_line = HistoryItemDelegate.time_line_rect(option)
        self.assertEqual(time_line.height(), tokens.TABLE_CELL_LINE_H)
        self.assertLessEqual(abs(status_bottom - time_line.bottom()),
                             tokens.BASELINE_TOL)
        self.assertEqual(option.rect.right() - time_line.right(),
                         tokens.CONTENT_INSET)


if __name__ == '__main__':
    unittest.main()
