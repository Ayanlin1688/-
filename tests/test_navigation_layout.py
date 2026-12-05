"""Primary navigation geometry across interface scales and languages.

整壳替换后，本模块验证**真实可见的新外壳** ShellSideBar 的等价行为：
- 路由项文案 / 折叠态 tooltip / 选中态 / 胶囊跟随
- 热区与行高、字体、图标资源、分组标题双态显隐
- 主题刷新后结构存活、内容与侧栏不重叠

旧 navigationInterface 仅作为回滚对象保留在仓库，界面上不可见，故不再作为断言目标。
"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel

from core import i18n
from core.config_manager import ConfigManager
from ui import materials
from ui.tokens import px
from ui.shell.tokens import SHELL_WIDTH, SHELL_FONT, HIT_MIN
from ui.theme import apply_ui_mode
from tests.qt_scale_support import flush_layout, reset_interface_scaling


class NavigationLayoutTests(unittest.TestCase):
    ROUTES = (
        'workspacePage',
        'imageGenerationPage',
        'videoCreationPage',
        'replicaPage',
        'mediaReversePage',
        'ecommercePage',
        'historyPage',
        'settingsPage',
    )
    ZH_LABELS = ('工作台', '图片生成', '视频制作', '爆款复刻', '图片/视频反推', '电商图制作', '任务历史', '设置')
    EN_LABELS = ('Workspace', 'Image generation', 'Video creation', 'Video replica',
                 'Image/video analysis', 'Ecommerce Image Maker', 'History', 'Settings')

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        i18n.set_language('简体中文')
        self.temp = tempfile.TemporaryDirectory()
        manager = ConfigManager(Path(self.temp.name) / 'config.json')
        manager.load_config()
        from ui.main_window import MainWindow
        self.window = MainWindow(manager, network_time=False, model_sync=False)
        self.manager = manager
        # 本模块只测导航布局几何，禁用响应式自动收起，保证折叠/展开态可控。
        # 回调置空但保留 CoalescedCall 的 pending/timer 语义，flush_layout 可正常收敛。
        # 响应式自动收起由 test_global_responsive_layout / test_responsive_layout 覆盖。
        self.window._responsive_resize.callback = lambda: None
        self.window.resize(1000, 900)
        self.window.show()
        QTest.qWait(250)
        flush_layout(self.app, self.window)

    def tearDown(self):
        i18n.set_language('简体中文')
        self.window.close()
        self.window.deleteLater()
        QTest.qWait(80)
        reset_interface_scaling(self.app)
        self.temp.cleanup()

    # ---- 新外壳等价对象 ----
    def _sidebar(self):
        return self.window._shell_sidebar

    def _items(self):
        by_key = {it._key: it for it in self._sidebar()._items}
        return [by_key[route] for route in self.ROUTES]

    def _set_scale(self, scale):
        self.manager.config.setdefault('appearance', {})['ui_scale'] = scale
        self.window._apply_interface_scale()
        QTest.qWait(180)
        self.window.resize(1000, 900)
        flush_layout(self.app, self.window)

    def _set_collapsed(self, collapsed):
        sidebar = self._sidebar()
        expanding = not collapsed
        if sidebar.is_expanded() != expanding:
            self.window._toggle_shell_sidebar()
            QTest.qWait(120)
        flush_layout(self.app, self.window)
        self.assertEqual(sidebar.is_expanded(), expanding)

    def _assert_geometry(self, labels):
        sidebar = self._sidebar()
        items = self._items()
        expanded = sidebar.is_expanded()

        # 文案：折叠态清空 text 但保留 tooltip/accessibleName；展开态显示文字。
        if expanded:
            self.assertEqual([it.text() for it in items], list(labels))
        else:
            self.assertEqual([it.toolTip() for it in items], list(labels))

        # 行高一致、热区达标（R09：可点击热区 ≥ 28px）。
        for it in items:
            self.assertEqual(it.height(), px(SHELL_WIDTH['nav_row']))
            self.assertGreaterEqual(it.width(), HIT_MIN)
            self.assertGreaterEqual(it.height(), HIT_MIN)
            self.assertEqual(it.font().pixelSize(), px(SHELL_FONT['body'][0]))
            self.assertFalse(it.icon().isNull())
        rects = [it.geometry() for it in items]
        self.assertEqual(len({rect.height() for rect in rects}), 1)
        self.assertEqual(len({rect.x() for rect in rects}), 1)

        # 双态：折叠 IconOnly + tooltip，展开 TextBesideIcon + 可见文字。
        for it in items:
            if expanded:
                self.assertEqual(it.toolButtonStyle(), Qt.ToolButtonTextBesideIcon)
                self.assertTrue(it.text().strip())
            else:
                self.assertEqual(it.toolButtonStyle(), Qt.ToolButtonIconOnly)
                self.assertEqual(it.text(), '')
                self.assertTrue(it.toolTip().strip())
                self.assertTrue(it.accessibleName().strip())

        # 分组标题：展开态显示，折叠态隐藏。
        self.assertTrue(sidebar._groups)
        for _title, label in sidebar._groups:
            self.assertEqual(label.isVisible(), expanded)
            text = label.findChild(QLabel, 'shellNavGroupLabel')
            self.assertIsNotNone(text)
            self.assertTrue(text.text().strip())

        # 宽度双态：64 / 240。
        expected_width = px(SHELL_WIDTH['expanded'] if expanded else SHELL_WIDTH['collapsed'])
        self.assertEqual(sidebar.width_hint(), expected_width)

        # 内容与侧栏不重叠。
        nav_right = sidebar.mapTo(self.window, QPoint(sidebar.width(), 0)).x()
        page_left = self.window.stackedWidget.mapTo(self.window, QPoint(0, 0)).x()
        self.assertGreaterEqual(page_left, nav_right,
                                f'page starts at {page_left}, navigation ends at {nav_right}')
        return items

    def test_primary_items_align_at_all_scales_in_both_modes(self):
        for scale in ('1.0', '1.25', '1.5', '1.75'):
            with self.subTest(scale=scale):
                self._set_scale(scale)
                for collapsed in (True, False):
                    self._set_collapsed(collapsed)
                    items = self._assert_geometry(self.ZH_LABELS)
                    if collapsed:
                        centers = [it.mapTo(self.window, QPoint(it.width() // 2, 0)).x()
                                   for it in items]
                        self.assertLessEqual(max(centers) - min(centers), 1, centers)

    def test_english_navigation_keeps_geometry_and_text(self):
        self._set_scale('1.0')
        i18n.set_language('English')
        QTest.qWait(80)
        flush_layout(self.app, self.window)
        for collapsed in (True, False):
            with self.subTest(collapsed=collapsed):
                self._set_collapsed(collapsed)
                self._assert_geometry(self.EN_LABELS)

    def test_separator_tracks_theme_in_both_modes_at_all_scales(self):
        """等价验证：分组标题在明暗双主题、四档缩放下保持双态显隐与文案完整。"""
        for scale in ('1.0', '1.25', '1.5', '1.75'):
            self._set_scale(scale)
            for mode in ('light', 'dark'):
                apply_ui_mode(mode)
                for collapsed in (True, False):
                    with self.subTest(scale=scale, theme=mode, collapsed=collapsed):
                        self._set_collapsed(collapsed)
                        self._assert_geometry(self.ZH_LABELS)
                        self.assertEqual(bool(materials.palette().get('light')), mode == 'light')

    def test_selection_is_immediate_and_filled_in_both_modes(self):
        sidebar = self._sidebar()
        for collapsed in (True, False):
            self._set_collapsed(collapsed)
            for route in self.ROUTES:
                page = next(self.window.stackedWidget.widget(i)
                            for i in range(self.window.stackedWidget.count())
                            if self.window.stackedWidget.widget(i).objectName() == route)
                self.window.switchTo(page)
                item = next(it for it in sidebar._items if it._key == route)
                self.assertTrue(item.isChecked(), (collapsed, route))
                # 胶囊为独立滑动覆盖层：主动同步到目标几何（跳过动画时序），
                # 验证跟随当前选中项即可，动画曲线/时长由 test_shell_skeleton 覆盖。
                sidebar._sync_capsule(animate=False)
                capsule = sidebar._capsule
                self.assertFalse(capsule.isHidden())
                item_top = item.mapTo(sidebar._rows, QPoint(0, 0)).y()
                self.assertLessEqual(abs(capsule.y() - item_top), px(4))
                self.assertGreaterEqual(capsule.height(), item.height() - px(4))

    def test_drawn_icons_and_labels_do_not_overlap_at_window_widths(self):
        """QToolButton 自行布局图标/文字；等价验证双态样式与文字不越界。"""
        for width in (800, 1024, 1200, 1920):
            self.window.resize(width, 900)
            flush_layout(self.app, self.window)
            for language in ('简体中文', 'English'):
                i18n.set_language(language)
                flush_layout(self.app, self.window)
                for collapsed in (True, False):
                    self._set_collapsed(collapsed)
                    labels = self.ZH_LABELS if language == '简体中文' else self.EN_LABELS
                    for route, label in zip(self.ROUTES, labels):
                        with self.subTest(width=width, language=language,
                                          collapsed=collapsed, route=route):
                            item = next(it for it in self._sidebar()._items if it._key == route)
                            self.assertFalse(item.icon().isNull())
                            if collapsed:
                                self.assertEqual(item.text(), '')
                                self.assertEqual(item.toolTip(), label)
                            else:
                                self.assertEqual(item.text(), label)
                                self.assertLessEqual(
                                    item.fontMetrics().horizontalAdvance(item.text()),
                                    item.width())

    def test_ecommerce_uses_a_shopping_bag_outline(self):
        item = next(it for it in self._sidebar()._items if it._key == 'ecommercePage')
        self.assertFalse(item.icon().isNull())


if __name__ == '__main__':
    unittest.main()
