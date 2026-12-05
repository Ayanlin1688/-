"""整壳骨架组件的独立验证：双态侧栏、滑动胶囊、可打断动画、热区与零硬编码色值。"""
from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import unittest
from PyQt5.QtWidgets import QApplication, QToolButton
from PyQt5.QtCore import Qt, QEventLoop, QTimer, QRect

from ui import materials
from ui.theme import apply_ui_mode
from ui.tokens import px, set_interface_scale
from ui.shell.tokens import SHELL_WIDTH, SHELL_MOTION, HIT_MIN
from ui.shell.sidebar import ShellSideBar, ShellCapsule
from ui.shell.titlebar import ShellTitleBar
from ui.shell.content_host import ShellContentHost

from qfluentwidgets import FluentIcon as FIF

APP = None


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


def _wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec_()


class ShellSkeletonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        set_interface_scale(1.0)
        apply_ui_mode('dark', ) if False else None
        from ui.theme import apply_ui_mode as apply
        apply('dark')

    def _bar(self):
        bar = ShellSideBar()
        bar.add_group('创作')
        for key, text, icon in (
            ('workspace', '工作台', FIF.HOME),
            ('imageGeneration', '图片生成', FIF.PHOTO),
            ('videoCreation', '视频制作', FIF.CAMERA),
        ):
            bar.add_item(key, text, icon)
        bar.add_group('管理')
        bar.add_item('settings', '设置', FIF.SETTING)
        bar.resize(px(SHELL_WIDTH['expanded']), 700)
        return bar

    def test_double_width_states(self):
        bar = self._bar()
        bar.set_expanded(False)
        self.assertFalse(bar.is_expanded())
        self.assertEqual(bar.width_hint(), px(64))
        for item in bar._items:
            self.assertTrue(item.toolTip().strip())
            self.assertEqual(item.accessibleName(), item.toolTip())
            self.assertEqual(item.text(), '')
        bar.set_expanded(True)
        self.assertTrue(bar.is_expanded())
        self.assertEqual(bar.width_hint(), px(240))
        for item in bar._items:
            self.assertTrue(item.text().strip())

    def test_hit_area_minimum(self):
        bar = self._bar()
        bar.set_expanded(True)
        for item in bar._items:
            self.assertGreaterEqual(item.minimumHeight(), px(HIT_MIN))
        title = ShellTitleBar('设置')
        self.assertGreaterEqual(title.menu_button.minimumWidth(), px(HIT_MIN))
        self.assertGreaterEqual(title.menu_button.minimumHeight(), px(HIT_MIN))

    def test_capsule_follows_selection_without_flash(self):
        bar = self._bar()
        bar.set_expanded(True)
        bar.resize(px(240), 700)
        bar.set_current('workspace', animate=False)
        _wait(30)
        first = bar._capsule.geometry()
        self.assertFalse(first.isNull())
        # 快速连续点击：动画被 stop 并从当前几何续接，不应崩溃或错位。
        for key in ('imageGeneration', 'videoCreation', 'settings', 'workspace'):
            bar.set_current(key, animate=True)
        _wait(SHELL_MOTION['indicator'] + 120)
        final = bar._capsule.geometry()
        self.assertGreater(final.width(), 0)
        self.assertGreater(final.height(), 0)
        self.assertFalse(bar._capsule.isHidden())

    def test_capsule_follows_width_change(self):
        bar = self._bar()
        bar.set_expanded(True)
        bar.set_current('settings', animate=False)
        _wait(30)
        before = bar._capsule.geometry()
        bar.resize(px(240), 900)
        _wait(30)
        after = bar._capsule.geometry()
        self.assertGreater(after.height(), 0)
        self.assertEqual(after.height(), before.height())

    def test_route_signal(self):
        bar = self._bar()
        seen = []
        bar.routeRequested.connect(seen.append)
        item = next(i for i in bar._items if i._key == 'settings')
        item.click()
        self.assertEqual(seen, ['settings'])

    def test_content_host_has_isolated_glass_island(self):
        from PyQt5.QtWidgets import QStackedWidget
        stack = QStackedWidget()
        host = ShellContentHost(stack)
        self.assertIsNot(host.card, host.action_bar)
        self.assertGreater(host.action_bar.height(), 0)
        self.assertGreater(host.card.width(), 0)

    def test_theme_switch_keeps_widgets_alive(self):
        bar = self._bar()
        bar.set_expanded(True)
        bar.set_current('workspace', animate=False)
        _wait(30)
        apply_ui_mode('light')
        bar.refresh_theme()
        apply_ui_mode('dark')
        bar.refresh_theme()
        self.assertFalse(bar._capsule.isHidden())


class ShellNoHardcodedColorTests(unittest.TestCase):
    """新骨架文件不得硬编码色值（守住全局 160 预算，当前基线 151）。"""

    def test_no_hex_literals(self):
        root = Path(__file__).resolve().parent.parent / 'ui' / 'shell'
        pattern = re.compile(r'#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b')
        for path in sorted(root.rglob('*.py')):
            text = path.read_text(encoding='utf-8')
            found = pattern.findall(text)
            self.assertEqual(found, [], f'{path.name} 含硬编码色值: {found}')


if __name__ == '__main__':
    unittest.main()
