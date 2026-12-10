"""F2 回归：工作台目录卡素材说明在窄屏下不得溢出。

判据与 E1/team-lead 一致：
need = fontMetrics().boundingRect(QRect(0, 0, label.width(), 10000),
                                  Qt.TextWordWrap, label.text()).height()
need <= label.height() 视为不裁切；四档窗口宽 × 空态文案的溢出数必须为 0。

同时冻结 ElidedLabel 既有语义：路径按分隔符省略、tooltip/全文保留、复选语言
切换后仍能恢复单行。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QRect, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core.config_manager import ConfigManager
from core.i18n import set_language
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui.main_window import MainWindow
from ui.widgets.workspace_surface import ElidedLabel

WIDTHS = (1024, 1280, 1440, 1920)


def needed_height(label):
    return label.fontMetrics().boundingRect(
        QRect(0, 0, max(1, label.width()), 10000),
        int(Qt.TextWordWrap), label.text()).height()


class WorkspaceDirectoryBarOverflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.window = MainWindow(self.config, network_time=False)
        self.window.show()
        QTest.qWait(80)
        self.bar = self.window.workspace_page.directory_bar
        # 空态：与 lead 复核实测相同的计数/容量入参。
        self.bar.refresh({}, [], {'images': 0, 'videos': 0, 'bytes': 0})

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_empty_stats_never_overflow_at_four_window_widths(self):
        overflow = 0
        for width in WIDTHS:
            with self.subTest(width=width):
                self.window.resize(width, 800)
                flush_layout(self.app, self.window)
                for key in ('prompts', 'images', 'output'):
                    field = self.bar.fields[key]
                    label = field.path
                    need = needed_height(label)
                    overflow += need > label.height()
                    self.assertLessEqual(
                        need, label.height(),
                        f'{key}@{width}: text={label.text()!r} '
                        f'w={label.width()} h={label.height()} need={need}')
                    # 文案不得被卡片裁掉：说明标签必须完整落在卡片内。
                    rect = label.mapTo(field, label.rect().topLeft())
                    self.assertTrue(
                        field.rect().contains(QRect(rect, label.size())),
                        f'{key}@{width}: label escapes card '
                        f'{label.geometry().getRect()} in {field.rect().getRect()}')
        self.assertEqual(overflow, 0)

    def test_narrow_output_wraps_two_lines_and_wide_stays_single(self):
        self.window.resize(1024, 800)
        flush_layout(self.app, self.window)
        output = self.bar.fields['output'].path
        self.assertIn('\n', output.text(), '窄屏应把统计尾缀折到第二行')
        self.assertIn('0 个视频', output.text())
        self.assertIn('0.0GB', output.text())
        self.assertGreaterEqual(output.height(), 2 * output.fontMetrics().height())

        self.window.resize(1920, 800)
        flush_layout(self.app, self.window)
        self.assertNotIn('\n', output.text(), '宽屏应恢复单行，不留两行空高')
        self.assertEqual(output.minimumHeight(), 0)


class ElidedLabelWrapSemanticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        set_language('zh-CN')
        self.addCleanup(set_language, 'zh-CN')
        self.base = r'C:\素材库\提示词\一个很长的目录名\更深的目录\文件.txt'
        self.suffix = '  · 3 个视频 · 1.5GB'
        self.label = ElidedLabel('未选择')
        self.label.setFullText(self.base, self.suffix)

    def test_narrow_keeps_path_elision_and_full_tooltip(self):
        self.label.resize(112, 20)
        self.label._relayout()
        self.assertIn('\n', self.label.text())
        self.assertIn('…\\', self.label.text(), '路径仍应按分隔符省略，不得切断目录名')
        self.assertIn('3 个视频', self.label.text())
        self.assertIn('1.5GB', self.label.text())
        self.assertEqual(self.label.toolTip(), self.base + self.suffix)
        self.assertLessEqual(needed_height(self.label), self.label.height())

    def test_wide_restores_single_line_and_zero_min_height(self):
        self.label.resize(600, 20)
        self.label._relayout()
        self.assertNotIn('\n', self.label.text())
        self.assertEqual(self.label.text(), self.base + self.suffix)
        self.assertEqual(self.label.minimumHeight(), 0)


if __name__ == '__main__':
    unittest.main()
