"""U1 乱码修复包回归：窗口层品牌 logo 隐藏、页头双色对、浮出触发器透明、
侧栏导航图标按 palette 重取色。

对应 ``docs/review/verdict-U1-20261208.md`` 第二节三条 P0：
* V1 窗口左上角残留 ``brand_logo``，与 ShellBrandRow 的 logo 叠成两张；
* V2 深色主题下页头标题不可见（构造期固定色 + 切主题不重刷）；
* V3 折叠态浮出触发器渲染成白色实心方块（Fluent 白底 + 近白图标）。
以及同一张深色截图里审核遗漏的第四处：V4 侧栏导航图标在深色下近黑
（``FluentIcon.icon()`` 在浅色启动时固化成黑色 pixmap，切主题只 ``update()``）。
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


def icon_color(icon, size=20):
    """图标 pixmap 的实测主色：取最不透明那一层像素里出现最多的 RGB。

    抗锯齿边缘会向背景混色，所以只统计 alpha 最大的像素，避免把边缘混色
    当成图标色（修复前这里取到的是 (0,0,0) 的近黑固化 pixmap）。
    """
    image = icon.pixmap(size, size).toImage()
    counts = {}
    peak = 0
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            alpha = color.alpha()
            if alpha <= 0:
                continue
            if alpha > peak:
                peak = alpha
                counts = {}
            if alpha == peak:
                key = (color.red(), color.green(), color.blue())
                counts[key] = counts.get(key, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda item: item[1])[0]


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

    # —— U1-4 ——
    def test_nav_icon_color_follows_palette(self):
        """导航/浮出图标必须按 palette 取色：未选中 text2、选中 text1，对比度 ≥ 3。

        修复前：``FluentIcon.icon()`` 在浅色启动时把 SVG 固化成 (0,0,0)，
        深色下图标 (5,6,11) vs 侧栏底色 (15,22,43) 只有约 1.17:1。
        """
        sidebar = self.window._shell_sidebar
        sidebar.set_expanded(False, animate=False)
        flush_layout(self.app, self.window)
        by_key = {item._key: item for item in sidebar._items}
        cases = ('workspacePage', 'settingsPage')
        for key in cases:
            self.assertIn(key, by_key, '侧栏缺少导航项 %s' % key)

        def assert_icon(item, expected, label):
            actual = icon_color(item.icon())
            self.assertIsNotNone(actual, '%s 图标全透明' % label)
            expected_rgb = rgb_tuple(expected)
            for channel, (got, want) in enumerate(zip(actual, expected_rgb)):
                self.assertLessEqual(
                    abs(got - want), 3,
                    '%s 图标色 %s 偏离 palette %s 第 %d 通道' % (label, actual, expected_rgb, channel))
            ratio = materials.contrast_ratio(actual, background)
            self.assertGreaterEqual(ratio, 3.0, '%s 图标对比度 %.2f 不足 3:1' % (label, ratio))

        for theme in ('dark', 'light'):
            self._apply_theme(theme)
            palette = materials.palette()
            background = nav_background_rgb(palette)
            for key in cases:
                item = by_key[key]
                other = 'settingsPage' if key == 'workspacePage' else 'workspacePage'
                with self.subTest(theme=theme, item=key, state='unselected'):
                    sidebar.set_current(other, animate=False)
                    self.assertFalse(item._selected)
                    assert_icon(item, palette['text2'], '%s 未选中' % key)
                with self.subTest(theme=theme, item=key, state='selected'):
                    item.setChecked(True)
                    self.assertTrue(item._selected)
                    assert_icon(item, palette['text1'], '%s 选中' % key)
                    item.setChecked(False)
            sidebar.set_current(self.window.stackedWidget.currentWidget().objectName(),
                                animate=False)
            # 折叠态浮出菜单项：无选中态，图标一律 text2（旧实现把源项的 QIcon 直接带进来）。
            sidebar.set_expanded(False, animate=False)
            flush_layout(self.app, self.window)
            self.assertTrue(sidebar._group_items, '侧栏应至少有 1 个分组')
            for title in list(sidebar._group_items):
                flyout = sidebar._open_group_flyout(title)
                try:
                    self.assertIsNotNone(flyout)
                    self.assertTrue(flyout._entry_buttons)
                    for button in flyout._entry_buttons:
                        with self.subTest(theme=theme, flyout=title, item=button._key):
                            assert_icon(button, palette['text2'], '浮出项 %s' % button._key)
                finally:
                    sidebar._close_flyout(immediate=True)


if __name__ == '__main__':
    unittest.main()
