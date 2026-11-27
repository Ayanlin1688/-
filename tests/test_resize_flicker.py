"""Resize bursts settle once and native edge drags defer page reflow."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PyQt5.QtCore import QObject
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QBoxLayout

from core.config_manager import ConfigManager
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui.main_window import MainWindow
from ui.motion import reduced_motion
from ui.responsive import CoalescedCall


# 与页面实现一致：内容视口逻辑宽度 < 1280 时上下堆叠。
from ui.tokens import px
STACK_BREAKPOINT = 1280


def _kind(mode):
    return mode[0] if isinstance(mode, tuple) else mode


class ResizeFlickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.temp = tempfile.TemporaryDirectory()
        config = ConfigManager(Path(self.temp.name) / 'config.json')
        # Exercise the shared desktop structure through the main window's
        # automatic window-fit scale, including manually selected scale caps.
        config.config['appearance']['ui_scale'] = '1.0'
        config.save_config()
        self.window = MainWindow(config,
                                 network_time=False, model_sync=False)
        self.window.show()
        self.window.replica_page.new_project()
        flush_layout(self.app, self.window)

    def tearDown(self):
        self.window._interactive_move_resize(False)
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        reset_interface_scaling(self.app)
        self.temp.cleanup()

    def test_settled_resizes_scale_once_without_changing_desktop_columns(self):
        for page, name in ((self.window.image_generation_page, 'body_layout'),
                           (self.window.video_creation_page, 'body_layout'),
                           (self.window.replica_page, 'editor_columns')):
            with self.subTest(page=page.objectName()):
                self.window.switchTo(page)
                self.window.resize(1600, 900)
                flush_layout(self.app, self.window)
                layout = getattr(page, name)
                mode = page._layout_mode
                with patch.object(layout, 'setDirection', wraps=layout.setDirection) as direction, \
                        patch.object(self.window, '_apply_interface_scale',
                                     wraps=self.window._apply_interface_scale) as apply_scale:
                    # 规则1：约 1160 宽以下上下堆叠，以上保持左右两栏；每次稳定尺寸最多重排一次。
                    for width in (1600, 1400, 1280, 1100, 1024, 1366):
                        before = direction.call_count
                        self.window.resize(width, 768)
                        flush_layout(self.app, self.window)
                        stacked = page.body_scroll.viewport().width() < px(STACK_BREAKPOINT)
                        self.assertEqual(_kind(page._layout_mode), 'stacked' if stacked else _kind(mode))
                        self.assertEqual(layout.direction(),
                                         QBoxLayout.TopToBottom if stacked else QBoxLayout.LeftToRight)
                        self.assertLessEqual(direction.call_count - before, 1)
                        self.assertAlmostEqual(self.window._interface_factors['z'], 1.0)
                        self.assertEqual(page.body_scroll.horizontalScrollBar().maximum(), 0)
                    # 进入堆叠一次、恢复两栏一次。
                    self.assertLessEqual(direction.call_count, 2)
                    # 缩放因子不变时跳过重复缩放；每次稳定尺寸最多提交一次。
                    self.assertLessEqual(apply_scale.call_count, 6)

    def test_native_drag_holds_layout_and_resumes_pending_calls_once(self):
        for page, name in ((self.window.image_generation_page, 'body_layout'),
                           (self.window.video_creation_page, 'body_layout'),
                           (self.window.replica_page, 'editor_columns')):
            with self.subTest(page=page.objectName()):
                self.window.switchTo(page)
                self.window.resize(1600, 900)
                flush_layout(self.app, self.window)
                layout = getattr(page, name)
                mode = page._layout_mode
                scale = self.window._interface_factors['z']
                with patch.object(layout, 'setDirection', wraps=layout.setDirection) as direction, \
                        patch.object(self.window, '_apply_interface_scale',
                                     wraps=self.window._apply_interface_scale) as apply_scale:
                    self.window._interactive_move_resize(True)
                    self.assertTrue(reduced_motion())
                    for width in (1400, 1280, 1100, 1024):
                        self.window.resize(width, 768)
                        self.app.processEvents()
                        page._layout_call.flush()
                    self.assertEqual(page._layout_mode, mode)
                    self.assertEqual(self.window._interface_factors['z'], scale)
                    self.assertFalse(self.window._auto_scale_resize.isActive())
                    direction.assert_not_called()
                    apply_scale.assert_not_called()
                    self.window._interactive_move_resize(False)
                    flush_layout(self.app, self.window)
                    # 松手后按最终宽度（1024 < 断点）只重排一次为上下堆叠。
                    self.assertEqual(direction.call_count, 1)
                    # 缩放因子未变化时允许跳过重新缩放；最多只提交一次。
                    self.assertLessEqual(apply_scale.call_count, 1)
                    self.assertEqual(_kind(page._layout_mode), 'stacked')
                    self.assertEqual(layout.direction(), QBoxLayout.TopToBottom)
                    self.assertAlmostEqual(self.window._interface_factors['z'], 1.0)
                    self.assertFalse(self.window._auto_scale_resize.isActive())
                    self.assertFalse(self.app.property('interactiveWindowResize'))
                    self.assertFalse(page._layout_call.suspended)
                    self.assertEqual(page.body_scroll.horizontalScrollBar().maximum(), 0)

    def test_trailing_debounce_waits_until_last_resize_event(self):
        callback = Mock()
        owner = QObject()
        call = CoalescedCall(owner, callback, 80)
        call.schedule()
        QTest.qWait(50)
        call.schedule()
        QTest.qWait(50)
        callback.assert_not_called()
        QTest.qWait(60)
        callback.assert_called_once_with()
        call.suspend()
        call.schedule()
        call.flush()
        self.assertFalse(call.timer.isActive())
        call.resume()
        self.assertEqual(callback.call_count, 2)


if __name__ == '__main__':
    unittest.main()
