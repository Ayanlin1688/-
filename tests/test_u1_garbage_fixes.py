"""U1 乱码修复包回归：窗口层品牌 logo 隐藏、页头双色对、浮出触发器透明。

对应 ``docs/review/verdict-U1-20261208.md`` 第二节三条 P0：
* V1 窗口左上角残留 ``brand_logo``，与 ShellBrandRow 的 logo 叠成两张；
* V2 深色主题下页头标题不可见（构造期固定色 + 切主题不重刷）；
* V3 折叠态浮出触发器渲染成白色实心方块（Fluent 白底 + 近白图标）。
"""
import os
import re
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QColor
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core.config_manager import ConfigManager
from core.i18n import set_language
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui import materials
from ui.components.brand_widgets import BrandLogo

# QSS 里的色值：既可能是 PageHeader 写的 #RRGGBB，也可能是 Fluent 写的 #AARRGGBB。
_QSS_COLOR = re.compile(r'color\s*:\s*(#[0-9A-Fa-f]{6}|#[0-9A-Fa-f]{8})')
_FLUENT_LABEL_COLOR = re.compile(r'FluentLabelBase\s*\{\s*color\s*:\s*(#[0-9A-Fa-f]{6,8})')
_RGBA = re.compile(r'rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)')

PAGES = (('workspace', 'workspace_page'),
         ('image', 'image_generation_page'),
         ('video', 'video_creation_page'),
         ('replica', 'replica_page'),
         ('mediaReverse', 'media_reverse_page'),
         ('ecommerce', 'ecommerce_page'),
         ('history', 'history_page'),
         ('settings', 'settings_page'))

# 工作台页头沿用调用方传入的固定标题色（历史约定，test_theme_consistency 锁定其
# light/dark 映射）；其余 7 页跟随 palette 的 text1 / text2。
LEGACY_TITLE_COLOR = {'workspace': '#F4F5F7'}


def expected_title_color(name, palette):
    base = LEGACY_TITLE_COLOR.get(name)
    return QColor(materials.map_text_color(base)) if base else QColor(palette['text1'])


def effective_text_color(widget):
    """控件实际生效的文字色：控件级 QSS 优先，其次 Fluent 双色对，最后 palette。"""
    sheet = widget.styleSheet() or ''
    fluent = _FLUENT_LABEL_COLOR.search(sheet)
    if fluent:
        return QColor(fluent.group(1))
    matches = _QSS_COLOR.findall(sheet)
    if matches:
        return QColor(matches[-1])
    light = getattr(widget, 'lightColor', None)
    dark = getattr(widget, 'darkColor', None)
    if isinstance(light, QColor) and isinstance(dark, QColor):
        return dark if not materials.is_light() else light
    from PyQt5.QtGui import QPalette
    return widget.palette().color(QPalette.WindowText)


def rgb_tuple(color):
    color = QColor(color)
    return (color.red(), color.green(), color.blue())


def nav_background_rgb(theme):
    """侧栏底色：``nav`` 叠层按 alpha 合成到窗口底色 bg1 上。"""
    base = QColor(theme['bg1'])
    text = str(theme['nav'])
    match = _RGBA.search(text)
    if not match:
        return rgb_tuple(text)
    alpha = float(match.group(4)) if match.group(4) else 1.0
    channels = [float(match.group(index)) for index in (1, 2, 3)]
    base_channels = [base.red(), base.green(), base.blue()]
    return tuple(round(channel * alpha + base_channel * (1 - alpha))
                 for channel, base_channel in zip(channels, base_channels))


class U1GarbageFixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('zh-CN')
        self.addCleanup(set_language, 'zh-CN')
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        manager = ConfigManager(Path(self.temp.name) / 'config.json')
        manager.load_config()
        self.manager = manager
        from ui.main_window import MainWindow
        self.window = MainWindow(manager, network_time=False, model_sync=False)
        self.addCleanup(self.window.close)
        self.addCleanup(self.window.deleteLater)
        self.window.show()
        flush_layout(self.app, self.window)

    # —— 工具 ——
    def _apply_theme(self, theme):
        self.manager.config.setdefault('appearance', {})['theme'] = theme
        self.window.apply_appearance()
        QTest.qWait(120)
        flush_layout(self.app, self.window)

    def _pages(self):
        return [(name, getattr(self.window, attribute)) for name, attribute in PAGES]

    @staticmethod
    def _header(page):
        return getattr(page, 'page_header', None) or getattr(page, 'single_page_header', None)

    # —— U1-1 ——
    def test_window_brand_logo_hidden_but_kept(self):
        logos = self.window.findChildren(BrandLogo)
        self.assertTrue(logos, '窗口层品牌 logo 对象不应被删除')
        for logo in logos:
            with self.subTest(parent=type(logo.parent()).__name__):
                self.assertFalse(logo.isVisible())
        # 业务入口保留：点击隐藏的品牌 logo 仍回工作台（品牌唯一可见载体是 ShellBrandRow）。
        self.assertIs(self.window.brand_logo, logos[0])
        self.window.switchTo(self.window.history_page)
        QTest.qWait(120)
        self.assertIsNot(self.window.stackedWidget.currentWidget(), self.window.workspace_page)
        QTest.mouseClick(self.window.brand_logo, Qt.LeftButton, pos=QPoint(25, 20))
        QTest.qWait(120)
        self.assertIs(self.window.stackedWidget.currentWidget(), self.window.workspace_page)

    # —— U1-2 ——
    def test_page_header_colors_follow_palette(self):
        for theme in ('dark', 'light'):
            self._apply_theme(theme)
            palette = materials.palette()
            expected_caption = QColor(palette['text2'])
            for name, page in self._pages():
                header = self._header(page)
                with self.subTest(theme=theme, page=name):
                    self.assertIsNotNone(header)
                    self.assertEqual(effective_text_color(header.title_label),
                                     expected_title_color(name, palette))
                    self.assertEqual(effective_text_color(header.caption_label), expected_caption)
                    self.assertEqual(effective_text_color(header._crumb_label), expected_caption)

    def test_page_header_title_readable_on_dark(self):
        self._apply_theme('dark')
        palette = materials.palette()
        background = nav_background_rgb(palette)
        title_rgb = rgb_tuple(palette['text1'])
        self.assertGreaterEqual(materials.contrast_ratio(title_rgb, background), 3.0)
        for name, page in self._pages():
            self.window.switchTo(page)
            QTest.qWait(150)
            flush_layout(self.app, self.window)
            if name == 'ecommerce':
                # 电商页页头在「单个制作」视图里；任务列表视图的标题由 ShellTitleBar 承担。
                page.show_single_creation()
                QTest.qWait(120)
                flush_layout(self.app, self.window)
            elif name == 'settings':
                # 设置页页头在「设置中心总览」窗格；默认窗格是「当前线路」。
                page.show_center()
                QTest.qWait(120)
                flush_layout(self.app, self.window)
            header = self._header(page)
            with self.subTest(page=name):
                self.assertTrue(header.title_label.isVisible())
                self.assertTrue(header.caption_label.isVisible())
                self.assertEqual(effective_text_color(header.title_label),
                                 expected_title_color(name, palette))
                self.assertEqual(effective_text_color(header.caption_label), QColor(palette['text2']))

    # —— U1-3 ——
    def test_flyout_trigger_is_transparent_with_readable_icon(self):
        sidebar = self.window._shell_sidebar
        sidebar.set_expanded(False, animate=False)
        flush_layout(self.app, self.window)
        for theme in ('dark', 'light'):
            self._apply_theme(theme)
            palette = materials.palette()
            ratio = materials.contrast_ratio(rgb_tuple(palette['text2']), nav_background_rgb(palette))
            self.assertGreaterEqual(ratio, 3.0)
            for title, trigger in sidebar._group_triggers.items():
                with self.subTest(theme=theme, group=title):
                    self.assertTrue(trigger.autoRaise())
                    self.assertIn('transparent', trigger.styleSheet())
                    self.assertFalse(trigger.icon().isNull())
                    image = trigger.grab().toImage()
                    for point in ((1, 1), (image.width() - 2, 1),
                                  (1, image.height() - 2), (image.width() - 2, image.height() - 2)):
                        self.assertEqual(image.pixelColor(*point).alpha(), 0,
                                         '浮出触发器不应有实心背景：%s' % (point,))


if __name__ == '__main__':
    unittest.main()
