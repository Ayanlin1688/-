"""The built-in connection is the only user-editable service."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QAbstractButton, QLabel
from qfluentwidgets import LineEdit

from core.builtin_relay import BUILTIN_RELAY
from core.config_manager import ConfigManager
from core.line_routing import resolve_line
from ui.main_window import MainWindow
from test_task_manager import wait_until


class StationConnectionRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.config.config['api'].update(api_key='fixture-before', upload_api_key='fixture-upload')
        self.config.config['stations'] = [
            dict(id='old', name='aigcjiance', enabled=True,
                 base_url='https://old.invalid/v1', api_key='fixture-old',
                 upload_api_key='fixture-station-upload'),
            dict(id='deepseek', name='官方 DeepSeek', enabled=True,
                 base_url='https://api.deepseek.com/v1', api_key='fixture-other')]
        self.config.config['line_routing'] = dict(video='deepseek', chat='deepseek', image='deepseek')
        self.config.save_config()
        self.config.load_config()
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        QTest.qWait(50)
        self.settings = self.window.settings_page

    def tearDown(self):
        self.window.close()
        wait_until(lambda: not self.window._background_busy())
        self.window.deleteLater()
        QTest.qWait(30)
        self.temp.cleanup()

    def test_only_key_and_builtin_status_are_exposed(self):
        self.assertEqual(self.settings._current_page_key(), 'api')
        content = self.settings._pages['api'][1]
        edits = content.findChildren(LineEdit)
        self.assertEqual(edits, [self.settings.api_key])
        self.assertEqual(self.settings.api_key.echoMode(), LineEdit.Password)
        self.assertFalse(hasattr(self.settings, 'base_url'))
        self.assertFalse(hasattr(self.settings, 'upload_url'))
        self.assertFalse(hasattr(self.settings, 'upload_key'))
        texts = ' '.join(w.text() for w in content.findChildren(QLabel))
        self.assertIn('内置中转站 · aigcjiance', texts)
        self.assertIn('已内置', texts)
        self.assertIn('视频 / 文本 / 生图', texts)
        self.assertIn('地址已内置，无需填写', texts)
        self.assertNotIn('https://', texts)
        buttons = [w.text() for w in self.settings.findChildren(QAbstractButton)]
        self.assertTrue(any('保存' in text for text in buttons))
        self.assertTrue(any('测试' in text for text in buttons))
        self.assertFalse(any('新增中转站' in text or '删除该中转站' in text or 'DeepSeek' in text for text in buttons))
        self.assertNotIn('station-new', self.settings._pages)
        self.assertFalse(any(key.startswith('station:') for key in self.settings._pages))

    def test_replacing_key_persists_and_rebinds_all_routes(self):
        self.settings.api_key.setText('fixture-after')
        config = self.config.config
        builtin = next(s for s in config['stations'] if s['id'] == config['stations_active'])
        self.assertEqual(config['api']['api_key'], 'fixture-after')
        self.assertEqual(builtin['api_key'], 'fixture-after')
        self.assertEqual(config['api']['upload_api_key'], 'fixture-upload')
        self.assertEqual(builtin['upload_api_key'], 'fixture-station-upload')
        self.assertEqual(next(s for s in config['stations'] if s['id'] == 'deepseek')['api_key'], 'fixture-other')
        for kind in ('video', 'chat', 'image'):
            line = resolve_line(config, kind)
            self.assertEqual(line['base_url'], BUILTIN_RELAY['base_url'])
            self.assertEqual(line['api_key'], 'fixture-after')
            self.assertEqual(line['upload_api_key'], 'fixture-upload')
        self.assertEqual(self.window.model_catalog.catalog.base_url, BUILTIN_RELAY['base_url'])
        self.assertEqual(self.window.model_catalog.catalog.api_key, 'fixture-after')
        restored = ConfigManager(self.config.path).load_config()
        self.assertEqual(restored['api']['api_key'], 'fixture-after')
        self.assertEqual(restored['api']['upload_api_key'], 'fixture-upload')


if __name__ == '__main__':
    unittest.main()
