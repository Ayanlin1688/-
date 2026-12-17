"""E2｜EP12 四项 + 底部岛定向验收：01 指示器 / 02 弹性 / 03 材质 /
04 快捷操作 / 05 场景收缩，含 glass off alpha=255 与 reduced_motion 硬指标。"""
from __future__ import annotations

import os
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import Qt, QRect, QEvent, QEventLoop, QTimer, QPointF, QAbstractAnimation
from PyQt5.QtGui import QMouseEvent, QPainter, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import (
    QApplication, QHBoxLayout, QVBoxLayout, QWidget, QToolButton,
    QScrollArea, QStackedWidget, QSizePolicy,
)

from qfluentwidgets import FluentIcon as FIF

from ui import materials
from ui.components.glass_surface import SlidingIndicator
from ui.motion import set_reduced_motion
from ui.shell.content_host import ShellContentHost
from ui.shell.sidebar import ShellSideBar
from ui.shell.tokens import (
    SHELL_MOTION, SHELL_HEIGHT, SHELL_WIDTH, SHELL_RADIUS, SURFACE_FLOATING,
)
from ui.theme import apply_ui_mode
from ui.tokens import px, set_interface_scale

APP = None
_THEME = None


def setUpModule():
    global APP, _THEME
    APP = QApplication.instance() or QApplication([])
    _THEME = materials.THEME_ID
    set_interface_scale(1.0)
    set_reduced_motion(False)
    materials.set_glass_enabled(True)
    apply_ui_mode('dark')


def tearDownModule():
    set_reduced_motion(False)
    materials.set_glass_enabled(True)
    apply_ui_mode(_THEME or 'dark')
    set_interface_scale(1.0)


def _wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec_()


def _wait_animation(animation, timeout_ms=4000):
    """等 QAbstractAnimation 真正进入 Stopped（负载下固定 sleep 会提前断言）。"""
    deadline = time.monotonic() + timeout_ms / 1000
    while animation.state() != QAbstractAnimation.Stopped and time.monotonic() < deadline:
        QTest.qWait(5)
    return animation.state() == QAbstractAnimation.Stopped


class Ep12Tests(unittest.TestCase):
    def _host(self, actions=None, stack=None):
        host = ShellContentHost(stack)
        host.set_actions(actions or [])
        host.resize(px(900), px(640))
        host.show()
        APP.processEvents()
        self.addCleanup(host.close)
        return host

    def _actions(self, count=3):
        buttons = []
        for index in range(count):
            button = QToolButton()
            button.setObjectName('act%d' % index)
            button.setText('操作%d' % index)
            button.setToolTip('操作%d' % index)
            buttons.append(button)
        return buttons

    def test_01_action_indicator_follows_active_button_and_reuse(self):
        actions = self._actions(3)
        host = self._host(actions)
        indicator = host._action_indicator
        self.assertIsInstance(indicator, SlidingIndicator)
        self.assertEqual(indicator._anim.duration(), SHELL_MOTION['indicator'])
        host.set_current_action(0, animate=False)
        _wait(30)

        host.set_current_action('act1', animate=True)
        self.assertTrue(_wait_animation(indicator._anim))
        APP.processEvents()
        self.assertEqual(indicator.geometry(), QRect(actions[1].geometry()))
        self.assertEqual(host.current_action(), 'act1')
        self.assertEqual(host.current_action_index(), 1)

        # 快速连点：旧动画 stop 后从当前几何续接，指示器始终可见。
        for key in (2, 0, 'act2', 1, 0):
            host.set_current_action(key, animate=True)
            APP.processEvents()
            self.assertFalse(indicator.isHidden())
        self.assertTrue(_wait_animation(indicator._anim))
        APP.processEvents()
        self.assertEqual(indicator.geometry(), QRect(actions[0].geometry()))

        # 页面分段控件复用同一 SlidingIndicator 实现，而非第二套动画。
        segments = host.set_action_segments([('a', '一'), ('b', '二'), ('c', '三')])
        _wait(40)
        segments.set_current('c', animate=False)
        self.assertIsInstance(segments._indicator, SlidingIndicator)
        self.assertEqual(segments._indicator.geometry(), QRect(segments._buttons[2].geometry()))

    def test_02_flyout_item_hover_expands_without_width_jump(self):
        bar = ShellSideBar()
        group = bar.add_group('创作')
        bar.add_item('imageGenerationPage', '图片生成', FIF.PHOTO, group=group)
        bar.add_item('videoCreationPage', '视频制作', FIF.CAMERA, group=group)
        bar.set_expanded(False, animate=False)
        bar.resize(px(SHELL_WIDTH['collapsed']), px(600))
        bar.show()
        APP.processEvents()
        self.addCleanup(lambda: bar._close_flyout(immediate=True))
        flyout = bar._open_group_flyout('创作')
        self.assertIsNotNone(flyout)
        item = flyout._entry_buttons[0]
        width_before = flyout.width()
        collapsed = item._collapsed_width

        item.enterEvent(QEvent(QEvent.Enter))
        self.assertTrue(_wait_animation(item._anim))
        APP.processEvents()
        self.assertGreater(item.flyoutReveal, 0.95)
        self.assertGreater(item.width(), collapsed)
        self.assertEqual(flyout.width(), width_before)
        self.assertFalse(flyout._grace.isActive())  # hover 不触发 E1 关闭宽限

        try:
            set_reduced_motion(True)
            item.leaveEvent(QEvent(QEvent.Leave))
            self.assertEqual(item.flyoutReveal, 0.0)
            item.enterEvent(QEvent(QEvent.Enter))
            self.assertEqual(item.flyoutReveal, 1.0)
            self.assertNotEqual(item._anim.state(), item._anim.Running)
        finally:
            set_reduced_motion(False)
        bar._close_flyout(immediate=True)

    def test_03_surface_floating_token_and_glass_off_opaque_paint(self):
        self.assertEqual(SURFACE_FLOATING['blur'], 32)
        self.assertEqual(SURFACE_FLOATING['radius'], 20)
        self.assertEqual(SURFACE_FLOATING['bottom_gap'], 24)
        self.assertEqual(SURFACE_FLOATING['highlight'], 1)
        self.assertEqual(SURFACE_FLOATING['fill_light_alpha'], round(255 * 0.92))
        self.assertEqual(SURFACE_FLOATING['fill_dark_alpha'], round(255 * 0.88))

        host = self._host(self._actions(1))
        bar = host.action_bar
        self.assertTrue(bar._floating)
        self.assertEqual(bar._radius, px(SHELL_RADIUS['floating']))
        self.assertGreaterEqual(host.layout().contentsMargins().bottom(), px(24))

        try:
            materials.set_glass_enabled(False)
            bar.hoverAmount = 1.0
            bar.pressAmount = 1.0
            self.assertEqual(bar._effective_fill().alpha(), 255)
            # QGraphicsDropShadowEffect 会让 QWidget.render 走合成路径，
            # 临时摘掉阴影后直接取本控件 paintEvent 的填充像素。
            bar.setGraphicsEffect(None)
            pixmap = QPixmap(bar.width(), bar.height())
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            bar.render(painter)
            painter.end()
            self.assertEqual(pixmap.toImage().pixelColor(px(6),
                                                         bar.height() // 2).alpha(), 255)
        finally:
            materials.set_glass_enabled(True)

        apply_ui_mode('light')
        try:
            self.assertEqual(materials.floating_fill().alpha(),
                             SURFACE_FLOATING['fill_light_alpha'])
        finally:
            apply_ui_mode('dark')
        self.assertEqual(materials.floating_fill().alpha(),
                         SURFACE_FLOATING['fill_dark_alpha'])

    def test_04_quick_actions_stagger_real_callback_escape_and_outside(self):
        calls = []
        actions = []
        for index in range(2):
            button = QToolButton()
            button.setObjectName('quickSrc%d' % index)
            button.setText('快捷%d' % index)
            button.clicked.connect(lambda _checked=False, i=index: calls.append(i))
            actions.append(button)
        host = self._host(actions)
        self.assertTrue(host.quick_main.isVisible())

        host.open_quick_actions()
        menu = host._quick_menu
        self.assertLessEqual(len(menu._items), 3)
        self.assertEqual(len(menu._items), 2)
        self.assertEqual(menu._stagger_ms, SHELL_MOTION['stagger'])
        menu._items[0].click()
        self.assertEqual(calls, [0])
        _wait(SHELL_MOTION['hover'] + 40)

        host.open_quick_actions()
        menu = host._quick_menu
        QTest.keyClick(menu, Qt.Key_Escape)
        self.assertFalse(menu.isVisible())

        host.open_quick_actions()
        menu = host._quick_menu
        outside = QMouseEvent(QEvent.MouseButtonPress, QPointF(2, 2), Qt.LeftButton,
                              Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(host, outside)
        self.assertFalse(menu.isVisible())

    def test_05_scroll_accumulation_compacts_and_restores(self):
        page = QWidget()
        area = QScrollArea()
        content = QWidget()
        content.setMinimumHeight(px(1200))
        area.setWidget(content)
        page_layout = QVBoxLayout(page)
        page_layout.addWidget(area)
        stack = QStackedWidget()
        stack.addWidget(page)
        actions = self._actions(2)
        host = self._host(actions, stack=stack)
        bar = area.verticalScrollBar()
        bar.setRange(0, 200)
        bar.setValue(0)
        host.set_current_action(0, animate=False)
        self.assertEqual(host.action_bar.height(), px(SHELL_HEIGHT['floating_expanded']))

        bar.setValue(12)
        APP.processEvents()
        self.assertEqual(host.action_bar.height(), px(SHELL_HEIGHT['floating_expanded']))
        bar.setValue(30)
        APP.processEvents()
        self.assertTrue(_wait_animation(host._height_anim))
        APP.processEvents()
        self.assertTrue(host.compact)
        self.assertEqual(host.action_bar.height(), px(SHELL_HEIGHT['floating_compact']))
        self.assertEqual(host.current_action_index(), 0)
        self.assertGreaterEqual(host.quick_main.height(), px(28))

        bar.setValue(20)
        APP.processEvents()
        self.assertTrue(_wait_animation(host._height_anim))
        APP.processEvents()
        self.assertFalse(host.compact)
        self.assertEqual(host.action_bar.height(), px(SHELL_HEIGHT['floating_expanded']))

        try:
            set_reduced_motion(True)
            bar.setValue(200)
            APP.processEvents()
            self.assertEqual(host.action_bar.height(), px(SHELL_HEIGHT['floating_compact']))
            self.assertNotEqual(host._height_anim.state(), host._height_anim.Running)
        finally:
            set_reduced_motion(False)


if __name__ == '__main__':
    unittest.main()
