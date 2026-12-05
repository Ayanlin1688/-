"""整壳内容宿主回归：悬浮岛默认隐藏 / 有动作才显示 / 玻璃面预算 / 外边距断点。

对应 DESIGN_EXTRACT.md：
- G09：``GlassActionBar`` 默认隐藏，``set_actions()`` 有动作才显示；
- R13：全屏同时可见玻璃面 ≤ 3（无动作时只有内容卡 1 个）；
- R03 / R04：内容外边距 24px，可用宽度 < 1200 时 16px。
"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QPushButton  # noqa: E402

from tests.qt_scale_support import flush_layout, reset_interface_scaling  # noqa: E402
from ui.components.glass_surface import GlassSurface  # noqa: E402
from ui.tokens import px  # noqa: E402


class ShellContentHostTests(unittest.TestCase):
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

    def _settle(self, ms=120):
        QTest.qWait(ms)
        flush_layout(self.app, self.window)

    @property
    def host(self):
        return self.window._shell_host

    def test_action_bar_hidden_without_actions(self):
        """G09：没有动作时悬浮岛不得出现，也不得占 56px。"""
        self.assertFalse(self.host.action_bar.isVisible())
        self.assertEqual(self.host.action_count(), 0)
        self.assertEqual(self.host.action_bar.height(), 0)

    def test_action_bar_appears_with_actions(self):
        button = QPushButton('开始生成')
        self.host.set_actions([button])
        self._settle()
        self.assertTrue(self.host.action_bar.isVisible(), '有动作时必须显示（EP12-03）')
        self.assertEqual(self.host.action_bar.height(), px(56))
        self.assertEqual(self.host.action_count(), 1)

        self.host.set_actions([])
        self._settle()
        self.assertFalse(self.host.action_bar.isVisible(), '清空动作后必须收回')
        self.assertEqual(self.host.action_bar.height(), 0)

    def test_visible_glass_surfaces_within_budget(self):
        """R13：无动作时只剩内容卡 1 个玻璃面；有动作时 ≤ 3。"""
        visible = [w for w in self.window.findChildren(GlassSurface) if w.isVisible()]
        self.assertLessEqual(len(visible), 1)

        self.host.set_actions([QPushButton('A'), QPushButton('B')])
        self._settle()
        visible = [w for w in self.window.findChildren(GlassSurface) if w.isVisible()]
        self.assertLessEqual(len(visible), 3, 'R13：全屏玻璃面 ≤3')

    def test_content_margins_follow_breakpoint(self):
        """R03/R04：宽档 24px，窄档 16px。"""
        margins = self.host._root.contentsMargins()
        self.assertEqual(margins.left(), px(24), '1400×900 下内容外边距应为 24px')

        self.window.resize(1100, 800)
        self._settle(400)
        margins = self.host._root.contentsMargins()
        self.assertEqual(margins.left(), px(16), '<1200 时收窄到 16px')


if __name__ == '__main__':
    unittest.main()
