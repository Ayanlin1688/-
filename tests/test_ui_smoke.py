import os
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from core.config_manager import ConfigManager

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication
from PyQt5.QtWidgets import QLabel, QListWidget
from PyQt5.QtCore import QCoreApplication
from PyQt5.QtTest import QTest

from ui.main_window import MainWindow
from test_task_manager import wait_until
from tests.qt_scale_support import flush_layout, reset_interface_scaling


class UiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        self.temp = tempfile.TemporaryDirectory()
        config = ConfigManager(Path(self.temp.name) / 'config.json')
        # Keep the configured cap deterministic while the window width
        # supplies the effective scale used by geometry assertions.
        config.config['appearance']['ui_scale'] = '1.0'
        # MainWindow reloads the manager from disk during construction, so
        # persist the explicit baseline before handing it to the window.
        config.save_config()
        self.window = MainWindow(config, network_time=False)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        QTest.qWait(20)
        self.temp.cleanup()

    def test_window_contains_navigation_pages_and_workspace_controls(self):
        window = self.window
        self.assertEqual(window.windowTitle(), "LIN AIGC 自动化客户端")
        self.assertEqual(window.brand_logo.title_text, window.windowTitle())
        self.assertFalse(window.windowIcon().isNull())
        self.assertTrue(hasattr(window, "workspace_page"))
        self.assertTrue(hasattr(window, "ecommerce_page"))
        self.assertEqual(window.ecommerce_page.objectName(), 'ecommercePage')
        self.assertEqual(window.replica_page.objectName(), 'replicaPage')
        self.assertEqual(window.media_reverse_page.objectName(), 'mediaReversePage')
        self.assertEqual([item.text() for item in window._nav_items],
                         ['工作台', '图片生成', '视频制作', '爆款复刻',
                          '图片/视频反推', '电商图制作', '任务历史', '设置'])
        self.assertTrue(hasattr(window, "history_page"))
        self.assertTrue(hasattr(window, "settings_page"))
        self.assertEqual(window.workspace_page.queue_panel.list.count(), 0)
        self.assertEqual(window.history_page.table.rowCount(), 0)
        self.assertIn("开始生成", window.workspace_page.start_button.text())
        window.close()

    def test_queue_and_recent_items_are_fluent_row_widgets(self):
        window = self.window
        task = dict(prompt_name='真实任务', status='completed', result_path=str(Path(self.temp.name) / '结果.mp4'), finished_at='2026-09-10T12:00:00')
        window.workspace_page.queue_panel.update_tasks([task])
        window.workspace_page.recent_panel.update_history([task])
        queue = window.workspace_page.queue_panel.list
        recent = window.workspace_page.recent_panel.list
        self.assertIsNotNone(queue.itemWidget(queue.item(0)))
        self.assertIsNotNone(recent)
        self.assertIsNotNone(recent.itemWidget(recent.item(0)))
        self.assertNotIn("✅", queue.item(0).text())
        window.close()

    def test_catalog_and_credentials_signals_refresh_both_manual_pages(self):
        image, video = self.window.image_generation_page, self.window.video_creation_page
        with patch.object(image, '_refresh_models') as refresh_image, patch.object(video, '_refresh_models') as refresh_video:
            self.window.model_catalog.changed.emit(self.window.model_catalog.snapshot())
            self.assertEqual(refresh_image.call_count, 1)
            self.assertEqual(refresh_video.call_count, 1)
            self.window.settings_page.api_credentials_changed.emit()
            self.assertGreaterEqual(refresh_image.call_count, 2)
            self.assertGreaterEqual(refresh_video.call_count, 2)

    def test_catalog_and_credentials_signals_refresh_replica_directory(self):
        page = self.window.replica_page
        with patch.object(page, 'set_catalog') as refresh:
            self.window.model_catalog.changed.emit(self.window.model_catalog.snapshot())
            self.assertEqual(refresh.call_count, 1)
            self.window.settings_page.api_credentials_changed.emit()
            self.assertEqual(refresh.call_count, 2)

    def test_replica_project_changes_refresh_task_history(self):
        project = self.window.replica_page.repository.create(
            title='历史刷新项目', prompt='等待生成', model='video-v3')
        self.window.replica_page.history_changed.emit()

        records = [record for record in self.window.history_page._all_records
                   if record.get('project_id') == project['id']]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['status'], 'waiting')

    def test_close_waits_for_replica_request_after_general_deadline(self):
        from PyQt5.QtGui import QCloseEvent
        window = self.window
        window._closing = True
        window._close_deadline = 0
        with patch.object(window.replica_page, 'has_active_tasks', return_value=True), \
                patch.object(QApplication, 'quit') as quit_app:
            window._finish_close()
            quit_app.assert_not_called()
            event = QCloseEvent()
            window.closeEvent(event)
            self.assertFalse(event.isAccepted())
        window._closing = False

    def test_navigation_brand_and_titlebar_show_english_title_only_once(self):
        """W2 契约迁移（2026-12-05）：品牌名只在侧栏品牌区出现一次。

        旧契约：原生 titleBar 在侧栏收起时显示 APP_NAME，展开时由 brand_logo 承担。
        新契约：原生 titleBar 文本恒为空（只留窗口按钮与拖动热区），
        品牌识别由 ShellBrandRow 承担，页面标题由 ShellTitleBar 承担。
        """
        self.window.show()
        flush_layout(self.app, self.window)

        native = getattr(self.window.titleBar, 'titleLabel', None)
        if native is not None:
            self.assertEqual(native.text(), '', '原生标题栏不得再写标题')
            self.assertFalse(native.isVisible(), '原生标题栏文本必须隐藏')

        sidebar = self.window._shell_sidebar
        brand = sidebar.brand_row
        self.assertEqual(brand.name_label.text(), 'LIN AIGC')

        for expanded in (True, False, True):
            sidebar.set_expanded(expanded)
            QTest.qWait(30)
            self.assertEqual(brand.name_label.isVisible(), expanded,
                             '品牌名只在展开态显示一次')
        # 旧导航里的 brand_logo 已整体隐藏、不再参与外壳状态（W5 退役范围）。
        self.assertFalse(self.window.navigationInterface.isVisible())

    def test_advanced_parameters_toggle_with_collapsible_state(self):
        window = self.window
        window.show()
        QCoreApplication.processEvents()
        window.workspace_page.open_controls()
        QTest.qWait(50)
        card = window.workspace_page.params_card
        self.assertTrue(card.advanced.isVisible())
        card.toggle_advanced()
        wait_until(lambda: not card.advanced.isVisible(), timeout=5000)
        self.assertFalse(card.advanced.isVisible())
        card.toggle_advanced()
        wait_until(lambda: card.advanced.isVisible(), timeout=5000)
        self.assertTrue(card.advanced.isVisible())
        window.close()


if __name__ == "__main__":
    unittest.main()
