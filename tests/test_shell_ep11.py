"""E3｜EP11③④ 材质细节定向验收。

覆盖：上缘 24px 内侧反光 / 底缘 1px 厚度线索 / press 与材质同步 + 回弹 /
仅岛内主按钮组融合遮罩；glass=False 全程 alpha=255、reduced_motion 0ms 到位。
"""
from __future__ import annotations

import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import Qt, QEvent, QPointF, QRectF
from PyQt5.QtGui import QImage, QMouseEvent, QPainter, QPainterPath
from PyQt5.QtWidgets import QApplication, QToolButton

from ui import materials, motion
from ui.components.glass_surface import GlassActionBar
from ui.motion import set_reduced_motion
from ui.shell.content_host import ShellContentHost, ShellFusionMask
from ui.shell.sidebar import ShellSideBar
from ui.shell.tokens import SHELL_MOTION, SURFACE_FLOATING
from ui.theme import apply_ui_mode
from ui.tokens import px, interface_scale, set_interface_scale

APP = None
_THEME = None
_SCALE = None


def setUpModule():
    global APP, _THEME, _SCALE
    APP = QApplication.instance() or QApplication([])
    _THEME = materials.THEME_ID
    _SCALE = interface_scale()
    set_interface_scale(1.0)
    apply_ui_mode('dark')


def tearDownModule():
    apply_ui_mode(_THEME or 'dark')
    set_interface_scale(_SCALE if _SCALE is not None else 1.0)


def _path_points(path):
    return [(path.elementAt(index).type,
             round(path.elementAt(index).x, 3),
             round(path.elementAt(index).y, 3))
            for index in range(path.elementCount())]


def _mouse_event(kind):
    return QMouseEvent(kind, QPointF(2, 2), Qt.LeftButton,
                       Qt.LeftButton, Qt.NoModifier)


class Ep11Tests(unittest.TestCase):
    def setUp(self):
        self._saved_reduced_motion = bool(motion._reduced_motion)
        self._saved_glass_enabled = materials.glass_enabled()
        set_reduced_motion(False)
        materials.set_glass_enabled(True)

    def tearDown(self):
        set_reduced_motion(getattr(self, '_saved_reduced_motion', False))
        materials.set_glass_enabled(getattr(self, '_saved_glass_enabled', True))

    def _host(self, count=2):
        buttons = []
        for index in range(count):
            button = QToolButton()
            button.setObjectName('ep11Act%d' % index)
            button.setText('动作%d' % index)
            button.setToolTip('动作%d' % index)
            buttons.append(button)
        host = ShellContentHost()
        host.set_actions(buttons)
        host.resize(px(900), px(640))
        host.show()
        APP.processEvents()
        self.addCleanup(host.close)
        return host, buttons

    def test_01_inner_reflect_24px_gradient_and_fill_alpha(self):
        self.assertEqual(SURFACE_FLOATING['inner_reflect'], 24)
        self.assertGreater(px(SURFACE_FLOATING['inner_reflect']), 0)

        def paint_reflect(press):
            image = QImage(px(120), px(60), QImage.Format_ARGB32)
            image.fill(Qt.transparent)
            rect = QRectF(2, 2, image.width() - 4, image.height() - 4)
            path = QPainterPath()
            path.addRoundedRect(rect, px(20), px(20))
            painter = QPainter(image)
            materials.paint_floating_inner_reflect(painter, rect, path, press)
            painter.end()
            return image

        normal = paint_reflect(0.0)
        x = normal.width() // 2
        self.assertGreater(normal.pixelColor(x, 3).alpha(), 0)
        self.assertEqual(normal.pixelColor(x, px(24) + 8).alpha(), 0)
        pressed = paint_reflect(1.0)
        self.assertLess(pressed.pixelColor(x, 3).alpha(),
                        normal.pixelColor(x, 3).alpha())

        host, _actions = self._host(1)
        bar = host.action_bar
        self.assertTrue(bar._floating)
        try:
            materials.set_glass_enabled(False)
            bar.hoverAmount = 1.0
            bar.pressAmount = 1.0
            bar.pressRebound = 1.0
            self.assertEqual(bar._effective_fill().alpha(), 255)
            bar.setGraphicsEffect(None)
            image = QImage(bar.width(), bar.height(), QImage.Format_ARGB32)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            bar.render(painter)
            painter.end()
            self.assertEqual(image.pixelColor(px(6), bar.height() // 2).alpha(), 255)
        finally:
            materials.set_glass_enabled(True)

    def test_02_bottom_thickness_one_pixel_line(self):
        self.assertEqual(SURFACE_FLOATING['thickness'], 1)

        def paint_line(press):
            image = QImage(px(120), px(60), QImage.Format_ARGB32)
            image.fill(Qt.transparent)
            rect = QRectF(2, 2, image.width() - 4, image.height() - 4)
            painter = QPainter(image)
            materials.paint_floating_thickness(painter, rect, press)
            painter.end()
            return image

        normal = paint_line(0.0)
        x = normal.width() // 2
        bottom_y = int(2 + (normal.height() - 4) - 1)
        self.assertGreater(normal.pixelColor(x, bottom_y).alpha(), 0)
        self.assertEqual(normal.pixelColor(x, bottom_y - px(6)).alpha(), 0)
        pressed = paint_line(1.0)
        self.assertGreater(pressed.pixelColor(x, bottom_y).alpha(),
                           normal.pixelColor(x, bottom_y).alpha())

    def test_03_press_material_sync_rebound_drag_and_reduced(self):
        host, _actions = self._host(1)
        bar = host.action_bar
        self.assertEqual(bar._anim.duration(), SHELL_MOTION['hover'])
        self.assertEqual(bar._press_anim.duration(), SHELL_MOTION['press'])
        effect = bar.graphicsEffect()
        self.assertIsNotNone(effect)
        rest_offset = effect.offset().y()
        reflect_rest = materials.floating_inner_reflect(0.0).alpha()
        thickness_rest = materials.floating_thickness(0.0).alpha()

        def assert_material_sync(strength, label):
            self.assertLess(materials.floating_inner_reflect(strength).alpha(),
                            reflect_rest, label)
            self.assertGreater(materials.floating_thickness(strength).alpha(),
                               thickness_rest, label)
            self.assertLess(effect.offset().y(), rest_offset, label)

        # press：只校验动画目标，不等待事件循环推进；随后直接落值再验材质同步。
        bar.mousePressEvent(_mouse_event(QEvent.MouseButtonPress))
        self.assertEqual(bar._press_anim.endValue(), 1.0)
        self.assertEqual(bar.pressRebound, 0.0)
        bar._press_anim.stop()
        bar.pressAmount = 1.0
        self.assertEqual(bar.pressAmount, 1.0)
        strength = bar._press_strength()
        self.assertGreaterEqual(strength, 0.99)
        assert_material_sync(strength, 'press')

        # 回弹：同样校验目标关键点，并用 setProperty 直接落到可断言状态。
        bar.mouseReleaseEvent(_mouse_event(QEvent.MouseButtonRelease))
        self.assertEqual(bar._press_anim.endValue(), 0.0)
        self.assertEqual(bar._rebound_anim.endValue(), 0.0)
        self.assertEqual(bar._rebound_anim.keyValueAt(0.45), 1.0)
        bar._press_anim.stop()
        bar._rebound_anim.stop()
        bar.setProperty('pressAmount', 0.0)
        bar.setProperty('pressRebound', 1.0)
        self.assertEqual(bar.pressAmount, 0.0)
        self.assertEqual(bar.pressRebound, 1.0)
        rebound_strength = bar._press_strength()
        self.assertGreater(rebound_strength, 0.0)
        assert_material_sync(rebound_strength, 'rebound')
        bar.setProperty('pressRebound', 0.0)
        self.assertEqual(bar.pressRebound, 0.0)
        self.assertEqual(effect.offset().y(), rest_offset)

        bar.set_dragging(True)
        self.assertEqual(bar._press_anim.endValue(), 1.0)
        self.assertEqual(bar.pressRebound, 0.0)
        bar._press_anim.stop()
        bar.pressAmount = 1.0
        self.assertEqual(bar.pressAmount, 1.0)
        assert_material_sync(bar._press_strength(), 'drag')

        bar.set_dragging(False)
        self.assertEqual(bar._press_anim.endValue(), 0.0)
        bar._press_anim.stop()
        bar._rebound_anim.stop()
        bar.setProperty('pressAmount', 0.0)
        bar.setProperty('pressRebound', 0.0)
        self.assertEqual(bar.pressAmount, 0.0)
        self.assertEqual(bar.pressRebound, 0.0)
        self.assertEqual(effect.offset().y(), rest_offset)

        try:
            set_reduced_motion(True)
            bar.mousePressEvent(_mouse_event(QEvent.MouseButtonPress))
            self.assertEqual(bar.pressAmount, 1.0)
            self.assertEqual(bar.pressRebound, 0.0)
            self.assertNotEqual(bar._press_anim.state(), bar._press_anim.Running)
            self.assertNotEqual(bar._rebound_anim.state(), bar._rebound_anim.Running)
            bar.mouseReleaseEvent(_mouse_event(QEvent.MouseButtonRelease))
            self.assertEqual(bar.pressAmount, 0.0)
            self.assertEqual(bar.pressRebound, 0.0)
            bar.set_dragging(True)
            self.assertEqual(bar.pressAmount, 1.0)
            bar.set_dragging(False)
            self.assertEqual(bar.pressAmount, 0.0)
        finally:
            set_reduced_motion(False)

    def test_04_fusion_only_in_island_button_group(self):
        host, actions = self._host(2)
        mask = host._fusion_mask
        self.assertIsInstance(mask, ShellFusionMask)
        self.assertIs(mask.parentWidget(), host.action_bar)
        self.assertEqual(host.card.findChildren(ShellFusionMask), [])
        sidebar = ShellSideBar()
        self.addCleanup(sidebar.close)
        self.assertEqual(sidebar.findChildren(ShellFusionMask), [])
        self.assertIn(host.quick_main, mask._buttons)
        for button in mask._buttons:
            self.assertIs(button.parentWidget(), host.action_bar)
            self.assertIn(button, [host.quick_main] + actions)

        host.set_fusion(0.0, animate=False)
        path0, bridges0 = mask._fusion_geometry(0.0)
        host.set_fusion(1.0, animate=False)
        path1, bridges1 = mask._fusion_geometry(1.0)
        self.assertEqual(bridges0, [])
        self.assertGreaterEqual(len(bridges1), 1)
        self.assertTrue(all(bridge.width() > 0 for bridge in bridges1))
        self.assertNotEqual(_path_points(path0), _path_points(path1))
        self.assertEqual(host.fusion_amount(), 1.0)

        try:
            materials.set_glass_enabled(False)
            image = QImage(mask.width(), mask.height(), QImage.Format_ARGB32)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            mask.render(painter)
            painter.end()
            center = bridges1[0].center()
            self.assertEqual(image.pixelColor(int(center.x()), int(center.y())).alpha(), 255)
        finally:
            materials.set_glass_enabled(True)

        try:
            set_reduced_motion(True)
            host.set_fusion(0.0)
            self.assertEqual(host.fusion_amount(), 0.0)
            self.assertNotEqual(mask._anim.state(), mask._anim.Running)
        finally:
            set_reduced_motion(False)


if __name__ == '__main__':
    unittest.main()
