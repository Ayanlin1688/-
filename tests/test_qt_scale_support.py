"""Layout settling observes the fixture's own Qt widget tree."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PyQt5.QtCore import QCoreApplication, QEvent, QTimer
from PyQt5.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui.responsive import CoalescedCall


class LayoutFlushTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.root = QWidget()
        self.root.setObjectName('layoutRoot')
        layout = QVBoxLayout(self.root)
        self.child = QLabel('当前窗口', self.root)
        layout.addWidget(self.child)
        self.unrelated = QWidget()
        self.scaler = SimpleNamespace(pending=set(), timer=Mock(), _refresh_pending=Mock())
        self.app._interface_scaler = self.scaler

    def tearDown(self):
        del self.app._interface_scaler
        self.root.deleteLater()
        self.unrelated.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        reset_interface_scaling(self.app)

    def test_unrelated_top_level_polish_does_not_block_a_stable_root(self):
        self.scaler.pending.add(self.unrelated)
        flush_layout(self.app, self.root)
        self.assertIn(self.unrelated, self.scaler.pending)

    def test_pending_polish_in_the_root_still_fails_the_idle_check(self):
        class Deadline:
            def __init__(self):
                self.ticks = 0

            def start(self):
                pass

            def elapsed(self):
                self.ticks += 1000
                return self.ticks

        self.scaler.pending.add(self.child)
        with patch('tests.qt_scale_support.QElapsedTimer', Deadline):
            with self.assertRaisesRegex(AssertionError, 'layoutRoot.*QLabel'):
                flush_layout(self.app, self.root)

    def test_nested_root_waits_for_the_window_resize_scale_timer(self):
        self.root._auto_scale_resize = QTimer(self.root)
        self.root._auto_scale_resize.setSingleShot(True)
        self.root._auto_scale_resize.setInterval(120)
        settled = Mock(side_effect=lambda: self.child.setText('缩放完成'))
        self.root._auto_scale_resize.timeout.connect(settled)
        self.root._auto_scale_resize.start()

        flush_layout(self.app, self.child)

        settled.assert_called_once_with()
        self.assertFalse(self.root._auto_scale_resize.isActive())
        self.assertEqual(self.child.text(), '缩放完成')

    def test_hidden_layout_is_explicitly_activated_once_without_restarting_debounce(self):
        class RequestingLayout(QVBoxLayout):
            def __init__(self, parent):
                super().__init__(parent)
                self.activations = 0
                self.relayout = None

            def activate(self):
                self.activations += 1
                if self.relayout is not None:
                    self.relayout.schedule()
                return super().activate()

        hidden_page = QWidget(self.root)
        self.root.layout().addWidget(hidden_page)
        layout = RequestingLayout(hidden_page)
        label = QLabel('等待布局', hidden_page)
        layout.addWidget(label)
        callback = Mock(side_effect=lambda: label.setText('布局完成'))
        call = CoalescedCall(hidden_page, callback, 80)
        layout.relayout = call

        flush_layout(self.app, self.root)

        self.assertEqual(layout.activations, 1)
        callback.assert_called_once_with()
        self.assertEqual(label.text(), '布局完成')
        self.assertFalse(call.pending)
        self.assertFalse(call.timer.isActive())
        self.assertFalse(call._guard_timer.isActive())

    def test_guard_timer_keeps_root_pending_until_its_callback_runs(self):
        callback = Mock(side_effect=lambda: self.child.setText('延迟布局完成'))
        call = CoalescedCall(self.root, callback, 80)
        call.schedule()
        call.timer.stop()
        self.assertTrue(call._guard_timer.isActive())

        flush_layout(self.app, self.root)

        callback.assert_called_once_with()
        self.assertEqual(self.child.text(), '延迟布局完成')
        self.assertFalse(call.pending)
        self.assertFalse(call._guard_timer.isActive())


if __name__ == '__main__':
    unittest.main()
