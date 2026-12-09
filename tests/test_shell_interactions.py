"""E1 侧栏四交互定向验收：折叠帧、手风琴、浮出锚点、调宽与拖拽排序。"""
from __future__ import annotations

import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import Qt, QPoint, QPointF, QEvent, QEventLoop, QTimer
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QHBoxLayout, QWidget, QSizePolicy

from core.config_manager import ConfigManager
from ui.motion import set_reduced_motion
from ui.shell.sidebar import ShellSideBar, NAV_MIME
from ui.shell.tokens import SHELL_MOTION, SHELL_WIDTH
from ui.tokens import px, set_interface_scale
from qfluentwidgets import FluentIcon as FIF

APP = None


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])
    set_interface_scale(1.0)
    set_reduced_motion(False)


def _wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec_()


class ShellInteractionTests(unittest.TestCase):
    def _manager(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        manager = ConfigManager(os.path.join(temp.name, 'config.json'))
        manager.load_config()
        return manager

    def _bar(self, manager=None):
        bar = ShellSideBar(config_manager=manager)
        group = bar.add_group('创作')
        bar.add_item('imageGenerationPage', '图片生成', FIF.PHOTO, group=group)
        bar.add_item('videoCreationPage', '视频制作', FIF.CAMERA, group=group)
        system = bar.add_group('系统')
        bar.add_item('workspacePage', '工作台', FIF.HOME, group=system)
        bar.add_item('settingsPage', '设置', FIF.SETTING, group=system)
        bar.resize(px(SHELL_WIDTH['expanded']), 700)
        return bar

    def _shown_host(self, bar):
        host = QWidget()
        layout = QHBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(bar, 0)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(spacer, 1)
        host.resize(px(1000), px(700))
        host.show()
        APP.processEvents()
        self.addCleanup(host.close)
        return host

    def test_fold_midpoint_width_is_between_two_states(self):
        bar = self._bar()
        host = self._shown_host(bar)
        bar.set_expanded(True, animate=False)
        APP.processEvents()
        bar.set_expanded(False, animate=True)
        _wait(130)
        width = bar.width()
        self.assertGreater(width, px(SHELL_WIDTH['collapsed']))
        self.assertLess(width, px(SHELL_WIDTH['expanded']))
        _wait(SHELL_MOTION['sidebar'] + 40)
        self.assertEqual(bar.width(), px(SHELL_WIDTH['collapsed']))

    def test_accordion_animation_interrupt_and_current_route_group(self):
        bar = self._bar()
        bar.set_expanded(True, animate=False)
        bar.set_current('settingsPage', animate=False)
        stack = bar._group_stacks['创作']
        header = dict(bar._groups)['创作']
        self.assertTrue(bar.group_expanded('创作'))

        self.assertFalse(bar.toggle_group('创作'))
        self.assertFalse(bar.group_expanded('创作'))
        # 当前路由在「系统」，收起「创作」时该组必须保持可见。
        self.assertTrue(bar.group_expanded('系统'))
        _wait(SHELL_MOTION['accordion'] + 30)
        self.assertEqual(stack.height(), 0)

        bar.toggle_group('创作')
        _wait(80)
        self.assertGreater(stack.height(), 0)
        self.assertLess(stack.height(), stack._full_height)
        # 快速连点：stop() 后从当前插值续接，终态明确且不闪断。
        bar.toggle_group('创作')
        bar.toggle_group('创作')
        _wait(SHELL_MOTION['accordion'] + 30)
        self.assertTrue(bar.group_expanded('创作'))
        self.assertEqual(stack.height(), stack._full_height)
        # v3.8.5 R2 最终令：展开 0° / 收起 -90°（旧契约 90° 已废弃）。
        self.assertEqual(int(header.arrow_rotation), 0)

        bar.toggle_group('创作')
        self.assertFalse(bar.group_expanded('创作'))
        bar.set_current('imageGenerationPage', animate=False)
        self.assertTrue(bar.group_expanded('创作'))

    def test_accordion_reduced_motion_is_instant(self):
        bar = self._bar()
        bar.set_expanded(True, animate=False)
        stack = bar._group_stacks['创作']
        try:
            set_reduced_motion(True)
            bar.toggle_group('创作')
            self.assertEqual(stack.height(), 0)
            self.assertEqual(bar._group_stacks['创作']._anim.duration(),
                             SHELL_MOTION['accordion'])
        finally:
            set_reduced_motion(False)

    def test_flyout_anchor_grace_and_escape(self):
        bar = self._bar()
        self._shown_host(bar)
        bar.set_expanded(False, animate=False)
        trigger = bar._group_triggers['创作']
        flyout = bar._open_group_flyout('创作')
        self.assertIsNotNone(flyout)
        self.assertTrue(flyout.windowFlags() & Qt.Popup)
        anchor = trigger.mapToGlobal(QPoint(trigger.width(), 0))
        self.assertEqual(flyout._anchor, anchor)
        _wait(SHELL_MOTION['flyout'] + 30)
        self.assertEqual(flyout.pos().x(), anchor.x())
        self.assertEqual(flyout.pos().y(), anchor.y())

        # 120ms 宽限：刚 leave 不应立刻关闭，enter 取消定时器。
        flyout.leaveEvent(QEvent(QEvent.Leave))
        self.assertTrue(flyout._grace.isActive())
        flyout.enterEvent(QEvent(QEvent.Enter))
        self.assertFalse(flyout._grace.isActive())

        QTest.keyClick(flyout, Qt.Key_Escape)
        self.assertFalse(flyout.isVisible())
        self.assertTrue(trigger.hasFocus())

    def test_resize_handle_clamp_persist_and_collapsed_unaffected(self):
        manager = self._manager()
        bar = self._bar(manager)
        self._shown_host(bar)
        bar.set_expanded(True, animate=False)
        APP.processEvents()
        handle = bar._resize_handle
        self.assertFalse(handle.isHidden())
        self.assertEqual(handle.cursor().shape(), Qt.SplitHCursor)
        self.assertEqual(handle.accessibleName(), '调整侧栏宽度')

        screen = handle.mapToGlobal(QPoint(2, 2))
        press = QMouseEvent(QEvent.MouseButtonPress, QPointF(2, 2), screen,
                            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        handle.mousePressEvent(press)
        far = QMouseEvent(QEvent.MouseMove, QPointF(1002, 2), screen + QPoint(1000, 0),
                          Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        handle.mouseMoveEvent(far)
        self.assertGreaterEqual(bar.width(), px(200))
        self.assertLessEqual(bar.width(), px(320))
        release = QMouseEvent(QEvent.MouseButtonRelease, QPointF(1002, 2),
                              screen + QPoint(1000, 0), Qt.LeftButton,
                              Qt.NoButton, Qt.NoModifier)
        handle.mouseReleaseEvent(release)
        saved = manager.config['appearance']['nav_width']
        self.assertEqual(saved, bar._nav_width)
        self.assertEqual(bar.width_hint(), px(saved))

        bar.set_expanded(False, animate=False)
        self.assertEqual(bar.width(), px(SHELL_WIDTH['collapsed']))
        restored = ShellSideBar(config_manager=manager)
        restored.set_expanded(True, animate=False)
        self.assertEqual(restored.width_hint(), px(saved))

    def test_drag_reorder_persists_and_fixed_items_stay_put(self):
        manager = self._manager()
        bar = ShellSideBar(config_manager=manager)
        group = bar.add_group('创作')
        for key, text, icon in (
            ('workspacePage', '工作台', FIF.HOME),
            ('imageGenerationPage', '图片生成', FIF.PHOTO),
            ('videoCreationPage', '视频制作', FIF.CAMERA),
            ('settingsPage', '设置', FIF.SETTING),
        ):
            bar.add_item(key, text, icon, group=group)
        bar.set_current('workspacePage', animate=False)
        keys = [it._key for it in bar._items]
        fixed = next(it for it in bar._items if it._key == 'workspacePage')
        settings = next(it for it in bar._items if it._key == 'settingsPage')
        moving = next(it for it in bar._items if it._key == 'videoCreationPage')
        target = next(it for it in bar._items if it._key == 'imageGenerationPage')

        self.assertFalse(fixed._draggable)
        self.assertFalse(settings._draggable)
        self.assertIsNone(bar._begin_drag(fixed))

        drag = bar._begin_drag(moving)
        self.assertIsNotNone(drag)
        self.assertEqual(bytes(drag.mimeData().data(NAV_MIME)).decode(), moving._key)
        point = target.mapToGlobal(QPoint(0, target.height() // 2))
        point.setY(point.y() - px(4))
        bar._move_placeholder(point)
        bar._commit_drag(True)

        expected = ['workspacePage', 'videoCreationPage', 'imageGenerationPage', 'settingsPage']
        self.assertEqual([it._key for it in bar._items], expected)
        self.assertEqual(manager.config['appearance']['nav_order'], expected)
        self.assertEqual(keys[0], expected[0])
        self.assertEqual(keys[-1], expected[-1])

        # 键盘替代：向下被固定项 settingsPage 挡住，向上可与 video 让位。
        self.assertFalse(bar._move_item_by_key('imageGenerationPage', 1))
        self.assertTrue(bar._move_item_by_key('imageGenerationPage', -1))
        self.assertEqual(manager.config['appearance']['nav_order'][1:3],
                         ['imageGenerationPage', 'videoCreationPage'])


if __name__ == '__main__':
    unittest.main()
