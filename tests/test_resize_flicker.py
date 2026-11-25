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


class ResizeFlickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.temp = tempfile.TemporaryDirectory()
        self.window = MainWindow(ConfigManager(Path(self.temp.name) / 'config.json'),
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

    def test_same_mode_resize_burst_changes_direction_only_at_breakpoints(self):
        for page, name in ((self.window.image_generation_page, 'body_layout'),
                           (self.window.video_creation_page, 'body_layout'),
                           (self.window.replica_page, 'editor_columns')):
            with self.subTest(page=page.objectName()):
                self.window.switchTo(page)
                self.window.resize(1600, 900)
                flush_layout(self.app, self.window)
                layout = getattr(page, name)
                changes = []
                previous = page._layout_mode
                with patch.object(layout, 'setDirection', wraps=layout.setDirection) as direction:
                    for width in (1600, 1400, 1280, 1100, 1024, 1366):
                        self.window.resize(width, 768)
                        flush_layout(self.app, self.window)
                        if page._layout_mode != previous:
                            changes.append(width)
                        previous = page._layout_mode
                        self.assertEqual(page.body_scroll.horizontalScrollBar().maximum(), 0)
                    self.assertEqual(direction.call_count, len(changes))
                    self.assertLess(direction.call_count, 6)
                    self.assertGreater(direction.call_count, 0)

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
                with patch.object(layout, 'setDirection', wraps=layout.setDirection) as direction:
                    self.window._interactive_move_resize(True)
                    self.assertTrue(reduced_motion())
                    for width in (1400, 1280, 1100, 1024):
                        self.window.resize(width, 768)
                        self.app.processEvents()
                        page._layout_call.flush()
                    self.assertEqual(page._layout_mode, mode)
                    direction.assert_not_called()
                    self.window._interactive_move_resize(False)
                    flush_layout(self.app, self.window)
                    direction.assert_called_once_with(QBoxLayout.TopToBottom)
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
