"""P1 acceptance: unified list/table interaction and four-piece empty states."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QWidget

from core.config_manager import ConfigManager
from core.i18n import tr
from ui.components.empty_state import EmptyStateWidget
from ui.tokens import px
from ui.pages.history_page import HISTORY_ROW_HEIGHT  # v3.8.11 F2：行高 38→40


class P1ListAndEmptyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _config(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        manager = ConfigManager(Path(temp.name) / 'config.json')
        manager.load_config()
        return manager

    def _history_page(self, records=()):
        from ui.pages.history_page import HistoryPage
        page = HistoryPage(Mock(), self._config())
        self.addCleanup(page.deleteLater)
        page.update_history(list(records))
        page.show()
        QTest.qWait(30)
        return page

    def _record(self, index):
        return dict(local_id=f'h{index}', status='completed',
                    prompt_name=f'task-{index}', product='demo',
                    model='video-v3', created_at='2026-12-07T10:01:00',
                    finished_at='2026-12-07T10:02:00', size_bytes=1024)

    # -- A: history table ------------------------------------------------
    def test_history_table_unified_interaction(self):
        page = self._history_page([self._record(i) for i in range(3)])
        table = page.table
        self.assertTrue(table.alternatingRowColors())
        self.assertEqual(table.verticalHeader().defaultSectionSize(), px(HISTORY_ROW_HEIGHT))
        self.assertEqual(table.rowHeight(0), px(HISTORY_ROW_HEIGHT))
        self.assertEqual(table.horizontalScrollBarPolicy(), Qt.ScrollBarAlwaysOff)
        self.assertIn('width:%dpx' % px(6), table.styleSheet().replace(' ', ''))
        table.setCurrentCell(0, 1)
        self.assertEqual(table.currentRow(), 0)
        QTest.keyClick(table, Qt.Key_Down)
        self.assertEqual(table.currentRow(), 1)
        QTest.keyClick(table, Qt.Key_End)
        self.assertEqual(table.currentRow(), 2)
        QTest.keyClick(table, Qt.Key_Home)
        self.assertEqual(table.currentRow(), 0)
        QTest.keyClick(table, Qt.Key_Up)
        self.assertEqual(table.currentRow(), 0)

    # -- A: ecommerce card list ------------------------------------------
    def test_ecommerce_task_list_unified_interaction(self):
        from ui.components.ecommerce_task_list import EcommerceTaskList
        panel = EcommerceTaskList(lambda status: status)
        self.addCleanup(panel.deleteLater)
        groups = [dict(group_id=f'g{i}', status='succeeded', created_at='2026-12-07T10:01:00')
                  for i in range(3)]
        panel.update_groups(groups)
        panel.show()
        QTest.qWait(30)
        cards = [panel.card_for(group['group_id']) for group in groups]
        self.assertEqual(len({card.minimumHeight() for card in cards}), 1)
        self.assertEqual(panel.rows_scroll.horizontalScrollBarPolicy(),
                         Qt.ScrollBarAlwaysOff)
        self.assertIn('width:%dpx' % px(6),
                      panel.rows_scroll.verticalScrollBar().styleSheet().replace(' ', ''))
        panel.setFocus()
        QTest.keyClick(panel, Qt.Key_Down)
        self.assertTrue(cards[0]._active)
        QTest.keyClick(panel, Qt.Key_Down)
        self.assertTrue(cards[1]._active)
        self.assertFalse(cards[0]._active)
        QTest.keyClick(panel, Qt.Key_End)
        self.assertTrue(cards[2]._active)
        QTest.keyClick(panel, Qt.Key_Home)
        self.assertTrue(cards[0]._active)

    # -- A: workspace task table -----------------------------------------
    def test_workspace_task_table_unified_interaction(self):
        from ui.widgets.workspace_task_table import WorkspaceTaskTable
        panel = WorkspaceTaskTable(self._config().config['workspace'])
        self.addCleanup(panel.deleteLater)
        tasks = [dict(local_id=f'w{i}', prompt_path=f'C:/x/{i}.txt',
                      prompt_name=f'task-{i}', status='waiting', images=[],
                      progress=0) for i in range(3)]
        panel.update_tasks(tasks)
        panel.show()
        QTest.qWait(30)
        self.assertEqual(panel.list.horizontalScrollBarPolicy(), Qt.ScrollBarAlwaysOff)
        self.assertEqual(panel.table_scroll.horizontalScrollBarPolicy(),
                         Qt.ScrollBarAlwaysOff)
        self.assertIn('width:%dpx' % px(6),
                      panel.list.verticalScrollBar().styleSheet().replace(' ', ''))
        panel.list.setCurrentRow(0)
        self.assertEqual(panel.list.currentRow(), 0)
        QTest.keyClick(panel.list, Qt.Key_Down)
        self.assertEqual(panel.list.currentRow(), 1)
        QTest.keyClick(panel.list, Qt.Key_End)
        self.assertEqual(panel.list.currentRow(), 2)
        QTest.keyClick(panel.list, Qt.Key_Home)
        self.assertEqual(panel.list.currentRow(), 0)

    # -- B: shared component ---------------------------------------------
    def test_empty_state_widget_has_four_pieces_and_real_action(self):
        hits = []
        widget = EmptyStateWidget(title=tr('暂无任务'), caption=tr('暂无历史记录'),
                                  action=tr('选择目录'), action_slot=lambda: hits.append(1))
        self.addCleanup(widget.deleteLater)
        self.assertEqual(widget.icon_widget.objectName(), 'emptyStateIcon')
        self.assertGreater(widget.icon_widget.width(), 0)
        self.assertIsNotNone(widget.findChild(QLabel, 'emptyStateTitle'))
        self.assertIsNotNone(widget.findChild(QLabel, 'emptyStateCaption'))
        self.assertGreaterEqual(widget.action_button.minimumHeight(), px(32))
        widget.action_button.click()
        self.assertEqual(hits, [1])

    # -- B: every page, settings explicitly excluded ---------------------
    def test_all_pages_have_four_piece_empty_states(self):
        from PyQt5.QtGui import QFont
        from core.config_manager import ConfigManager
        from ui.main_window import MainWindow
        from tests.qt_scale_support import reset_interface_scaling
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        manager = ConfigManager(Path(temp.name) / 'config.json')
        manager.load_config()
        # MainWindow 会把 app 字体改成 9pt 并装应用级 InterfaceScaler / 套皮钩子；
        # 不还原会污染后续 fixture 的字体度量（如 replica 参数栏换行判定）。
        # 基线状态必须在构造 MainWindow 之前捕获。
        font_before = QFont(self.app.font())
        font_flag_before = getattr(self.app, '_yanlin_ui_font_initialized', None)
        skin_filter_before = getattr(self.app, '_studioSkinFilter', None)
        window = MainWindow(manager, network_time=False)

        def _restore_window_state():
            window.close()
            window.deleteLater()
            from PyQt5.QtCore import QEvent
            QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            reset_interface_scaling(self.app)
            self.app.setFont(font_before)
            # 套皮/缩放的 Show 钩子可能延迟重贴 app 字体，processEvents 后再钉一次。
            self.app.processEvents()
            self.app.setFont(font_before)
            if font_flag_before is None:
                try:
                    delattr(self.app, '_yanlin_ui_font_initialized')
                except AttributeError:
                    pass
            else:
                self.app._yanlin_ui_font_initialized = font_flag_before
            skin_filter_after = getattr(self.app, '_studioSkinFilter', None)
            if skin_filter_after is not skin_filter_before:
                if skin_filter_after is not None:
                    self.app.removeEventFilter(skin_filter_after)
                if skin_filter_before is None:
                    try:
                        delattr(self.app, '_studioSkinFilter')
                    except AttributeError:
                        pass

        self.addCleanup(_restore_window_state)
        window.show()
        QTest.qWait(200)

        def four(widget, icon, title, caption, action):
            self.assertIsNotNone(widget, 'missing empty-state host')
            self.assertIsNotNone(icon, 'empty state missing icon')
            self.assertTrue(title.text(), 'empty state missing title')
            self.assertTrue(caption.text(), 'empty state missing caption')
            self.assertTrue(action.text(), 'empty state missing action')
            self.assertGreaterEqual(action.minimumHeight(), px(28))

        workspace = window.workspace_page
        four(workspace.queue_panel.empty_panel, workspace.queue_panel.empty_icon,
             workspace.queue_panel.empty_label, workspace.queue_panel.empty_hint,
             workspace.queue_panel.empty_button)
        four(workspace.recent_panel.empty_state,
             workspace.recent_panel.empty_icon,
             workspace.recent_panel.empty_label, workspace.recent_panel.empty_hint,
             workspace.recent_panel.empty_action)

        history = window.history_page
        self.assertIsInstance(history.empty_view, EmptyStateWidget)
        four(history.empty_view, history.empty_view.icon_widget,
             history.empty_view.title_label, history.empty_view.caption_label,
             history.empty_view.action_button)

        ecommerce = window.ecommerce_page
        empty = ecommerce.empty_state.findChild(EmptyStateWidget)
        self.assertIsNotNone(empty)
        four(empty, empty.icon_widget, empty.title_label,
             empty.caption_label, empty.action_button)

        image = window.image_generation_page
        strip = image.reference_drop_strip
        four(strip, strip.icon_label, strip.title_label, strip.text_label,
             strip.action_button)

        video = window.video_creation_page
        four(video.preview_empty_page,
             video.preview_empty_page.findChild(QWidget, 'videoEmptyIcon'),
             video.preview_empty_title, video.preview_empty,
             video.preview_empty_play)

        replica = window.replica_page
        four(replica.video_empty,
             replica.video_empty.findChild(QWidget, 'emptyStateIcon'),
             replica.video_empty.title_label, replica.video_empty.subtitle_label,
             replica.video_empty.action_button)

        reverse = window.media_reverse_page
        self.assertIsInstance(reverse.history_empty, EmptyStateWidget)
        four(reverse.history_empty, reverse.history_empty.icon_widget,
             reverse.history_empty.title_label, reverse.history_empty.caption_label,
             reverse.history_empty.action_button)

        batch = window.ecommerce_page.batch_page
        four(batch.rows_empty, batch.rows_empty.icon_widget,
             batch.rows_empty.title_label, batch.rows_empty.caption_label,
             batch.rows_empty.action_button)

        # Settings is a form page and is intentionally excluded.
        self.assertIsNone(window.settings_page.findChild(EmptyStateWidget))


if __name__ == '__main__':
    unittest.main()
