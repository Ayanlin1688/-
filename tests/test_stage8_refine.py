"""Stage 8 acceptance: toolbar alignment, dialogs and built-in API navigation."""
import copy
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QLabel
from PyQt5.QtTest import QTest
from qfluentwidgets import LineEdit
from core.config_manager import ConfigManager
from ui.main_window import MainWindow
from ui.components.studio_dialog import StudioDialog
from ui.components.match_dialog import MatchDialog
from ui.components.model_selector import ModelComboBox
from ui.tokens import px
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from test_task_manager import wait_until


class Round2RefineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.temp = tempfile.TemporaryDirectory()
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.config.load_config()
        self.config.config['paths'] = {'prompts': '', 'images': '', 'output': ''}
        self.config.save_config()
        self.window = MainWindow(self.config, network_time=False)
        self.window.resize(1467, 951)
        self.window.show()
        flush_layout(self.app, self.window)

    def tearDown(self):
        self.window.close()
        wait_until(lambda: not self.window._background_busy())
        self.window.deleteLater()
        QTest.qWait(30)
        reset_interface_scaling(self.app)
        self.temp.cleanup()

    def test_toolbar_controls_share_one_height_and_empty_state(self):
        panel = self.window.workspace_page.queue_panel
        heights = {name: getattr(panel, name).height() for name in
                   ('filter_box', 'match_button', 'more_button')}
        self.assertEqual(set(heights.values()), {px(32)}, heights)
        for name in heights:
            self.assertTrue(getattr(panel, name).isVisible(), name)
        for name in ('reset_models_button', 'params_button', 'cancel_button'):
            self.assertFalse(getattr(panel, name).isVisible(), name)
        menu = panel.build_more_menu()
        try:
            self.assertEqual([action.text() for action in menu.actions()],
                             ['重置模型识别', '生成参数', '取消全部'])
        finally:
            menu.deleteLater()
        self.assertTrue(panel.empty_panel.isVisible())
        self.assertFalse(panel.list.isVisible())
        self.assertEqual(panel.empty_button.height(), px(32))
        self.assertIn('选择目录', panel.empty_button.text())

    def test_titlebar_gap_and_dialog_chrome(self):
        QTest.qWait(120)  # 等待标题栏补丁/外壳装配完成
        # W2/G08：标题唯一落在内容区头部行；原生 titleBar 不再承载标题，
        # 旧的 _studio_gap（原生标题 x≥26 防徽标遮挡）随之退役。
        shell_title = self.window._shell_titlebar.title_label
        self.assertTrue(shell_title.isVisible())
        native_titles = [c for c in self.window.titleBar.children()
                         if hasattr(c, 'text') and callable(getattr(c, 'text', None))
                         and c.text() == self.window.windowTitle()]
        self.assertFalse(any(c.isVisible() for c in native_titles))
        self.assertGreaterEqual(shell_title.x(), 0)

        page = self.window.workspace_page
        page.open_controls()
        wait_until(lambda: page.controls_dialog.isVisible(), timeout=5000)
        dlg = page.controls_dialog
        self.assertIsInstance(dlg, StudioDialog)
        self.assertEqual(dlg.header.title_label.text(), '生成参数与任务详情')
        image = dlg.grab().toImage()
        corner = image.pixelColor(3, 3)
        self.assertEqual(corner.alpha(), 0, '弹窗四角应为圆角（透明）')
        inside = image.pixelColor(40, 40)
        self.assertEqual(inside.alpha(), 255)
        self.assertGreaterEqual(page.data_source.fields['prompts'].width(), 400)
        dlg.close(); QTest.qWait(120)

    def test_match_dialog_uses_studio_chrome(self):
        md = MatchDialog(self.window, log_callback=lambda *a: None, config_manager=self.config, matches=[])
        md.resize(1000, 680); md.show()
        QTest.qWait(200)
        self.assertEqual(md.header.title_label.text(), '图片与提示词匹配详情')
        image = md.grab().toImage()
        self.assertEqual(image.pixelColor(3, 3).alpha(), 0)
        md.close(); QTest.qWait(120)

    def test_model_combo_shows_compact_closed_text(self):
        combo = ModelComboBox(self.window)
        combo.resize(340, 33)
        records = {'video-v3': {'id': 'video-v3', 'kind': 'video', 'protocol_known': True,
                                'resolutions': ['720p', '1080p'], 'pricing_text': '计费未提供'}}
        full = 'video-v3 · 720p / 1080p · 计费未提供'
        combo._compact[full] = 'video-v3 · 720p'
        combo.setText(full)
        shown = combo.text() if not callable(getattr(combo, 'text', None)) else combo.text()
        self.assertIn('video-v3', str(shown))
        self.assertNotIn('计费', str(shown))

    def test_builtin_api_navigation_and_status(self):
        settings = self.window.settings_page
        self.window.switchTo(settings)
        QTest.qWait(200)
        self.assertEqual(settings._station_nav_buttons, {})
        self.assertNotIn('中转站管理', settings._rail_buttons)
        self.assertNotIn('station-new', settings._pages)
        self.assertFalse(any(key.startswith('station:') for key in settings._pages))
        self.assertIn('当前线路', settings.api_group.titleLabel.text())
        settings._page_buttons['api'].click()
        QTest.qWait(120)
        self.assertEqual(settings._current_page_key(), 'api')
        self.assertTrue(settings._page_buttons['api'].property('railActive'))
        content = settings._pages['api'][1]
        self.assertEqual(content.findChildren(LineEdit), [settings.api_key])
        self.assertEqual(settings.api_key.echoMode(), LineEdit.Password)
        labels = ' '.join(label.text() for label in content.findChildren(QLabel))
        self.assertIn('内置中转站 · aigcjiance', labels)
        self.assertIn('已内置', labels)
        self.assertIn('地址已内置，无需填写', labels)
        self.assertNotIn('https://', labels)
        self.assertNotIn('kkone.vip', labels)
        # 滚动联动不应崩溃且能高亮某个分类（切到长页面后滚动）
        settings._switch_page('task')
        QTest.qWait(80)
        settings.scroll.verticalScrollBar().setValue(600)
        QTest.qWait(120)
        active = [b for b in settings._rail_buttons.values() if b.property('railActive')]
        self.assertEqual(active, [settings._page_buttons['task']])


if __name__ == '__main__':
    unittest.main()
