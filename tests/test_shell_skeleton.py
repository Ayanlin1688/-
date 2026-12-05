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

    def test_glass_off_uses_opaque_fill(self):
        """R10：glass=False 时所有玻璃面走不透明兜底（alpha=255，保留圆角）。"""
        from ui.components.glass_surface import GlassSurface, GlassActionBar
        surface = GlassSurface()
        island = GlassActionBar()
        try:
            materials.set_glass_enabled(False)
            for glass in (surface, island):
                self.assertEqual(glass._base_fill().alpha(), 255)
                self.assertGreater(glass._radius, 0)
            # 不透明兜底下 hover/press 不得改变 alpha（恒为 255）。
            surface.hoverAmount = 1.0
            surface.pressAmount = 1.0
            self.assertEqual(surface._base_fill().alpha(), 255)
            materials.set_glass_enabled(True)
            self.assertLess(surface._base_fill().alpha(), 255)
        finally:
            materials.set_glass_enabled(True)

    def test_reduced_motion_zero_ms(self):
        """R10：reduce_motion=True 时胶囊与指示条位移动画 0ms 直接到位。"""
        from PyQt5.QtCore import QRect, QPropertyAnimation
        from PyQt5.QtWidgets import QWidget
        from ui.motion import set_reduced_motion
        from ui.components.glass_surface import SlidingIndicator
        bar = self._bar()
        bar.set_expanded(True)
        bar.set_current('workspace', animate=False)
        _wait(30)
        host = QWidget()  # 父子坐标系，避免 offscreen 顶层窗口 frame 偏移
        indicator = SlidingIndicator(host)
        try:
            set_reduced_motion(True)
            bar.set_current('imageGeneration', animate=True)
            bar._sync_capsule(animate=True)
            self.assertNotEqual(bar._capsule._anim.state(), QPropertyAnimation.Running)
            target = next(i for i in bar._items if i._key == 'imageGeneration')
            top_left = target.mapTo(bar._rows, target.rect().topLeft())
            self.assertEqual(bar._capsule.y(), top_left.y())
            indicator.move_to(QRect(0, 0, 40, 40), animate=True)
            self.assertEqual(indicator._anim.duration(), 0)
            self.assertEqual(indicator.geometry(), QRect(0, 0, 40, 40))
        finally:
            set_reduced_motion(False)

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
