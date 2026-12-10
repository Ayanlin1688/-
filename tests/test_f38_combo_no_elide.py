"""F3：四档宽度下所有 ComboBox 的所有条目不得被省略号截断。

基线 819bff4 审计发现工作台任务队列筛选框宽 72px/可用 32px，
"等待中/生成中/已暂停/提交待确认" 等被截断；同类问题还出现在
复刻页状态筛选、历史页状态/类型筛选。修复统一走 ui.responsive.fit_combo_width
（按当前语言所有 item 最宽文本 + reserve 设 minimumWidth，retranslate 后重算）。
本测试用与 helper 相同的 reserve 口径复算，确保 elidedText(item) == item。
"""
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFontMetrics
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from qfluentwidgets import ComboBox

from core.config_manager import ConfigManager
from ui.main_window import MainWindow
from ui.responsive import COMBO_TEXT_RESERVE
from tests.qt_scale_support import flush_layout, reset_interface_scaling

SIZES = ((1024, 700), (1280, 800), (1440, 900), (1920, 1080))
PAGES = ('workspace_page', 'image_generation_page', 'video_creation_page',
         'replica_page', 'media_reverse_page', 'ecommerce_page', 'history_page', 'settings_page')


class ComboNoElideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        self.tmp = tempfile.TemporaryDirectory()
        self.config = ConfigManager(Path(self.tmp.name) / 'config.json')
        self.config.config['appearance']['reduce_motion'] = True
        self.config.save_config()
        self.window = MainWindow(self.config, network_time=False, model_sync=False)

    def tearDown(self):
        self.window.close()
        self.tmp.cleanup()

    def test_all_combo_items_are_not_elided_at_four_widths(self):
        truncations = []
        checked = 0
        for w, h in SIZES:
            self.window.resize(w, h)
            self.window.show()
            QTest.qWait(120)
            flush_layout(self.app, self.window)
            for key in PAGES:
                page = getattr(self.window, key)
                self.window.switchTo(page)
                QTest.qWait(60)
                flush_layout(self.app, self.window)
                for combo in [c for c in page.findChildren(ComboBox) if c.isVisible()]:
                    if combo.count() == 0:
                        continue
                    metrics = QFontMetrics(combo.font())
                    available = max(1, combo.width() - COMBO_TEXT_RESERVE)
                    for i in range(combo.count()):
                        item = combo.itemText(i)
                        checked += 1
                        elided = metrics.elidedText(item, Qt.ElideRight, available)
                        if elided != item:
                            truncations.append(
                                f'{w}x{h}/{key}/{combo.objectName() or "combo"}/item[{i}]'
                                f'"{item}" need={metrics.width(item)} avail={available}')
        self.assertGreater(checked, 0, '没有检查到任何可见 ComboBox，测试无效')
        self.assertEqual(truncations, [], '发现下拉条目被省略号截断：\n' + '\n'.join(truncations))


if __name__ == '__main__':
    unittest.main()
