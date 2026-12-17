"""Visual motion must not move hit targets permanently or keep hidden pages busy."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtCore import QAbstractAnimation, QEvent, Qt, QPoint
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget
from qfluentwidgets import TransparentToolButton
from core.config_manager import ConfigManager
from ui.main_window import MainWindow
from test_task_manager import wait_until


def _wait_until(predicate, timeout_ms=1500, step_ms=50):
    """Poll ``predicate`` on the Qt event loop; True if it became true in time.

    VisualClock stops its timer from its own tick, so after showMinimized() the
    transition depends on the event loop actually running.  A fixed qWait is
    enough on an idle machine but too short under full-suite load.
    """
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return False
        QTest.qWait(step_ms)


class VisualMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.window = MainWindow(self.config, network_time=False)
        # Startup geometry now respects the screen work area.  The offscreen
        # plugin exposes only 800x600, where the workspace queue is below the
        # viewport and correctly suspends its animations.  These tests exercise
        # visible animations, so give their fixture an explicit desktop size.
        self.window.resize(1400, 900)
        self.window.show()
        # Let the startup scan finish before a test installs its synthetic rows.
        # Otherwise its queued empty result may delete those rows mid-assertion.
        wait_until(lambda: self.window.workspace_page._scan_version > 0
                   and not self.window._background_busy()
                   and not self.window.workspace_page.queue_panel.visibleRegion().isEmpty())

    def tearDown(self):
        self.window.close(); wait_until(lambda: not self.window._background_busy())
        self.window.deleteLater(); QTest.qWait(30)
        self.temp.cleanup()

    def test_button_hover_and_press_return_to_layout_without_duplicate_click(self):
        self.window.workspace_page.open_controls(); QTest.qWait(60)
        button = self.window.workspace_page.params_card.expand_button
        start = button.geometry()
        QApplication.sendEvent(button, QEvent(QEvent.Enter)); QTest.qWait(230)
        self.assertGreater(button.width(), start.width())
        hits = []; button.clicked.connect(lambda: hits.append(1))
        QTest.mousePress(button, Qt.LeftButton); QTest.qWait(220)
        self.assertLess(button.width(), start.width())
        QTest.mouseRelease(button, Qt.LeftButton)
        QApplication.sendEvent(button, QEvent(QEvent.Leave)); QTest.qWait(250)
        self.assertEqual(hits, [1])
        self.assertEqual(button.geometry(), start)

    def test_card_hover_reversal_never_accumulates_position_drift(self):
        self.window.workspace_page.open_controls(); QTest.qWait(60)
        from ui.components.custom_widgets import StudioCard
        card = self.window.workspace_page.data_source.findChild(StudioCard)
        # A real Windows cursor may already have entered the newly shown card.
        # Measure from its resting state, not a partially completed hover.
        QApplication.sendEvent(card, QEvent(QEvent.Leave)); QTest.qWait(230)
        start = card.pos()
        for _ in range(3):
            QApplication.sendEvent(card, QEvent(QEvent.Enter)); QTest.qWait(230)
            self.assertEqual(card.y(), start.y()-2)
            QApplication.sendEvent(card, QEvent(QEvent.Leave)); QTest.qWait(230)
            self.assertEqual(card.pos(), start)

    def test_shimmer_moves_and_stops_when_hidden_or_failed(self):
        page = self.window.workspace_page
        page._tasks_updated([dict(prompt_name='进度示例', status='processing', model='video-v3', images=[], progress=55)])
        bar = page.queue_panel.rows[0].progress
        bar.setValue(55); QTest.qWait(250)
        first = bar.grab().toImage()
        # The band deliberately leaves the filled segment each cycle. Compare
        # across a full period so two samples in that quiet gap don't flake.
        wait_until(lambda: first != bar.grab().toImage(), timeout=2200)
        self.window.switchTo(self.window.settings_page); QTest.qWait(400)
        self.assertFalse(bar.property('shimmerRunning'))
        self.window.switchTo(self.window.workspace_page); QTest.qWait(400)
        self.window.workspace_page.queue_panel.list.scrollToTop()
        QTest.qWait(100)
        self.assertTrue(bar.property('shimmerRunning'))
        bar.setError(True); QTest.qWait(100)
        self.assertFalse(bar.property('shimmerRunning'))

    def test_rapid_navigation_finishes_on_latest_page_and_releases_overlay(self):
        self.window.switchTo(self.window.history_page); QTest.qWait(60)
        self.assertTrue(getattr(self.window, 'page_transition', None))
        self.window.switchTo(self.window.settings_page); QTest.qWait(60)
        self.window.switchTo(self.window.workspace_page); QTest.qWait(400)
        self.assertIs(self.window.stackedWidget.currentWidget(), self.window.workspace_page)
        self.assertFalse(self.window.page_transition.isVisible())
        self.assertTrue(self.window.workspace_page.start_button.isEnabled())

    def test_combo_menu_selection_and_switch_keep_persisting_once(self):
        settings = self.window.settings_page
        self.window.switchTo(settings); QTest.qWait(350)
        settings.scroll.ensureWidgetVisible(settings.strategy); QTest.qWait(60)
        combo = settings.strategy
        activated = []; combo.activated.connect(activated.append)
        QTest.mouseClick(combo, Qt.LeftButton); QTest.qWait(250)
        menu = combo.dropMenu
        self.assertIsNotNone(menu)
        self.assertTrue(menu.isVisible())
        item = menu.view.item(1)
        QTest.mouseClick(menu.view.viewport(), Qt.LeftButton, pos=menu.view.visualItemRect(item).center())
        QTest.qWait(250)
        self.assertEqual(activated, [1])
        self.assertEqual(self.config.config['model_pool']['strategy'], '随机')
        switch = settings.failover.switchButton
        settings.scroll.ensureWidgetVisible(switch); QTest.qWait(230)
        before = switch.isChecked()
        changes = []; switch.checkedChanged.connect(changes.append)
        indicator = switch.indicator
        old_x = indicator.sliderX
        final_x = 25.0 if not before else 5.0
        samples = []
        indicator.slideAni.valueChanged.connect(samples.append)
        QTest.mouseClick(indicator, Qt.LeftButton)
        # 不靠固定 65ms 猜中段：动画启动后立即定位到 40% 时间点取确定中间帧，
        # 再等 slideAni 真正 Stopped 后断言终态与配置持久化。
        if indicator.slideAni.state() == QAbstractAnimation.Running:
            indicator.slideAni.setCurrentTime(max(1, int(indicator.slideAni.duration() * 0.4)))
        deadline = time.monotonic() + 3
        while indicator.slideAni.state() != QAbstractAnimation.Stopped and time.monotonic() < deadline:
            QTest.qWait(5)
        self.assertEqual(indicator.slideAni.state(), QAbstractAnimation.Stopped)
        numeric = [float(value) for value in samples if isinstance(value, (int, float))]
        self.assertTrue(any(min(old_x, final_x) < value < max(old_x, final_x)
                            for value in numeric), (samples, numeric))
        self.assertTrue(any(value > 5 and value != old_x for value in numeric), (samples, numeric))
        self.assertAlmostEqual(indicator.sliderX, final_x, places=3)
        self.assertEqual(changes, [not before])
        self.assertEqual(self.config.config['model_pool']['auto_failover'], not before)

    def test_status_rebuild_and_minimize_stop_visual_clock_then_resume(self):
        from ui.motion import StatusDot
        queue = self.window.workspace_page.queue_panel
        task = dict(prompt_name='动效测试', status='processing', model='video-v3', images=[])
        for _ in range(4):
            queue.update_tasks([task]); QTest.qWait(50)
        dot = queue.list.itemWidget(queue.task_item(0)).findChild(StatusDot)
        first = dot.grab().toImage(); QTest.qWait(330)
        self.assertTrue(dot.property('pulseRunning'))
        self.assertNotEqual(first, dot.grab().toImage())
        self.window.showMinimized()
        self.assertTrue(
            _wait_until(lambda: not self.window._visual_clock.timer.isActive()),
            'visual clock stayed active after minimize')
        self.assertTrue(
            _wait_until(lambda: not dot.property('pulseRunning')),
            'status dot kept pulsing after minimize: pulseRunning=%r'
            % dot.property('pulseRunning'))
        self.window.showNormal()
        self.assertTrue(
            _wait_until(lambda: dot.property('pulseRunning'), 500),
            'status dot did not resume after restoring the window')
        self.assertEqual(dot.color.name(), '#3b82f6')

    def test_dynamic_model_row_button_has_motion_and_remains_clickable(self):
        settings = self.window.settings_page
        self.window.switchTo(settings); QTest.qWait(350)
        count = len(settings.model_rows)
        settings.add_model.click(); QTest.qWait(150)
        row = settings.model_rows[-1][0]
        button = row.findChild(TransparentToolButton)
        self.assertIsNotNone(getattr(button, '_studio_motion', None))
        settings.scroll.ensureWidgetVisible(row); QTest.qWait(100)
        QApplication.sendEvent(button, QEvent(QEvent.Enter)); QTest.qWait(230)
        QTest.mouseClick(button, Qt.LeftButton); QTest.qWait(250)
        self.assertEqual(len(settings.model_rows), count)
        self.assertEqual(len(self.config.config['model_pool']['models']), count)

    def test_breathing_dot_resumes_after_scrolling_back_into_view(self):
        from ui.motion import StatusDot
        queue = self.window.workspace_page.queue_panel
        queue.update_tasks([dict(prompt_name=f'任务{i}', model='video-v3', images=[],
            status='processing' if i == 0 else 'waiting') for i in range(40)])
        QTest.qWait(200)
        dot = queue.list.itemWidget(queue.task_item(0)).findChild(StatusDot)
        self.assertTrue(dot.property('pulseRunning'))
        scrollbar = queue.list.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        # 窗口级共享时钟要等所有 item 都不动才停表，固定 qWait(200) 在整套测试并发
        # 负载下不够。停表正常应在 1 个 tick（16ms）内完成，500ms 已留 30 倍余量，
        # 同时保住「多快停」这条性能护栏——用 _wait_until 的默认 1500ms 会掩盖变慢。
        self.assertTrue(
            _wait_until(lambda: not dot.property('pulseRunning'), 500),
            'status dot kept pulsing after scrolling out of view')
        self.assertTrue(
            _wait_until(lambda: not self.window._visual_clock.timer.isActive(), 500),
            'visual clock stayed active after scrolling out of view')
        scrollbar.setValue(0)
        self.assertTrue(
            _wait_until(lambda: dot.property('pulseRunning'), 500),
            'status dot did not resume after scrolling back into view')

    def test_crossfade_really_fades_out_old_transparent_page_content(self):
        workspace = self.window.workspace_page
        old_marker = QWidget(workspace)
        old_marker.setStyleSheet('background:#ff0000;')
        old_marker.setGeometry(500, 60, 30, 30); old_marker.show(); old_marker.raise_()
        new_marker = QWidget(self.window.history_page)
        new_marker.setStyleSheet('background:#00ff00;')
        new_marker.setGeometry(550, 60, 30, 30); new_marker.show(); new_marker.raise_()
        QTest.qWait(50)
        fade = self.window.page_transition
        # Normal navigation is immediate since segment 10. Exercise the cached
        # compositor explicitly; it remains available to callers that opt in.
        fade.set_current_widget(self.window.history_page)
        fade.animation.stop()
        old_point = old_marker.mapTo(workspace, QPoint(15, 15))
        new_point = new_marker.mapTo(self.window.history_page, QPoint(15, 15))
        samples = []
        for blend in (0., .5, 1.):
            fade.blend = blend
            image = fade.grab().toImage()
            samples.append((image.pixelColor(old_point), image.pixelColor(new_point)))
        self.assertEqual(samples[0][0].getRgb(), (255, 0, 0, 255))
        self.assertEqual(samples[2][1].getRgb(), (0, 255, 0, 255))
        # Compare all channels: a red marker over a light background has little
        # red-channel change, whereas its green/blue still fade substantially.
        for position in (0, 1):
            start, middle, end = [sample[position].getRgb() for sample in samples]
            self.assertGreater(sum(abs(a - b) for a, b in zip(start[:3], end[:3])), 160)
            for a, b, c in zip(start[:3], middle[:3], end[:3]):
                self.assertAlmostEqual(b, (a + c) / 2, delta=2)
        fade.finish()

    def test_long_press_near_original_edge_still_clicks_once(self):
        self.window.workspace_page.open_controls(); QTest.qWait(60)
        button = self.window.workspace_page.params_card.expand_button
        QApplication.sendEvent(button, QEvent(QEvent.Enter)); QTest.qWait(230)
        # 悬浮会让按钮变大并上移（106x32 -> 108x33，原点左/上各移 1px）。旧写法先在
        # hover 前取 global 锚点，hover 后再 mapFromGlobal 反算 —— 锚点跨了两次不同的
        # 坐标系，点击能否落进控件取决于两次几何之间的差值，属于不稳定耦合。
        # 这里改在 hover 之后的局部坐标上取「距左边缘 1px、垂直居中」的同一点：
        # 仍是贴边点击、仍只断言 clicked 恰好触发一次，但不再依赖跨 hover 的换算。
        point = QPoint(1, button.height() // 2)
        self.assertTrue(button.rect().contains(point),
                        'long-press point must stay inside the button: %r vs %r'
                        % (point, button.rect()))
        hits = []; button.clicked.connect(lambda: hits.append(1))
        QTest.mousePress(button, Qt.LeftButton, pos=point); QTest.qWait(230)
        QTest.mouseRelease(button, Qt.LeftButton, pos=point); QTest.qWait(250)
        self.assertEqual(hits, [1])

    def test_router_back_selects_page_immediately_without_snapshot_overlay(self):
        from qfluentwidgets import qrouter
        self.window.switchTo(self.window.history_page); QTest.qWait(350)
        self.window.switchTo(self.window.settings_page); QTest.qWait(60)
        with patch.object(self.window.settings_page, 'grab', wraps=self.window.settings_page.grab) as old_grab, \
                patch.object(self.window.history_page, 'grab', wraps=self.window.history_page.grab) as new_grab:
            qrouter.pop()
            old_grab.assert_not_called()
            new_grab.assert_not_called()
        self.assertIs(self.window.stackedWidget.currentWidget(), self.window.history_page)
        self.assertFalse(self.window.page_transition.isVisible())
        self.assertTrue(self.window.page_transition.old.isNull())
        self.assertTrue(self.window.page_transition.new.isNull())

    def test_match_dialog_has_opaque_material_matching_both_themes(self):
        from ui.components.match_dialog import MatchDialog
        from ui import materials
        from ui.theme import apply_ui_mode
        from PyQt5.QtGui import QColor
        dialog = MatchDialog(self.window, config_manager=self.config)
        try:
            dialog.show()
            for mode in ('light', 'dark'):
                with self.subTest(mode=mode):
                    apply_ui_mode(mode)
                    QTest.qWait(100)
                    image = dialog.grab().toImage()
                    # U7-a：对话框外壳由「不透明 bg1 基底」改为 surface.floating
                    # （light 92% / dark 88% 填充 + r20 圆角），窗口四周留 16px
                    # margin 给模糊环带，因此 (10, H/2) 落在圆角外的透明区。
                    # 断言改为：中心为近不透明填充、明暗随主题、四角因圆角透明。
                    center = image.pixelColor(image.width() // 2, image.height() // 2)
                    fill = materials.floating_fill()
                    self.assertGreaterEqual(fill.alpha(), 200)
                    self.assertGreaterEqual(center.alpha(), 200)
                    for corner in ((2, 2), (image.width() - 3, 2),
                                   (2, image.height() - 3), (image.width() - 3, image.height() - 3)):
                        self.assertLessEqual(image.pixelColor(*corner).alpha(), 12)
                    if mode == 'light':
                        self.assertGreater(center.lightness(), 200)
                    else:
                        self.assertLess(center.lightness(), 45)
        finally:
            dialog.close(); dialog.deleteLater(); QTest.qWait(30)


class DeletedMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_leave_and_amount_ignore_deleted_button_and_card(self):
        from PyQt5 import sip
        from ui.components.custom_widgets import StudioCard
        from ui.motion import WidgetMotion, set_reduced_motion
        host = QWidget(); host.resize(320, 200); host.show()
        button = TransparentToolButton(host); button.setGeometry(8, 8, 36, 36); button.show()
        card = StudioCard(host); card.setGeometry(56, 8, 180, 72); card.show()
        motions = (WidgetMotion(button), WidgetMotion(card, card=True))
        set_reduced_motion(True)
        try:
            for motion in motions:
                QApplication.sendEvent(motion.widget, QEvent(QEvent.Enter))
                ghost = QWidget()
                motion.widget = ghost
                ghost.deleteLater()
            QTest.qWait(40)
            for motion in motions:
                self.assertTrue(sip.isdeleted(motion.widget))
                motion.eventFilter(motion.widget, QEvent(QEvent.Leave))
                motion.amount = 0
                motion.press = 1
                motion.reset()
                motion._apply()
        finally:
            set_reduced_motion(False)
            host.deleteLater(); QTest.qWait(20)
