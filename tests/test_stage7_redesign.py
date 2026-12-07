"""Stage 7 acceptance: workspace layout, rounded chrome and built-in connection."""
import copy
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QAbstractButton, QLabel
from PyQt5.QtTest import QTest
from qfluentwidgets import LineEdit
from core.builtin_relay import BUILTIN_RELAY
from core.config_manager import ConfigManager
from core.line_routing import resolve_line
from ui.main_window import MainWindow
from ui.shell.tokens import SHELL_WIDTH
from ui.tokens import px
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from test_task_manager import wait_until


class RedesignLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.temp = tempfile.TemporaryDirectory()
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.config.load_config()
        self.window = MainWindow(self.config, network_time=False)
        self.window.resize(1600, 1020)
        self.window.show()
        flush_layout(self.app, self.window)

    def tearDown(self):
        self.window.close()
        wait_until(lambda: not self.window._background_busy())
        self.window.deleteLater()
        QTest.qWait(30)
        reset_interface_scaling(self.app)
        self.temp.cleanup()

    def test_table_columns_share_one_width_source_and_chips_stay_compact(self):
        page = self.window.workspace_page
        tasks = [dict(prompt_name=f'任务{i}', model='video-v3', images=[], status='processing' if i < 2 else 'waiting')
                 for i in range(4)]
        page._tasks_updated(tasks)
        QTest.qWait(120)
        table = page.queue_panel
        table._apply_column_widths()
        QTest.qWait(60)
        header = [table._header_grid.columnMinimumWidth(i) for i in range(12)]
        for row in table.rows:
            self.assertEqual([row.grid.columnMinimumWidth(i) for i in range(12)], header,
                             '表头与数据行必须使用同一列宽解析结果')
        self.assertLessEqual(header[1], 340, '提示词列不得无限拉伸产生空白死区')
        row = table.rows[0]
        self.assertLessEqual(row.status_label.width(), 112)
        self.assertFalse(row.status_label.geometry().intersects(row.more_button.geometry()),
                         '状态胶囊与行尾操作按钮不得重叠')
        self.assertGreaterEqual(row.more_button.width(), 24)

    def test_rounded_window_frame_and_navigation_spacing(self):
        self.assertTrue(self.window.testAttribute(Qt.WA_TranslucentBackground))
        margin = self.window._window_margins_px()
        self.assertEqual(margin, px(8))
        self.assertEqual(self.window.hBoxLayout.contentsMargins().left(), px(8))
        self.assertEqual(self.window.titleBar.x(), px(8))
        self.assertEqual(len(self.window.workspace_page.queue_panel.rows), 0)
        item = next(it for it in self.window._shell_sidebar._items
                    if it._key == self.window.workspace_page.objectName())
        self.assertEqual(item.height(), px(SHELL_WIDTH['nav_row']))


class RelayStationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.config.load_config()
        self.config.config['api'].update(base_url='https://relay.alpha.example/v1', api_key='fixture-before',
                                         upload_url='https://relay.alpha.example/upload',
                                         upload_api_key='fixture-upload')
        self.legacy_station = dict(id='alpha', name='Alpha', base_url='https://relay.alpha.example/v1',
                                   api_key='fixture-legacy', upload_url='https://relay.alpha.example/upload',
                                   upload_api_key='fixture-legacy-upload', capabilities=['video'], enabled=True)
        self.config.config['stations'].append(copy.deepcopy(self.legacy_station))
        self.config.config['line_routing'] = {kind: 'alpha' for kind in ('video', 'chat', 'image')}
        self.config.save_config()
        self.window = MainWindow(self.config, network_time=False)
        self.window.show()
        QTest.qWait(100)
        self.settings = self.window.settings_page

    def tearDown(self):
        self.window.close()
        wait_until(lambda: not self.window._background_busy())
        self.window.deleteLater(); QTest.qWait(30)
        self.temp.cleanup()

    def test_builtin_connection_keeps_legacy_station_data_and_persists_key(self):
        config = self.config.config
        stations = self.settings._stations()
        self.assertEqual(len(stations), 2)
        builtin = next(station for station in stations if station['id'] == config['stations_active'])
        self.assertEqual(builtin['name'], BUILTIN_RELAY['name'])
        self.assertEqual(builtin['base_url'], BUILTIN_RELAY['base_url'])
        self.assertEqual(builtin['upload_url'], BUILTIN_RELAY['upload_url'])
        self.assertEqual(builtin['capabilities'], BUILTIN_RELAY['capabilities'])
        self.assertTrue(builtin['enabled'])
        self.assertEqual(next(station for station in stations if station['id'] == 'alpha'), self.legacy_station)
        content = self.settings._pages['api'][1]
        self.assertEqual(content.findChildren(LineEdit), [self.settings.api_key])
        labels = ' '.join(label.text() for label in content.findChildren(QLabel))
        self.assertIn('内置中转站 · aigcjiance', labels)
        self.assertIn('地址已内置，无需填写', labels)
        self.assertNotIn('relay.alpha.example', labels)
        self.assertNotIn('station-new', self.settings._pages)
        self.assertFalse(any(key.startswith('station:') for key in self.settings._pages))
        self.settings.api_key.setText('fixture-after')
        save = [button for button in content.findChildren(QAbstractButton) if button.text() == '保存']
        self.assertEqual(len(save), 1)
        save[0].click()
        self.assertEqual(builtin['api_key'], 'fixture-after')
        self.assertEqual(config['api']['upload_api_key'], 'fixture-upload')
        for kind in ('video', 'chat', 'image'):
            line = resolve_line(config, kind)
            self.assertEqual(line['base_url'], BUILTIN_RELAY['base_url'])
            self.assertEqual(line['api_key'], 'fixture-after')
            self.assertEqual(line['upload_api_key'], 'fixture-upload')
        restored = ConfigManager(self.config.path).load_config()
        self.assertEqual(restored['stations'], config['stations'])
        self.assertEqual(restored['api'], config['api'])
        self.assertEqual(restored['line_routing'], {kind: 'active' for kind in ('video', 'chat', 'image')})

    def test_settings_rail_navigates_all_categories(self):
        names = list(self.settings._rail_buttons.keys())
        self.assertGreaterEqual(len(names), 8)
        for name, button in self.settings._rail_buttons.items():
            button.click()
            QTest.qWait(20)
            self.assertTrue(button.property('railActive'), f'{name} 分类应获得激活态')


if __name__ == '__main__':
    unittest.main()
