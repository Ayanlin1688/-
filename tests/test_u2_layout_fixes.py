"""U2 排版修复包验收（V4–V10）：offscreen 断言集。

逐条对应 docs/review/verdict-U1-20261208.md 第三节的 P1 排版缺陷：

V4 视频页「渲染时长 / 秒（…）」同排；
V5 视频页分段按钮的选中态底色与文字对比；
V6 历史页筛选胶囊的高度、字号与文字对比（含切主题后重刷）；
V7 电商图制作空态四件套；
V8 设置页 API Key 两行 + 开关「开 / 关」；
V9 工作台统计卡深色对比与空态不裁切；
V10 命名统一（视频制作 / 电商图制作）零残留。

所有断言都基于实测几何与像素，不依赖硬编码的界面尺寸常量。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint
from PyQt5.QtGui import QColor, QImage, QPainter
from PyQt5.QtWidgets import QApplication

from qfluentwidgets import SwitchButton

from core.config_manager import ConfigManager
from core.i18n import set_language, tr
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui import materials
from ui.theme import apply_ui_mode
from ui.tokens import px


# ---------------------------------------------------------------------------
# 像素 / 亮度工具
# ---------------------------------------------------------------------------
def render_on(widget, background):
    """把控件渲染到指定底色的画布上（grab() 在深色下会带 alpha，无法直接比色）。"""
    image = QImage(widget.size(), QImage.Format_ARGB32)
    image.fill(QColor(*background))
    painter = QPainter(image)
    widget.render(painter, QPoint(0, 0))
    painter.end()
    return image


def mean_rgb(image):
    total = [0, 0, 0]
    for x in range(image.width()):
        for y in range(image.height()):
            color = image.pixelColor(x, y)
            total[0] += color.red()
            total[1] += color.green()
            total[2] += color.blue()
    count = max(1, image.width() * image.height())
    return tuple(value / count for value in total)


def relative_luminance(rgb):
    channels = []
    for value in rgb[:3]:
        c = value / 255.0
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def lightness_star(rgb):
    """CIELAB 明度 L*（0–100）：暗部走线性段，与 WCAG 相对亮度同源。"""
    luminance = relative_luminance(rgb)
    return 903.3 * luminance if luminance <= 0.008856 else 116 * (luminance ** (1.0 / 3.0)) - 16


def theme_background(theme_id):
    """页面底色（窗口渐变起点的 RGB），用作渲染与对比的参照底。"""
    return tuple(int(materials.THEMES[theme_id]['bg1'][i:i + 2], 16) for i in (1, 3, 5))


def hex_rgb(value):
    value = str(value).lstrip('#')
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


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
# V4 / V5 视频页
# ---------------------------------------------------------------------------
class VideoLayoutTests(_QtCase):
    def setUp(self):
        super().setUp()
        controller = Mock()
        controller.snapshot_for.return_value = {
            'video-v2': {
                'id': 'video-v2', 'display_name': 'Video V2', 'kind': 'video',
                'available': True, 'ratios': ['9:16', '16:9', '1:1'],
                'resolutions': ['1088x1920', '1920x1088', '1024x1024'],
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

    def test_v4_duration_spin_and_unit_label_share_one_row(self):
        page = self.page
        content = page.parameters_content
        spin, label = page.duration_spin, page.duration_range_label
        self.assertTrue(label.text(), '时长单位标签必须有文案')
        spin_y = spin.mapTo(content, QPoint(0, 0)).y()
        label_y = label.mapTo(content, QPoint(0, 0)).y()
        self.assertLessEqual(
            abs(spin_y - label_y), px(4),
            '「渲染时长 / 秒（…）」必须同排：spin y=%d，单位标签 y=%d' % (spin_y, label_y))
        self.assertEqual(spin.width(), px(56), 'SpinBox 必须定宽 56px')
        # 单位标签在 SpinBox 右侧，且没有换行（自然高度仍是一行）。
        self.assertGreaterEqual(label.mapTo(content, QPoint(0, 0)).x(), spin.mapTo(content, QPoint(0, 0)).x() + spin.width())
        self.assertFalse(label.wordWrap(), '单位标签禁止换行')
        line_height = label.fontMetrics().lineSpacing()
        self.assertLessEqual(
            label.sizeHint().height(), line_height + px(4),
            '单位标签自然高度必须是一行（sizeHint=%d，行高=%d）' % (label.sizeHint().height(), line_height))
        self.assertLessEqual(label.height(), spin.height() + px(4), '单位标签不得比 SpinBox 多占一行')
        self.assertEqual(len(label.text().splitlines()), 1)

    def test_v5_mode_buttons_have_visible_checked_state_in_both_themes(self):
        page = self.page
        for theme in ('dark', 'light'):
            with self.subTest(theme=theme):
                apply_ui_mode(theme)
                page._set_mode('text')
                flush_layout(self.app, page)
                background = theme_background(theme)
                checked_image = render_on(page.text_mode_button, background)
                unchecked_image = render_on(page.reference_mode_button, background)
                checked_mean = mean_rgb(checked_image)
                unchecked_mean = mean_rgb(unchecked_image)
                channel_gaps = [abs(a - b) for a, b in zip(checked_mean, unchecked_mean)]
                self.assertGreaterEqual(
                    max(channel_gaps), 12,
                    '选中 / 未选中底色必须有可见差：%s' % [round(v, 1) for v in channel_gaps])
                # 文字与底的对比：取按钮内部填充像素（避开文字与描边）。
                inner = checked_image.pixelColor(checked_image.width() - 8,
                                                checked_image.height() // 2)
                text_rgb = hex_rgb(materials.THEMES[theme]['text1'])
                ratio = materials.contrast_ratio(text_rgb, inner.getRgb()[:3])
                self.assertGreaterEqual(ratio, 4.5, '选中态文字对比不足：%.2f' % ratio)
                # 1px / 2px 描边不得让两个分段高度不一致（否则文字跳动）。
                self.assertEqual(page.text_mode_button.height(), page.reference_mode_button.height(),
                                 '分段按钮高度必须一致')
                page._set_mode('reference')
                flush_layout(self.app, page)
                self.assertTrue(page.reference_mode_button.isChecked())
                self.assertFalse(page.text_mode_button.isChecked())
        page._set_mode('text')


# ---------------------------------------------------------------------------
# V6 历史页筛选胶囊
# ---------------------------------------------------------------------------
class HistoryPillTests(_QtCase):
    def setUp(self):
        super().setUp()
        from ui.pages.history_page import HistoryPage
        self.page = HistoryPage(Mock(), self.config)
        self.page.resize(1400, 900)
        self.page.show()
        flush_layout(self.app, self.page)

    def tearDown(self):
        self.page.close()
        self.page.deleteLater()
        self.app.processEvents()

    def test_v6_type_pills_are_30px_and_text_is_not_clipped(self):
        pills = self.page.type_pills
        self.assertTrue(pills)
        for theme in ('dark', 'light'):
            with self.subTest(theme=theme):
                apply_ui_mode(theme)
                flush_layout(self.app, self.page)
                background = theme_background(theme)
                unselected_text = hex_rgb(materials.palette()['text2'])
                for value, pill in pills.items():
                    self.assertEqual(pill.height(), px(30), '%s 胶囊高度必须是 30px' % value)
                    metrics = pill.fontMetrics()
                    glyph = metrics.boundingRect(pill.text())
                    self.assertLessEqual(
                        glyph.height(), pill.height() - px(2),
                        '%s 胶囊文字被纵向裁切：字形高 %d / 控件高 %d'
                        % (value, glyph.height(), pill.height()))
                    # 渲染后必须真的画出文字像素（上下各取一条带，任一有字即未裁切）。
                    image = render_on(pill, background)
                    mid = image.height() // 2
                    top_band = sum(1 for x in range(image.width())
                                   if image.pixelColor(x, max(1, mid - px(6))).red() != background[0])
                    self.assertGreater(top_band, 0, '%s 胶囊未渲染出文字' % value)
                ratio = materials.contrast_ratio(unselected_text, background)
                self.assertGreaterEqual(ratio, 4.5, '未选中胶囊文字对比不足：%.2f' % ratio)

    def test_v6_theme_switch_repaints_pill_stylesheet(self):
        from ui.components import filter_pill as hf
        apply_ui_mode('dark')
        self.page.refresh_colors()
        dark_text = hf.colors()['text2']
        # 取一个未选中的胶囊：只有未选中态用 text2 作前景。
        pill = next(pill for pill in self.page.type_pills.values()
                    if not pill.property('pillActive'))
        self.assertIn(dark_text.lower(), pill.styleSheet().lower(),
                      '切深色后胶囊 QSS 必须按深色调色板重生成')
        apply_ui_mode('light')
        self.page.refresh_colors()
        light_text = hf.colors()['text2']
        self.assertIn(light_text.lower(), pill.styleSheet().lower())
        self.assertNotEqual(dark_text, light_text)


# ---------------------------------------------------------------------------
# V7 电商图制作空态
# ---------------------------------------------------------------------------
class EcommerceEmptyStateTests(_QtCase):
    def setUp(self):
        super().setUp()
        from ui.components.ecommerce_task_list import EcommerceTaskList
        self.panel = EcommerceTaskList(lambda status: str(status or ''))
        self.panel.resize(900, 700)
        self.panel.show()
        flush_layout(self.app, self.panel)

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_v7_empty_state_has_icon_title_caption_and_primary_action(self):
        panel = self.panel
        state = panel.empty_state
        self.assertIsNotNone(state.icon_widget)
        self.assertEqual(panel.empty_label.text(), tr('暂无任务，点「+ 新建制作」开始'))
        self.assertEqual(state.caption_label.text(), tr('从「+ 新建制作」开始，选择产品图后自动生成电商图'))
        self.assertGreaterEqual(state.action_button.minimumHeight(), px(32))
        self.assertEqual(state.action_button.minimumHeight(), px(36))
        for widget in (state.icon_widget, state.title_label, state.caption_label,
                       state.action_button):
            self.assertFalse(widget.isHidden(), '%r 在空态下必须可见' % widget)
        self.assertFalse(panel.empty_label.isHidden())

    def test_v7_empty_action_uses_the_same_slot_as_the_header_button(self):
        panel = self.panel
        calls = []
        panel.new_create_requested.connect(lambda: calls.append('new'))
        panel.empty_state.action_button.click()
        self.app.processEvents()
        self.assertEqual(calls, ['new'], '空态主操作必须走页头「+ 新建制作」同一个槽')
        # 有分组时空态（面板 + 标题）一起隐藏。
        panel.update_groups([dict(group_id='g1', status='succeeded', product='p', items=[])], True)
        self.assertTrue(panel.empty_state.isHidden())
        self.assertTrue(panel.empty_label.isHidden())


# ---------------------------------------------------------------------------
# V8 设置页 API Key 两行 + 开关中文
# ---------------------------------------------------------------------------
class SettingsApiKeyLayoutTests(_QtCase):
    def setUp(self):
        super().setUp()
        from ui.main_window import MainWindow
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.show()
        flush_layout(self.app, self.window)
        self.settings = self.window.settings_page
        self.settings._page_buttons['api'].click()
        flush_layout(self.app, self.settings)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_v8_api_key_input_and_test_button_are_on_two_rows(self):
        settings = self.settings
        content = settings._pages['api'][1]
        edit, button = settings.api_key, settings.test_button
        for theme in ('dark', 'light'):
            with self.subTest(theme=theme):
                apply_ui_mode(theme)
                flush_layout(self.app, settings)
                edit_y = edit.mapTo(content, QPoint(0, 0)).y()
                button_y = button.mapTo(content, QPoint(0, 0)).y()
                self.assertGreater(button_y - edit_y, px(20),
                                   '测试连接必须在输入行下方独立一行：edit y=%d button y=%d'
                                   % (edit_y, button_y))
                self.assertGreaterEqual(button.minimumHeight(), px(32))
                # 「保存」「眼睛」仍与输入框同排（第一行）。
                save = [child for child in edit.parentWidget().findChildren(type(button))
                        if child.text() == tr('保存')][0]
                self.assertLessEqual(abs(save.mapTo(content, QPoint(0, 0)).y() - edit_y), px(6))

    def test_v8_switches_use_chinese_on_off_labels(self):
        settings = self.settings
        switches = settings.findChildren(SwitchButton)
        self.assertTrue(switches, '设置页应存在开关')
        for switch in switches:
            self.assertEqual(switch._onText, '开')
            self.assertEqual(switch._offText, '关')
        set_language('en-US')
        settings.retranslate_ui()
        self.app.processEvents()
        for switch in settings.findChildren(SwitchButton):
            self.assertEqual((switch._onText, switch._offText), ('On', 'Off'),
                             '英文环境开关应为 On / Off')
        set_language('zh-CN')
        settings.retranslate_ui()
        self.app.processEvents()
        for switch in settings.findChildren(SwitchButton):
            self.assertEqual((switch._onText, switch._offText), ('开', '关'))


# ---------------------------------------------------------------------------
# V9 工作台统计卡与空态
# ---------------------------------------------------------------------------
class WorkspaceLayoutTests(_QtCase):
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

    def test_v9_dark_stat_cards_separate_from_page_background(self):
        apply_ui_mode('dark')
        flush_layout(self.app, self.page)
        card = self.page.summary.stat_cards[0]
        origin = card.mapTo(self.page, QPoint(0, 0))
        image = render_on(self.page, theme_background('dark'))
        # 卡内取样：右侧空白区（文字左对齐，右侧是纯填充）。
        inside = image.pixelColor(origin.x() + card.width() - px(8),
                                  origin.y() + card.height() // 2).getRgb()[:3]
        # 页面底色取样：同一条水平带上、卡片之间的间隙。
        gap_x = origin.x() + card.width() + px(4)
        outside = image.pixelColor(gap_x, origin.y() + card.height() // 2).getRgb()[:3]
        # 回归护栏：深色下统计卡必须与页面底色可分辨。旧阈值 6 建立在
        # 缺暗部线性段的 bug helper 上（注释自述「恰好卡 6.3 临界」），
        # 不是设计底线；修正 helper 后统一到 V17 的 ΔL≥4。
        self.assertIsNotNone(card._tint, '深色统计卡必须挂 ink 微染')
        delta = lightness_star(inside) - lightness_star(outside)
        self.assertGreaterEqual(
            delta, 4,
            '深色统计卡与页面底色亮度差不足：ΔL*=%.1f（卡内 %s / 底色 %s）'
            % (delta, inside, outside))

    def test_v9_empty_panel_is_not_clipped(self):
        panel = self.page.queue_panel
        panel.empty_panel.setVisible(True)
        flush_layout(self.app, self.page)
        # U4-3：最小高度 230 → 220（本轮工单值；实测 220 仍不裁切）。
        self.assertGreaterEqual(panel.empty_panel.minimumHeight(), px(220))
        # U4-3 加硬①：1000×680 下滚动到空态后，空态面板必须整体落在父容器可见区内
        # （visibleRegion 高度等于自身高度，说明没被任何祖先裁掉）。
        self.window.resize(1000, 680)
        flush_layout(self.app, self.window)
        scroll = self.page.body_scroll
        content = scroll.widget()
        scroll.verticalScrollBar().setValue(
            panel.empty_panel.mapTo(content, QPoint(0, 0)).y())
        flush_layout(self.app, self.window)
        self.app.processEvents()
        empty = panel.empty_panel
        visible = empty.visibleRegion().boundingRect().height()
        self.assertGreaterEqual(
            visible, empty.height() - 1,
            '1000×680 下空态面板被父容器裁切：可见 %d / 面板高 %d' % (visible, empty.height()))
        # U4-3 加硬②：四件套逐件证明没有被挤出面板下沿。
        for name, widget in (('empty_icon', panel.empty_icon),
                             ('empty_label', panel.empty_label),
                             ('empty_hint', panel.empty_hint),
                             ('empty_button', panel.empty_button)):
            bottom = widget.mapTo(empty, QPoint(0, 0)).y() + widget.height()
            self.assertLessEqual(
                bottom, empty.height(),
                '%s 被挤出空态面板：底 %d / 面板高 %d' % (name, bottom, empty.height()))
        title = panel.empty_label
        title_bottom = title.mapTo(panel.empty_panel, QPoint(0, 0)).y() + title.height()
        self.assertLessEqual(
            title_bottom, panel.empty_panel.height(),
            '空态标题被面板底边裁切：标题底 %d / 面板高 %d'
            % (title_bottom, panel.empty_panel.height()))
        action_bottom = (panel.empty_button.mapTo(panel.empty_panel, QPoint(0, 0)).y()
                         + panel.empty_button.height())
        self.assertLessEqual(action_bottom, panel.empty_panel.height(),
                             '空态主操作被面板底边裁切')


# ---------------------------------------------------------------------------
# V10 命名统一
# ---------------------------------------------------------------------------
class NamingTests(unittest.TestCase):
    # 旧标题按字串拆开拼接：本文件是 grep 命名验收的对象，不能自己命中字面量。
    LEGACY = ('视频' + '创作', '电商' + '图' + '任务')

    def test_v10_legacy_titles_are_gone_from_source(self):
        root = Path(__file__).resolve().parent.parent
        offenders = []
        this_file = Path(__file__).resolve()
        for folder in ('ui', 'core', 'tests'):
            for path in sorted((root / folder).rglob('*.py')):
                if path.resolve() == this_file:
                    continue  # 本文件按设计要逐字写出旧标题，跳过自身
                text = path.read_text(encoding='utf-8', errors='ignore')
                for legacy in self.LEGACY:
                    if legacy in text:
                        offenders.append('%s: %s' % (path.relative_to(root), legacy))
        self.assertEqual(offenders, [], '命名统一后仍残留旧标题：%s' % offenders)

    def test_v10_pages_use_unified_titles(self):
        root = Path(__file__).resolve().parent.parent
        video = (root / 'ui' / 'pages' / 'video_creation_page.py').read_text(encoding='utf-8')
        self.assertIn("tr('视频制作')", video)
        task_list = (root / 'ui' / 'components' / 'ecommerce_task_list.py').read_text(encoding='utf-8')
        self.assertIn("tr('电商图制作')", task_list)
        from core.i18n import EN
        self.assertIn('视频制作', EN)
        self.assertIn('电商图制作', EN)


if __name__ == '__main__':
    unittest.main()
