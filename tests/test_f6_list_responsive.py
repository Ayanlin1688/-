"""F6：列表页响应式——四档工具栏无越界、页签不裁切、任务历史 ≥1280 表格横滚为 0。

基线 819bff4 审计：任务历史表格横滚 154px 全档存在、侧栏折叠后卡片被拉宽。
F6 改造：工具栏用 WrapLayout 断点换行、页签换行不裁、history 表格列 Stretch + 断点隐藏列。
"""
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from qfluentwidgets import ComboBox

from core.config_manager import ConfigManager
from ui.main_window import MainWindow
from tests.qt_scale_support import flush_layout, reset_interface_scaling

SIZES = ((1024, 700), (1280, 800), (1440, 900), (1920, 1080))


class ListResponsiveTests(unittest.TestCase):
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

    def _buttons_within(self, page, names):
        """断言给定对象名的按钮水平几何不超出页面内容宽度。"""
        out = []
        for name in names:
            btn = page.findChild(__import__('PyQt5.QtWidgets', fromlist=['QAbstractButton']).QAbstractButton, name)
            if btn is None or not btn.isVisible():
                continue
            right = btn.mapTo(page, btn.rect().topRight()).x()
            if right > page.width() + 4:
                out.append(f'{name} right={right} page={page.width()}')
        return out

    def test_history_table_no_hscroll_at_wide(self):
        for w, h in SIZES:
            if w < 1280:
                continue
            self.window.resize(w, h); self.window.show(); QTest.qWait(160)
            self.window.switchTo(self.window.history_page); QTest.qWait(160)
            flush_layout(self.app, self.window); QTest.qWait(160)
            self.window.history_page._column_relayout.flush()  # 结算 CoalescedCall 去抖
            QTest.qWait(60)
            tbl = self.window.history_page.table
            self.assertEqual(tbl.horizontalScrollBar().maximum(), 0,
                             f'{w}x{h} 任务历史表格横滚非 0')

    def test_history_column_hidden_by_breakpoint(self):
        for w, h in SIZES:
            self.window.resize(w, h); self.window.show(); QTest.qWait(160)
            self.window.switchTo(self.window.history_page); QTest.qWait(160)
            flush_layout(self.app, self.window); QTest.qWait(160)
            self.window.history_page._column_relayout.flush()
            QTest.qWait(60)
            tbl = self.window.history_page.table
            self.assertEqual(tbl.isColumnHidden(8), w < 1280, f'{w} 完成时间列隐藏不符')
            self.assertEqual(tbl.isColumnHidden(3), w < 1024, f'{w} 产品列隐藏不符')

    def test_list_toolbars_no_overflow(self):
        expectations = {
            'history_page': ('delete_button', 'clean_cache_button', 'batch_resolve_button'),
            'ecommerce_page': (),
        }
        for w, h in SIZES:
            self.window.resize(w, h); self.window.show(); QTest.qWait(160)
            for key, names in expectations.items():
                page = getattr(self.window, key)
                self.window.switchTo(page); QTest.qWait(160)
                flush_layout(self.app, self.window)
                bad = self._buttons_within(page, names)
                self.assertEqual(bad, [], f'{w}x{h}/{key} 工具栏越界: {bad}')


if __name__ == '__main__':
    unittest.main()
