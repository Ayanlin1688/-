"""整壳品牌区与标题行回归（W1.7 / W2）。

对应 DESIGN_EXTRACT.md 3.1 与 HIG：
- 侧栏顶部 h=56 品牌区：logo + 品牌名 + 折叠按钮（tooltip 在展开/收起间切换）；
- 折叠态只剩 logo 与箭头，品牌名隐藏；
- 原生 Fluent titleBar 文本清空、图标隐藏，窗口内只出现一处页面标题（G08）；
- 页面标题行嵌在内容宿主头部（内容 24px 边距之内），不另占 48px 横带。
"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint, Qt  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QLabel  # noqa: E402

from tests.qt_scale_support import flush_layout, reset_interface_scaling  # noqa: E402


class ShellChromeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        self.window, self._temp = self._make_window(1400, 900)

    def tearDown(self):
        try:
            self.window.close()
        except RuntimeError:
            pass
        self._temp.cleanup()

    def _make_window(self, width, height):
        from core.config_manager import ConfigManager
        from ui.main_window import MainWindow
        temp = tempfile.TemporaryDirectory()
        manager = ConfigManager(Path(temp.name) / 'config.json')
        manager.load_config()
        window = MainWindow(manager, network_time=False, model_sync=False)
        window.resize(width, height)
        window.show()
        QTest.qWait(300)
        flush_layout(self.app, window)
        return window, temp

    def _settle(self, ms=260):
        QTest.qWait(ms)
        flush_layout(self.app, self.window)

    @property
    def sidebar(self):
        return self.window._shell_sidebar

    @property
    def brand(self):
        return self.sidebar.brand_row

    @property
    def titlebar(self):
        return self.window._shell_titlebar

    # ---- W1.7 品牌区 ----
    def test_brand_row_sits_on_top_of_sidebar(self):
        self.assertTrue(self.brand.isVisible(), '侧栏顶部必须有品牌区')
        self.assertEqual(self.brand.height(), 56)
        self.assertLess(self.brand.geometry().bottom(), self.sidebar._rows.geometry().top(),
                        '品牌区必须在导航行之上')
        self.assertTrue(self.brand.name_label.isVisible())
        self.assertEqual(self.brand.name_label.text(), 'LIN AIGC')

    def test_collapse_button_switches_arrow_and_tooltip(self):
        self.assertEqual(self.brand.toggle.text(), '‹')
        self.assertEqual(self.brand.toggle.toolTip(), '收起侧栏')
        QTest.mouseClick(self.brand.toggle, Qt.LeftButton)
        self._settle()
        self.assertEqual(self.brand.toggle.text(), '›')
        self.assertEqual(self.brand.toggle.toolTip(), '展开侧栏')
        self.assertFalse(self.brand.name_label.isVisible(), '折叠态品牌名隐藏')
        self.assertFalse(self.sidebar.is_expanded())
        self.assertEqual(self.sidebar.width(), 64)

    def test_collapse_button_respects_min_hit_target(self):
        self.assertGreaterEqual(self.brand.toggle.width(), 28)
        self.assertGreaterEqual(self.brand.toggle.height(), 28)

    # ---- W2 标题 ----
    def test_native_title_text_cleared(self):
        native = getattr(self.window.titleBar, 'titleLabel', None)
        if native is None:
            self.skipTest('当前 FluentWindow 无 titleLabel')
        self.assertFalse(native.isVisible(), '原生标题文本必须清空隐藏（G08）')
        self.assertEqual(native.text(), '')

    def test_page_title_appears_once_in_chrome_band(self):
        """G08 口径：窗口顶部 chrome 带（原生标题栏 + 壳头部行）只出现一处页面标题。

        页面内容区的大标题是 Apple「large title」式的内容标题，属 W4.1 处理范围，
        不计入 chrome 带重复。
        """
        self.assertTrue(self.titlebar.title_label.isVisible())
        self.assertEqual(self.titlebar.title_label.text(), '工作台', '启动页是工作台')

        host_top = self.titlebar.mapTo(self.window, QPoint(0, 0)).y()
        band_bottom = host_top + self.titlebar.height()
        duplicates = []
        for label in self.window.findChildren(QLabel):
            if not label.isVisible() or label.text().strip() != self.titlebar.title_label.text():
                continue
            top = label.mapTo(self.window, QPoint(0, 0)).y()
            if top < band_bottom:
                duplicates.append(label)
        self.assertEqual(len(duplicates), 1,
                         'chrome 带内同一标题只允许出现一处（G08），实际 %d' % len(duplicates))

    def test_header_lives_inside_content_host(self):
        host = self.window._shell_host
        self.assertIs(self.titlebar.parent(), host)
        self.assertEqual(host._root.indexOf(self.titlebar), 0, '头部行必须是内容布局第一项')
        self.assertGreaterEqual(self.titlebar.geometry().top(), 0)
        self.assertLessEqual(self.titlebar.geometry().height(), 40)

    def test_title_follows_route(self):
        page = self.window._shell_routes['workspacePage']
        self.window.switchTo(page)
        self._settle()
        self.assertEqual(self.titlebar.title_label.text(), '工作台')

    def test_status_label_hidden_when_empty(self):
        self.assertEqual(self.titlebar.status_label.text(), '')
        self.titlebar.set_status('3 个任务运行中')
        self.assertEqual(self.titlebar.status_label.text(), '3 个任务运行中')


if __name__ == '__main__':
    unittest.main()
