"""U4 旧主题 UI 删除包 + U5 排版收尾验收（V11–V16 / D5–D8）。

逐条对应 docs/review/verdict-U2-20261208.md 第三/五节与
docs/review/audit-hidden-ui-20261208.md 第三节：

V11 设置中心总览页换新自绘组件（主题三选一 / 强调色四球 / 开关组），深色可读；
V12 工作台空态在 1000×680 下不裁切；
V13 统计卡深色有实心填充（alpha ≥ 200、ΔL ≥ 4）；
V14 设置页 API Key 卡两行紧凑行高；
V15 侧栏触发器 16px / text3 / 「展开分组」语义；
V16 成功率统一 0%；
D8 视频页生成参数底部留白 ≥ 16px；
另加旧主题零件模块引用清零的源码护栏。

所有断言基于实测几何与像素，不依赖硬编码界面尺寸。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint, QSize
from PyQt5.QtGui import QColor, QImage, QIcon, QPainter
from PyQt5.QtWidgets import QApplication, QHBoxLayout

from core.config_manager import ConfigManager
from core.i18n import set_language, tr
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui import materials
from ui.components.settings_overview import (
    AccentOrb, OverviewCard, OverviewSwitchRow, ThemeChoiceCard,
)
from ui.theme import apply_ui_mode
from ui.tokens import px


# ---------------------------------------------------------------------------
# 像素工具
# ---------------------------------------------------------------------------
def hex_rgb(value):
    value = str(value).lstrip('#')
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def render_on(widget, background):
    image = QImage(widget.size(), QImage.Format_ARGB32)
    image.fill(QColor(*background))
    painter = QPainter(image)
    widget.render(painter, QPoint(0, 0))
    painter.end()
    return image


def theme_background(theme_id):
    return hex_rgb(materials.THEMES[theme_id]['bg1'])


def relative_luminance(rgb):
    channels = []
    for value in rgb[:3]:
        c = value / 255.0
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def lightness_star(rgb):
    """CIELAB 明度 L*：暗部走线性段，避免近黑区把 ΔL 高估成「假通过」。"""
    y = max(relative_luminance(rgb), 0.0)
    return 903.3 * y if y <= 0.008856 else 116 * (y ** (1.0 / 3.0)) - 16


def color_distance(first, second):
    return sum((a - b) ** 2 for a, b in zip(first[:3], second[:3])) ** 0.5


def closest_in_rect(image, rect, target):
    """``rect`` 内与 ``target`` 最接近的像素距离（越小说明真的画出了该颜色）。"""
    best, sample = 9999.0, None
    left = max(0, rect.left())
    top = max(0, rect.top())
    right = min(image.width(), rect.right() + 1)
    bottom = min(image.height(), rect.bottom() + 1)
    for x in range(left, right):
        for y in range(top, bottom):
            color = image.pixelColor(x, y).getRgb()[:3]
            distance = color_distance(color, target)
            if distance < best:
                best, sample = distance, color
    return best, sample


def closest_in_top_strip(image, target, rows=5):
    """卡片上缘（避开右上 ✓ 角标）与 ``target`` 最接近的像素距离。"""
    best, sample = 9999.0, None
    for x in range(10, max(11, image.width() // 2)):
        for y in range(0, rows):
            color = image.pixelColor(x, y).getRgb()[:3]
            distance = color_distance(color, target)
            if distance < best:
                best, sample = distance, color
    return best, sample


class _QtCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('zh-CN')
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        self.addCleanup(apply_ui_mode, 'dark')
        self.addCleanup(set_language, 'zh-CN')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.config = ConfigManager(self.root / 'config.json')


# ---------------------------------------------------------------------------
# V11 设置中心总览页
# ---------------------------------------------------------------------------
class SettingsOverviewTests(_QtCase):
    def setUp(self):
        super().setUp()
        from ui.main_window import MainWindow
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.resize(1400, 900)
        self.window.show()
        flush_layout(self.app, self.window)
        self.settings = self.window.settings_page
        self.window.switchTo(self.settings)
        flush_layout(self.app, self.window)
        self.settings.show_center()
        flush_layout(self.app, self.settings)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_u4_1_overview_uses_self_painted_components(self):
        settings = self.settings
        self.assertEqual(sorted(settings.theme_tiles), ['auto', 'dark', 'light'])
        for key, tile in settings.theme_tiles.items():
            self.assertIsInstance(tile, ThemeChoiceCard, '%s 主题卡必须是自绘 ThemeChoiceCard' % key)
            self.assertIsInstance(tile.parentWidget(), OverviewCard,
                                  '%s 主题卡必须挂在 OverviewCard 里' % key)
            self.assertEqual(tile.minimumHeight(), px(150))
            self.assertGreaterEqual(tile.height(), px(150))
        self.assertEqual(sorted(settings.accent_orbs),
                         ['blue', 'indigo', 'purple', 'teal'])
        for key, orb in settings.accent_orbs.items():
            self.assertIsInstance(orb, AccentOrb, '%s 强调色必须是自绘 AccentOrb' % key)
            self.assertEqual(orb.size(), QSize(px(52), px(74)))
        self.assertEqual(len(settings.overview_pref_rows), 3)
        for row in settings.overview_pref_rows:
            self.assertIsInstance(row, OverviewSwitchRow)
            self.assertEqual(row.height(), px(56), '开关行高必须是 56px')
            self.assertTrue(row.switch.isVisible())
        self.assertEqual(settings.root.spacing(), px(24), '总览页卡片间距必须是 24px')
        # 三张卡之间实测间距（页头与首卡之间同口径）。
        cards = [widget for widget in settings.findChildren(OverviewCard)]
        self.assertEqual(len(cards), 3)
        gaps = []
        for upper, lower in zip(cards, cards[1:]):
            gaps.append(lower.geometry().top() - upper.geometry().bottom() - 1)
        for gap in gaps:
            self.assertGreaterEqual(gap, px(24) - 2, '卡片间距不足 24px：%d' % gap)

    def test_u4_1_accent_orbs_left_aligned_with_12px_gap(self):
        """四球行必须左对齐 + 球间精确 12px（不能像 WrapLayout 那样居中并拉散）。"""
        settings = self.settings
        row = settings.accent_orb_row
        self.assertIsInstance(row, QHBoxLayout, '强调色行必须是 QHBoxLayout')
        self.assertEqual(row.spacing(), px(12), '球间布局间距必须是 12px')
        self.assertEqual(row.contentsMargins().left(), 0)
        orbs = [settings.accent_orbs[key]
                for key in ('blue', 'indigo', 'purple', 'teal')]
        card = orbs[0].parentWidget()
        margin = card.body.contentsMargins().left()

        def gaps():
            return [orbs[index + 1].mapTo(card, QPoint(0, 0)).x()
                    - (orbs[index].mapTo(card, QPoint(0, 0)).x() + orbs[index].width())
                    for index in range(3)]

        # 首球贴卡片内容左边距 = 左对齐（改前是被整行居中，起点在卡宽一半附近）。
        self.assertEqual(
            orbs[0].mapTo(card, QPoint(0, 0)).x(), margin,
            '首球未贴卡片内容左边距（左对齐）：实际 x=%d / 期望 %d'
            % (orbs[0].mapTo(card, QPoint(0, 0)).x(), margin))
        for orb in orbs:
            self.assertEqual(orb.size(), QSize(px(52), px(74)), '球尺寸被布局拉伸了')
        for gap in gaps():
            self.assertLessEqual(abs(gap - px(12)), 1,
                                 '球间实测间隙必须是 12±1：%s' % gaps())
        # 左对齐的判据：末球右侧必须留空白，而不是把整行铺满。
        used = (orbs[-1].mapTo(card, QPoint(0, 0)).x() + orbs[-1].width()) - margin
        available = card.width() - margin * 2
        self.assertGreaterEqual(
            available - used, px(20),
            '四球行未左对齐（右侧没有剩余空白）：可用 %d / 占用 %d' % (available, used))

        # 窄窗 1000 宽：不裁切、间距不变（4×52 + 3×12 = 244，远小于卡宽）。
        self.window.resize(1000, 680)
        flush_layout(self.app, self.window)
        settings.show_center()
        flush_layout(self.app, self.settings)
        self.assertGreater(card.width(), px(244) + margin * 2,
                           '1000 宽下强调色卡容不下四球：卡宽 %d' % card.width())
        for gap in gaps():
            self.assertLessEqual(abs(gap - px(12)), 1,
                                 '窄窗下球间间隙变形：%s' % gaps())
        right = orbs[-1].mapTo(card, QPoint(0, 0)).x() + orbs[-1].width()
        self.assertLessEqual(
            right, card.width() - card.body.contentsMargins().right() + 1,
            '窄窗下末球被卡片右边界裁切：右沿 %d / 卡宽 %d' % (right, card.width()))

    def test_u4_1_accent_orb_selection_resolves_auto_theme(self):
        """V11/U6：主题卡按 raw theme 选中；强调色球按色值选中，与主题 id 脱钩。

        v3.8.3 后「主题」与「强调色」彻底分离：主题只有 dark/light/auto，
        强调色由 appearance.accent 覆盖色决定；旧主题 id → (明暗, 强调色) 的
        语义迁移由 ``core/config_manager.py`` 的 r13 迁移承担，本用例只锁 UI 选中态。
        """
        from ui import palettes
        settings = self.settings
        config = self.config

        def selected_theme():
            return [key for key, tile in settings.theme_tiles.items() if tile.is_selected()]

        def selected_orbs():
            return [key for key, orb in settings.accent_orbs.items() if orb.is_selected()]

        def restore():
            materials.set_accent_override(None)
            config.config.setdefault('appearance', {})['accent'] = ''
            apply_ui_mode('dark')

        self.addCleanup(restore)

        # 1) auto 必须选中「跟随系统」卡；auto 解析出的明暗只影响主题，不影响 accent。
        config.config.setdefault('appearance', {})['theme'] = 'auto'
        settings._sync_overview_state()
        self.assertEqual(selected_theme(), ['auto'], 'auto 必须只选中跟随系统卡')

        # 2) 显式 dark / light：对应主题卡选中，auto 卡取消。
        for mode in ('dark', 'light'):
            config.config.setdefault('appearance', {})['theme'] = mode
            settings._sync_overview_state()
            self.assertEqual(selected_theme(), [mode], '%s 必须只选中对应主题卡' % mode)
            self.assertFalse(settings.theme_tiles['auto'].is_selected(),
                             '%s 下跟随系统卡不得选中' % mode)

        # 3) 四个强调色球：点选后只选中自己，materials token 同步到球色。
        for key, orb in settings.accent_orbs.items():
            settings._set_accent_theme(key)
            self.assertEqual(selected_orbs(), [key],
                             '%s 应只选中对应球，实际 %s' % (key, selected_orbs()))
            self.assertEqual(materials.accent_color().upper(), orb.color.upper(),
                             '%s 的 token 强调色未同步：%s vs %s'
                             % (key, materials.accent_color(), orb.color))

        # 4) 默认态：dark 原生 accent #7893C4 不在四预设内 → 无球选中；
        #    light 原生 accent #2563EB = blue → 只选中经典蓝。
        materials.set_accent_override(None)
        apply_ui_mode('dark')
        settings._sync_overview_state()
        self.assertEqual(selected_orbs(), [], 'dark 默认 accent 不应命中四预设')
        materials.set_accent_override(None)
        apply_ui_mode('light')
        settings._sync_overview_state()
        self.assertEqual(selected_orbs(), ['blue'], 'light 默认 accent 应选中经典蓝')

        # 5) 旧 id 回落：r13 迁移负责语义转换；resolve 只保证未知值不炸。
        self.assertEqual(palettes.resolve('midnight'), 'light')

    def test_u4_1_titles_and_captions_are_visible_pixels_in_both_themes(self):
        """V11 核心判据：深色下标题/说明必须真的画出可读像素（容差 ≤ 26）。"""
        settings = self.settings
        for theme in ('dark', 'light'):
            with self.subTest(theme=theme):
                apply_ui_mode(theme)
                flush_layout(self.app, settings)
                palette = materials.palette()
                background = theme_background(theme)
                title_target = hex_rgb(palette['text1'])
                caption_target = hex_rgb(palette['text2'])
                for key, tile in settings.theme_tiles.items():
                    image = render_on(tile, background)
                    title_distance, title_sample = closest_in_rect(
                        image, tile.title_label.geometry(), title_target)
                    caption_distance, caption_sample = closest_in_rect(
                        image, tile.caption_label.geometry(), caption_target)
                    self.assertLessEqual(
                        title_distance, 26,
                        '%s/%s 标题未按 palette text1 画出（最近像素 %s，距离 %.1f）'
                        % (theme, key, title_sample, title_distance))
                    self.assertLessEqual(
                        caption_distance, 26,
                        '%s/%s 说明未按 palette text2 画出（最近像素 %s，距离 %.1f）'
                        % (theme, key, caption_sample, caption_distance))
                for key, orb in settings.accent_orbs.items():
                    image = render_on(orb, background)
                    distance, sample = closest_in_rect(
                        image, orb.name_label.geometry(), caption_target)
                    self.assertLessEqual(
                        distance, 26,
                        '%s/%s 强调色标签不可读（最近像素 %s，距离 %.1f）'
                        % (theme, key, sample, distance))

    def test_u4_1_selected_tile_uses_accent_border_and_badge(self):
        settings = self.settings
        self.config.config.setdefault('appearance', {})['theme'] = 'auto'
        settings._sync_overview_state()
        self.assertTrue(settings.theme_tiles['auto'].is_selected())
        self.assertFalse(settings.theme_tiles['dark'].is_selected())
        settings._set_theme_mode('dark')
        flush_layout(self.app, settings)
        self.app.processEvents()
        self.assertTrue(settings.theme_tiles['dark'].is_selected(),
                        '_set_theme_mode(dark) 后深色卡必须进入选中态')
        self.assertFalse(settings.theme_tiles['light'].is_selected())
        accent = hex_rgb(materials.accent_color())
        background = theme_background(materials.THEME_ID)
        selected_image = render_on(settings.theme_tiles['dark'], background)
        unselected_image = render_on(settings.theme_tiles['light'], background)
        selected_distance, selected_sample = closest_in_top_strip(selected_image, accent)
        unselected_distance, _ = closest_in_top_strip(unselected_image, accent)
        self.assertLessEqual(
            selected_distance, 12,
            '选中卡描边必须是主色：最近像素 %s，距离 %.1f' % (selected_sample, selected_distance))
        self.assertGreaterEqual(
            unselected_distance, 40,
            '未选中卡描边不应是主色：距离 %.1f' % unselected_distance)


# ---------------------------------------------------------------------------
# V13 统计卡深色填充
# ---------------------------------------------------------------------------
class StatCardFillTests(_QtCase):
    def setUp(self):
        super().setUp()
        from ui.main_window import MainWindow
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.show()
        flush_layout(self.app, self.window)
        self.page = self.window.workspace_page

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_u4_4_dark_stat_cards_use_surface_card_fill(self):
        apply_ui_mode('dark')
        flush_layout(self.app, self.page)
        palette = materials.palette()
        # V17：ΔL 基准取 bg1——窗口主底色。标准 CIE L* 下 #171C25 vs #090D1A
        # = 6.36（bg2 仅 2.18，故不取 bg2）；卡片实际位于渐变 t≈0.18，
        # 该处插值背景 ΔL≈4.93（alpha 235 合成后 4.48），仍 ≥4。
        # 注意：bg1 基准只是「卡片锚定顶部」的代理，不保证渐变下半部；
        # 卡片下移/页面变矮需复测。lightness_star 已补 CIE 暗部线性段，
        # 本用例实测 ΔL=6.36，阈值 ≥4 不变。
        background = hex_rgb(palette['bg1'])
        for index, card in enumerate(self.page.summary.stat_cards):
            tint = card._tint
            self.assertIsNotNone(tint, '统计卡 #%d 深色下必须有填充' % index)
            self.assertGreaterEqual(tint.alpha(), 200,
                                    '统计卡 #%d 填充 alpha=%d < 200' % (index, tint.alpha()))
            delta = abs(lightness_star(tint.getRgb()[:3]) - lightness_star(background))
            self.assertGreaterEqual(
                delta, 4.0,
                '统计卡 #%d 与页面底色 ΔL=%.2f < 4（tint=%s / bg=%s）'
                % (index, delta, tint.getRgb()[:3], background))
        # 描边仍然可见：填充之后画的 1px 边不得被 alpha 235 的填充盖掉。
        card = self.page.summary.stat_cards[0]
        origin = card.mapTo(self.page, QPoint(0, 0))
        image = render_on(self.page, background)
        top_border = image.pixelColor(origin.x() + card.width() // 2, origin.y()).getRgb()[:3]
        inside = image.pixelColor(origin.x() + card.width() - px(8),
                                  origin.y() + card.height() // 2).getRgb()[:3]
        self.assertGreaterEqual(
            color_distance(top_border, inside), 6,
            '统计卡上缘描边被填充盖掉：边 %s / 填充 %s' % (top_border, inside))


# ---------------------------------------------------------------------------
# V12 / D5 工作台空态
# ---------------------------------------------------------------------------
class EmptyStateVisibilityTests(_QtCase):
    def setUp(self):
        super().setUp()
        from ui.main_window import MainWindow
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.resize(1000, 680)
        self.window.show()
        flush_layout(self.app, self.window)
        self.window.switchTo(self.window.workspace_page)
        flush_layout(self.app, self.window)
        self.page = self.window.workspace_page
        self.panel = self.page.queue_panel

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_u4_3_empty_state_fully_visible_at_1000x680(self):
        panel = self.panel
        empty = panel.empty_panel
        self.assertTrue(empty.isVisible(), '无任务时工作台空态必须显示')
        self.assertGreaterEqual(empty.minimumHeight(), px(220),
                                '空态最小高度不足 220px：%d' % empty.minimumHeight())
        # 把空态滚到视口内（队列面板顶部对齐视口顶部）后测量。
        scroll = self.page.body_scroll
        content = scroll.widget()
        scroll.verticalScrollBar().setValue(empty.mapTo(content, QPoint(0, 0)).y())
        flush_layout(self.app, self.window)
        self.app.processEvents()
        self.assertGreaterEqual(
            empty.height(), empty.minimumHeight(),
            '空态实际高度 %d < 最小高度 %d' % (empty.height(), empty.minimumHeight()))
        visible = empty.visibleRegion().boundingRect().height()
        self.assertGreaterEqual(
            visible, empty.minimumHeight(),
            '空态可见高度 %d < 最小高度 %d（1000×680 下被裁切）' % (visible, empty.minimumHeight()))
        # 面板本身必须整体落在父容器可见区内（不是"比视口还高、只露出半截"）。
        self.assertGreaterEqual(
            visible, empty.height() - 1,
            '空态面板被父容器裁切：可见 %d / 面板高 %d' % (visible, empty.height()))
        # 四件套逐一确认没有被挤出面板下沿（用几何位置而不是 visibleRegion：
        # 子控件的 visibleRegion 在未 expose 前可能是空矩形，容易误报）。
        for name in ('empty_icon', 'empty_label', 'empty_hint', 'empty_button'):
            widget = getattr(panel, name)
            self.assertTrue(widget.isVisible(), '%s 不可见' % name)
            bottom = widget.mapTo(empty, QPoint(0, 0)).y() + widget.height()
            self.assertLessEqual(
                bottom, empty.height(),
                '%s 被挤出空态面板：底 %d / 面板高 %d' % (name, bottom, empty.height()))
        self.assertIs(panel.empty_label, empty.title_label)
        self.assertIs(panel.empty_hint, empty.caption_label)
        self.assertIs(panel.empty_button, empty.action_button)


# ---------------------------------------------------------------------------
# V15 / D8 侧栏触发器
# ---------------------------------------------------------------------------
class FlyoutTriggerTests(_QtCase):
    def setUp(self):
        super().setUp()
        from ui.main_window import MainWindow
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.resize(1400, 900)
        self.window.show()
        flush_layout(self.app, self.window)
        self.sidebar = self.window._shell_sidebar
        apply_ui_mode('dark')
        self.sidebar.set_expanded(False, animate=False)
        flush_layout(self.app, self.window)
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_u4_5_triggers_are_16px_text3_and_say_expand_group(self):
        sidebar = self.sidebar
        self.assertTrue(sidebar._group_triggers, '侧栏必须有分组')
        multi = [title for title, items in sidebar._group_items.items() if len(items) >= 2]
        single = [title for title, items in sidebar._group_items.items() if len(items) < 2]
        self.assertTrue(multi, '至少应有一个多项目分组')
        for title in multi:
            trigger = sidebar._group_triggers[title]
            self.assertFalse(trigger.isHidden(), '%s 折叠态必须有浮出触发器' % title)
            self.assertTrue(trigger.isVisible(), '%s 触发器必须可见' % title)
            self.assertEqual(trigger.iconSize(), QSize(px(16), px(16)),
                             '%s 触发器图标必须是 16px' % title)
            self.assertIn(tr('展开分组'), trigger.toolTip(),
                          '%s 触发器 tooltip 必须以「展开分组」开头：%s'
                          % (title, trigger.toolTip()))
            self.assertEqual(trigger.accessibleName(), trigger.toolTip(),
                             '无障碍名称必须与 tooltip 同步')
            self.assertIn(title, trigger.toolTip())
        for title in single:
            trigger = sidebar._group_triggers[title]
            self.assertTrue(trigger.isHidden(),
                            '%s 单项目分组不应出现浮出触发器' % title)

    def test_u4_5_trigger_icon_color_follows_palette_text3(self):
        from ui.shell import sidebar_parts
        trigger = self.sidebar._group_triggers[
            next(title for title, items in self.sidebar._group_items.items() if len(items) >= 2)]
        captured = {}

        class _FakeMenu:
            @staticmethod
            def icon(color=None, **kwargs):
                captured['color'] = color
                return QIcon()

        class _FakeFIF:
            MENU = _FakeMenu

        with patch.object(sidebar_parts, 'FIF', _FakeFIF):
            trigger.refresh_icon()
        expected = materials.palette()['text3']
        self.assertEqual(captured.get('color'), expected,
                         '触发器图标必须取 palette text3，实际 %s' % captured.get('color'))
        # 复原真实图标后做渲染验证：字形像素更接近 text3 而不是导航项用的 text2。
        trigger.refresh_icon()
        self.app.processEvents()
        background = theme_background(materials.THEME_ID)
        image = render_on(trigger, background)
        text3 = hex_rgb(expected)
        text2 = hex_rgb(materials.palette()['text2'])
        glyph = None
        best = 9999.0
        for x in range(image.width()):
            for y in range(image.height()):
                color = image.pixelColor(x, y).getRgb()[:3]
                if color_distance(color, background) < 6:
                    continue
                distance = color_distance(color, text3)
                if distance < best:
                    best, glyph = distance, color
        self.assertIsNotNone(glyph, '触发器没有渲染出图标像素')
        self.assertLess(color_distance(glyph, text3), color_distance(glyph, text2),
                        '图标色 %s 更接近 text2 而不是 text3' % (glyph,))


# ---------------------------------------------------------------------------
# V14 API Key 行高 / V16 成功率 / D8 视频页留白
# ---------------------------------------------------------------------------
class ApiKeyCompactRowTests(_QtCase):
    def setUp(self):
        super().setUp()
        from ui.main_window import MainWindow
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.resize(1400, 900)
        self.window.show()
        flush_layout(self.app, self.window)
        self.settings = self.window.settings_page
        self.window.switchTo(self.settings)
        flush_layout(self.app, self.window)
        self.settings._page_buttons['api'].click()
        flush_layout(self.app, self.settings)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def _api_key_card(self):
        from ui.pages.settings_page import CustomSettingCard
        content = self.settings._pages['api'][1]
        for card in content.findChildren(CustomSettingCard):
            if card.isAncestorOf(self.settings.api_key):
                return card
        self.fail('未找到 API Key 卡片')

    def test_u5_6_api_key_card_is_compact_and_two_rows(self):
        settings = self.settings
        card = self._api_key_card()
        self.assertEqual(getattr(card, '_compact_row_height', 0), 84,
                         'API Key 卡必须声明紧凑行高 84')
        for theme in ('dark', 'light'):
            with self.subTest(theme=theme):
                apply_ui_mode(theme)
                flush_layout(self.app, settings)
                self.assertEqual(card.height(), px(84),
                                 'API Key 卡高度必须是 84px，实际 %d' % card.height())
                edit_y = settings.api_key.mapTo(card, QPoint(0, 0)).y()
                button_y = settings.test_button.mapTo(card, QPoint(0, 0)).y()
                self.assertGreater(button_y - edit_y, px(20),
                                   '输入框与测试按钮必须在两行：edit y=%d button y=%d'
                                   % (edit_y, button_y))
                self.assertGreaterEqual(settings.test_button.minimumHeight(), px(32))
                # 内容不得溢出卡片（按钮底边留在卡内）。
                bottom = (settings.test_button.mapTo(card, QPoint(0, 0)).y()
                          + settings.test_button.height())
                self.assertLessEqual(bottom, card.height(),
                                     '测试按钮溢出卡片：底 %d / 卡高 %d' % (bottom, card.height()))
                self.assertLessEqual(card.height(), px(96),
                                     'API Key 卡不再允许回到 ~120px 的旧高度')
        # 窗口从 1400 收到 1000：卡高仍为 84，证明它不再随宽度换行而膨胀。
        self.window.resize(1000, 680)
        flush_layout(self.app, self.window)
        self.settings._page_buttons['api'].click()
        flush_layout(self.app, self.settings)
        self.assertFalse(card.width() < px(680), '1000 宽下 API Key 卡不应进入堆叠态')
        self.assertEqual(card.height(), px(84),
                         '窗口收窄到 1000 后 API Key 卡高度仍须是 84px，实际 %d' % card.height())


class SuccessRateTests(_QtCase):
    def setUp(self):
        super().setUp()
        from ui.main_window import MainWindow
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.show()
        flush_layout(self.app, self.window)
        self.page = self.window.workspace_page

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_u5_7_success_rate_starts_at_zero_percent(self):
        summary = self.page.summary
        self.page._update_summary()
        flush_layout(self.app, self.page)
        self.assertEqual(summary.blocks[1].value.text(), '0%',
                         '空队列下成功率必须显示 0%%，实际 %r' % summary.blocks[1].value.text())
        for block, expected in ((summary.blocks[0], '0/0'), (summary.blocks[2], '0'),
                                (summary.blocks[3], '0')):
            self.assertEqual(block.value.text(), expected)


class VideoBottomSpacingTests(_QtCase):
    def setUp(self):
        super().setUp()
        controller = Mock()
        controller.snapshot_for.return_value = {
            'video-v2': {
                'id': 'video-v2', 'display_name': 'Video V2', 'kind': 'video',
                'available': True, 'ratios': ['9:16'], 'resolutions': ['1088x1920'],
            },
        }
        self.config.model_catalog_controller = controller
        from ui.pages.video_creation_page import VideoCreationPage
        self.page = VideoCreationPage(self.config)
        self.page.resize(1440, 900)
        self.page.show()
        flush_layout(self.app, self.page)

    def tearDown(self):
        self.page.shutdown_workers(wait_ms=2000)
        self.page.close()
        self.page.deleteLater()
        self.app.processEvents()

    def test_u5_8_generate_button_keeps_16px_bottom_gap(self):
        page = self.page
        card = page.settings_card
        layout = card.layout()
        content_bottom = card.rect().bottom() - layout.contentsMargins().bottom()
        button_bottom = page.generate_button.mapTo(card, QPoint(0, 0)).y() + page.generate_button.height()
        self.assertGreaterEqual(
            content_bottom - button_bottom, px(16),
            '生成按钮与卡片内容区底边间距不足 16px：%d' % (content_bottom - button_bottom))


# ---------------------------------------------------------------------------
# U4-2 旧主题零件模块清零（源码护栏）
# ---------------------------------------------------------------------------
class HifidelityRemovedTests(unittest.TestCase):
    # 按串拼接：本文件是 grep 验收的对象，不能自己命中字面量。
    LEGACY_MODULE = 'hifi' + 'delity'

    def test_legacy_theme_module_is_removed(self):
        root = Path(__file__).resolve().parent.parent
        offenders = []
        for folder in ('ui', 'core', 'tests'):
            for path in sorted((root / folder).rglob('*.py')):
                if self.LEGACY_MODULE in path.read_text(encoding='utf-8', errors='ignore'):
                    offenders.append(str(path.relative_to(root)))
        self.assertEqual(offenders, [], '仍残留旧主题零件模块引用：%s' % offenders)
        self.assertFalse((root / 'ui' / (self.LEGACY_MODULE + '.py')).exists(),
                         '旧主题零件模块文件必须删除')

    def test_filter_pill_provides_legacy_colors_contract(self):
        from ui.components import filter_pill
        colors = filter_pill.colors()
        for key in ('text1', 'text2', 'text3', 'accent', 'border', 'accent_rgba',
                    'light', 'surface', 'bg', 'surface_alt', 'accent2'):
            self.assertIn(key, colors, 'filter_pill.colors() 缺少旧键 %s' % key)
        pill = filter_pill.pill(tr('全部'))
        self.assertEqual(pill.height(), px(30))
        self.assertEqual(pill.font().pixelSize(), px(13))
        self.assertIn(colors['text2'].lower(), pill.styleSheet().lower())
        filter_pill.repaint_pill(pill, True)
        self.assertIn(colors['accent'].lower(), pill.styleSheet().lower())
        pill.deleteLater()


if __name__ == '__main__':
    unittest.main()
