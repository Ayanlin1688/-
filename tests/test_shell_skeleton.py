"""整壳骨架组件的独立验证：双态侧栏、滑动胶囊、可打断动画、热区与零硬编码色值。"""
from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import unittest
from PyQt5.QtWidgets import QApplication, QToolButton, QWidget, QHBoxLayout, QSizePolicy
from PyQt5.QtCore import Qt, QEventLoop, QTimer, QRect, QEvent, QPointF, QEasingCurve, QPropertyAnimation
from PyQt5.QtGui import QMouseEvent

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
        from PyQt5.QtWidgets import QStackedWidget, QToolButton
        stack = QStackedWidget()
        host = ShellContentHost(stack)
        # 功能断言：卡片与悬浮岛是两个独立对象。
        self.assertIsNot(host.card, host.action_bar)
        self.assertGreater(host.card.width(), 0)
        # W3/G09 界面结构：无动作时悬浮岛隐藏且 0 高；有动作才 show 并恢复 56px。
        self.assertTrue(host.action_bar.isHidden())
        self.assertEqual(host.action_bar.height(), 0)
        host.set_actions([QToolButton()])
        self.assertFalse(host.action_bar.isHidden())
        self.assertEqual(host.action_bar.height(), px(56))
        host.set_actions([])
        self.assertTrue(host.action_bar.isHidden())
        self.assertEqual(host.action_bar.height(), 0)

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

    def test_step_b_sidebar_width_tokens(self):
        """标准1：侧栏展开 240px / 收起 64px，set_expanded 双态切换生效。"""
        self.assertEqual(SHELL_WIDTH['expanded'], 240)
        self.assertEqual(SHELL_WIDTH['collapsed'], 64)
        bar = self._bar()
        bar.set_expanded(False)
        self.assertFalse(bar.is_expanded())
        self.assertEqual(bar.width_hint(), px(64))
        bar.set_expanded(True)
        self.assertTrue(bar.is_expanded())
        self.assertEqual(bar.width_hint(), px(240))

    def test_step_b_sidebar_fixed_width_after_show_and_scale(self):
        """标准1真bug：show 后实际宽度=240/64，缩放后重建仍成立。"""
        set_interface_scale(1.0)
        host = QWidget()
        layout = QHBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = self._bar()
        layout.addWidget(bar, 0)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(spacer, 1)
        host.resize(px(1000), px(700))
        host.show()
        try:
            bar.set_expanded(True)
            host.layout().activate()
            # W1.2：宽度折叠改为 260ms 双属性动画，等终态再断言（功能断言不变）。
            _wait(SHELL_MOTION['sidebar'] + 60)
            self.assertEqual(bar.width(), px(240))
            self.assertEqual(bar.minimumWidth(), px(240))
            self.assertEqual(bar.maximumWidth(), px(240))
            bar.set_expanded(False)
            host.layout().activate()
            _wait(SHELL_MOTION['sidebar'] + 60)
            self.assertEqual(bar.width(), px(64))
            self.assertEqual(bar.minimumWidth(), px(64))
            self.assertEqual(bar.maximumWidth(), px(64))
            # 缩放联动：重建后的 sidebar 在 125%/150% 仍严格等于 px(240)/px(64)。
            for scale in (1.25, 1.5):
                set_interface_scale(scale)
                scaled = self._bar()
                scaled.set_expanded(True)
                self.assertEqual(scaled.width_hint(), px(240))
                self.assertEqual(scaled.width(), px(240))
                scaled.set_expanded(False)
                self.assertEqual(scaled.width_hint(), px(64))
                self.assertEqual(scaled.width(), px(64))
        finally:
            set_interface_scale(1.0)

    def test_step_b_sidebar_layout_allocates_hint_width(self):
        """标准1实测：QHBoxLayout 按 sizeHint 分配 240/64，不回落到默认缩水宽度。"""
        host = QWidget()
        layout = QHBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = self._bar()
        layout.addWidget(bar, 0)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(spacer, 1)
        host.resize(px(1000), px(700))
        bar.set_expanded(True)
        host.layout().activate()
        self.assertEqual(bar.sizeHint().width(), px(240))
        self.assertEqual(bar.width(), px(240))
        bar.set_expanded(False)
        host.layout().activate()
        self.assertEqual(bar.sizeHint().width(), px(64))
        self.assertEqual(bar.width(), px(64))

    def test_w17_brand_row_hit_tooltip_and_state_chain(self):
        """W1.7：品牌行 h=56，折叠按钮热区≥28，tooltip/accessibleName 随折叠切换。"""
        from ui.shell.brand import ShellBrandRow
        from core.i18n import tr
        brand = ShellBrandRow(expanded=False)
        self.assertEqual(brand.height(), px(56))
        toggle = brand._toggle
        self.assertGreaterEqual(toggle.width(), px(HIT_MIN))
        self.assertGreaterEqual(toggle.height(), px(HIT_MIN))
        # 折叠态：矢量 chevron 向右（零字符渲染），提示「展开侧栏」。
        from PyQt5.QtGui import QPixmap
        from ui.components import brand_widgets
        self.assertEqual(toggle.text(), '')
        self.assertIsInstance(toggle, QToolButton)
        self.assertEqual(toggle.objectName(), 'shellBrandToggle')

        def _render_chevron():
            calls = []
            original = brand_widgets.draw_chevron

            def spy(painter, rect, color, rotation=0.0, pen_width=1.5):
                calls.append((rect.width(), rect.height(), rotation, pen_width))
                return original(painter, rect, color, rotation, pen_width)

            # render() 强制走 paintEvent；临时替换模块级绘制函数记录实际参数。
            brand_widgets.draw_chevron = spy
            try:
                toggle.render(QPixmap(max(toggle.width(), 1), max(toggle.height(), 1)))
            finally:
                brand_widgets.draw_chevron = original
            return calls

        collapsed_draws = _render_chevron()
        self.assertEqual(len(collapsed_draws), 1)
        self.assertEqual(collapsed_draws[0][:2], (px(16), px(16)))
        self.assertEqual(collapsed_draws[0][3], 1.5)
        self.assertEqual(collapsed_draws[0][2], toggle._rotation)
        self.assertEqual(toggle.toolTip(), tr('展开侧栏'))
        self.assertEqual(toggle.accessibleName(), tr('展开侧栏'))
        signals = []
        brand.toggleRequested.connect(lambda: signals.append(1))
        brand.set_expanded(True)
        self.assertEqual(toggle.text(), '')
        expanded_draws = _render_chevron()
        self.assertEqual(len(expanded_draws), 1)
        self.assertEqual(expanded_draws[0][:2], (px(16), px(16)))
        self.assertEqual(expanded_draws[0][3], 1.5)
        self.assertEqual(expanded_draws[0][2], toggle._rotation)
        # 两态 chevron 必须反向（差 180°），证明箭头随折叠状态换向而非恒定图形。
        self.assertEqual(expanded_draws[0][2] - collapsed_draws[0][2], 180.0)
        self.assertEqual(toggle.toolTip(), tr('收起侧栏'))
        self.assertEqual(toggle.accessibleName(), tr('收起侧栏'))
        toggle.click()
        self.assertEqual(signals, [1])
        # 审核 12-07 补齐 ①：logo 用真实品牌位图（非空），非纯色圆占位。
        self.assertFalse(brand._logo.isNull())
        self.assertGreater(brand._logo.width(), 0)
        # ②：品牌行本体读屏名 + 短名 QLabel 可达。
        self.assertEqual(brand.accessibleName(), 'LIN AIGC')
        self.assertEqual(brand._name.text(), 'LIN AIGC')
        # ③：折叠态 logo(y=4..24) 与按钮(y=28..56) 不重叠。
        brand.set_expanded(False)
        lx, ly = brand._logo_geometry
        self.assertLessEqual(ly + brand._logo_h_collapsed, toggle.y())
        # ④：标题栏折叠入口默认隐藏（折叠只留品牌区一个）。
        title = ShellTitleBar('设置')
        self.assertTrue(title.menu_button.isHidden())

    def test_w12_fold_animation_midpoint_and_rapid_click(self):
        """W1.2：260ms 双宽度动画 T+130ms 处宽度严格在 (64,240)；连点 20 次终态正确。"""
        bar = self._bar()
        expanded = px(SHELL_WIDTH['expanded'])
        collapsed = px(SHELL_WIDTH['collapsed'])
        host = QWidget()
        layout = QHBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(bar, 0)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(spacer, 1)
        host.resize(px(1000), px(700))
        host.show()
        app = QApplication.instance()
        app.processEvents()
        try:
            # 展开到终态后，采样折叠动画的中点。
            bar.set_expanded(True, animate=False)
            app.processEvents()
            self.assertEqual(bar.width(), expanded)
            bar.set_expanded(False, animate=True)
            _wait(130)
            mid = bar.width()
            self.assertGreater(mid, collapsed)
            self.assertLess(mid, expanded)
            # 连点 20 次：每次都从当前几何续接，最终落在最后一次目标宽度。
            for i in range(20):
                bar.set_expanded(i % 2 == 0, animate=True)
                app.processEvents()
            bar.set_expanded(True, animate=True)
            _wait(SHELL_MOTION['sidebar'] + 80)
            self.assertEqual(bar.width(), expanded)
        finally:
            # 停掉双宽度动画并释放控件，避免残留定时器影响后续模块的 QTimer 测试。
            bar._width_min_anim.stop()
            bar._width_max_anim.stop()
            host.close()
            host.deleteLater()
            _wait(10)

    def test_step_b_capsule_timing_interrupt_and_resize(self):
        """标准2：胶囊 220-260ms / OutCubic，连点从当前几何续接，resize 立即跟随。"""
        bar = self._bar()
        bar.set_expanded(True)
        bar.resize(px(240), 700)
        bar.show()  # show 后胶囊 isVisible() 为真，才会真正启动位移动画
        self.assertTrue(220 <= SHELL_MOTION['indicator'] <= 260)
        self.assertTrue(220 <= bar._capsule._anim.duration() <= 260)
        self.assertEqual(bar._capsule._anim.easingCurve().type(), QEasingCurve.OutCubic)
        bar.set_current('workspace', animate=False)
        _wait(30)
        initial = QRect(bar._capsule.geometry())
        bar._capsule.move_to(QRect(0, 100, 200, 40), animate=True)
        _wait(60)
        current = QRect(bar._capsule.geometry())
        self.assertNotEqual(current, initial)  # 确认旧动画确已推进到中途
        target = QRect(0, 300, 200, 40)
        bar._capsule.move_to(target, animate=True)
        self.assertEqual(bar._capsule._anim.startValue(), current)
        self.assertEqual(bar._capsule._anim.endValue(), target)
        # 尺寸变化走 _sync_capsule(animate=False)，同步落到新几何且不残留运行中的动画。
        bar.resize(px(240), 900)
        _wait(30)
        item = next(i for i in bar._items if i._key == 'workspace')
        expected_y = item.mapTo(bar._rows, item.rect().topLeft()).y()
        self.assertEqual(bar._capsule.y(), expected_y)
        self.assertNotEqual(bar._capsule._anim.state(), QPropertyAnimation.Running)

    def test_step_b_reduced_motion_direct_values(self):
        """标准3：reduced_motion 下胶囊/指示条 0ms 到位，hover/press 直接落值。"""
        from ui.motion import set_reduced_motion
        from ui.components.glass_surface import GlassSurface, GlassPrimaryButton, SlidingIndicator
        bar = self._bar()
        bar.set_expanded(True)
        bar.set_current('workspace', animate=False)
        _wait(30)
        host = QToolButton()  # 父坐标系，避免顶层窗口 frame 偏移
        indicator = SlidingIndicator(host)
        surface = GlassSurface()
        button = GlassPrimaryButton('ok')
        try:
            set_reduced_motion(True)
            rect = QRect(0, 80, 200, 40)
            bar._capsule.move_to(rect, animate=True)
            self.assertEqual(bar._capsule._anim.duration(), 0)
            self.assertEqual(bar._capsule.geometry(), rect)
            indicator.move_to(rect, animate=True)
            self.assertEqual(indicator._anim.duration(), 0)
            self.assertEqual(indicator.geometry(), rect)
            surface.enterEvent(QEvent(QEvent.Enter))
            button.enterEvent(QEvent(QEvent.Enter))
            button.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, QPointF(1, 1),
                                               Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
            self.assertEqual(surface.hoverAmount, 1.0)
            self.assertEqual(button.hoverLevel, 1.0)
            self.assertEqual(button.pressLevel, 1.0)
            self.assertNotEqual(surface._anim.state(), QPropertyAnimation.Running)
            self.assertNotEqual(button._anim.state(), QPropertyAnimation.Running)
            self.assertNotEqual(button._press_anim.state(), QPropertyAnimation.Running)
        finally:
            set_reduced_motion(False)

    def test_step_b_glass_off_opaque_fallback(self):
        """标准4：glass=False 时 _base_fill alpha=255，圆角/描边/阴影保留，hover/press 不改 alpha。"""
        from ui.components.glass_surface import GlassSurface, GlassActionBar
        surface = GlassSurface()
        island = GlassActionBar()
        try:
            materials.set_glass_enabled(False)
            for glass in (surface, island):
                self.assertEqual(glass._base_fill().alpha(), 255)
                self.assertGreater(glass._radius, 0)
                self.assertIsNotNone(glass.graphicsEffect())
            surface.hoverAmount = 1.0
            surface.pressAmount = 1.0
            self.assertEqual(surface._base_fill().alpha(), 255)
            self.assertEqual(island._base_fill().alpha(), 255)
        finally:
            materials.set_glass_enabled(True)

    def test_w3_aura_points_and_refraction_is_geometry_relative(self):
        """W3：materials.aura_points() 提供主色双光斑（dark 10% / light 7%）。"""
        from ui.theme import apply_ui_mode as apply
        apply('dark')
        dark = materials.aura_points()
        self.assertEqual(len(dark), 2)
        for nx, ny, rgb, alpha in dark:
            self.assertTrue(0.0 <= nx <= 1.0)
            self.assertTrue(0.0 <= ny <= 1.0)
            self.assertEqual(len(rgb), 3)
            self.assertEqual(alpha, round(255 * 0.10))
        apply('light')
        try:
            light = materials.aura_points()
            for _nx, _ny, _rgb, alpha in light:
                self.assertEqual(alpha, round(255 * 0.07))
        finally:
            apply('dark')

    def test_w3_glass_island_count_r13(self):
        """R13：无动作时可见玻璃面仅 1（卡片），有动作后悬浮岛显示（≤3）。"""
        from PyQt5.QtWidgets import QStackedWidget, QToolButton
        from ui.components.glass_surface import GlassSurface
        stack = QStackedWidget()
        host = ShellContentHost(stack)
        host.show()
        try:
            visible = [w for w in host.findChildren(GlassSurface) if w.isVisible()]
            self.assertEqual(len(visible), 1)
            host.set_actions([QToolButton()])
            visible = [w for w in host.findChildren(GlassSurface) if w.isVisible()]
            self.assertLessEqual(len(visible), 3)
            self.assertGreaterEqual(len(visible), 2)
        finally:
            host.set_actions([])

    def test_step_b_hit_minimum(self):
        """标准5：热区下限 HIT_MIN≥28px，导航项与标题栏按钮均满足。"""
        self.assertGreaterEqual(HIT_MIN, 28)
        self.assertGreaterEqual(SHELL_WIDTH['nav_row'], HIT_MIN)
        bar = self._bar()
        for item in bar._items:
            self.assertGreaterEqual(item.minimumHeight(), px(HIT_MIN))
        title = ShellTitleBar('设置')
        self.assertGreaterEqual(title.menu_button.minimumWidth(), px(HIT_MIN))
        self.assertGreaterEqual(title.menu_button.minimumHeight(), px(HIT_MIN))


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
