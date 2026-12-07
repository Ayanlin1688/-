"""New-shell navigation click regressions: expand round trips and single selection.

点击后不得收缩消失的回归迁移到可见的 ShellSideBar：路由项点击仍须切页，
折叠/展开两态与四档缩放下宽度稳定，选中胶囊始终唯一跟随当前页。
旧 navigationInterface 仅是回滚对象，不再作为断言目标。
"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui.shell.tokens import HIT_MIN, SHELL_MOTION, SHELL_WIDTH
from ui.tokens import px


class NavExpandClickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)

    def _window(self):
        from core.config_manager import ConfigManager
        from ui.main_window import MainWindow
        temp = tempfile.TemporaryDirectory()
        manager = ConfigManager(Path(temp.name) / 'config.json')
        manager.load_config()
        window = MainWindow(manager, network_time=False, model_sync=False)
        # 与样板一致：保留 CoalescedCall 语义，但禁用响应式自动收起以固定双态。
        window._responsive_resize.callback = lambda: None
        window.resize(1200, 800)
        window.show()
        QTest.qWait(400)
        flush_layout(self.app, window)
        return temp, window

    @staticmethod
    def _item(window, route):
        return next(it for it in window._shell_sidebar._items if it._key == route)

    @staticmethod
    def _page(window, route):
        return next(window.stackedWidget.widget(i)
                    for i in range(window.stackedWidget.count())
                    if window.stackedWidget.widget(i).objectName() == route)

    def test_click_in_expand_mode_keeps_item_width(self):
        temp, window = self._window()
        try:
            sidebar = window._shell_sidebar
            if not sidebar.is_expanded():
                window._toggle_shell_sidebar()
                QTest.qWait(SHELL_MOTION['sidebar'] + 60)
            flush_layout(self.app, window)
            self.assertTrue(sidebar.is_expanded())
            self.assertEqual(sidebar.width_hint(), px(SHELL_WIDTH['expanded']))
            for route in ('historyPage', 'settingsPage', 'workspacePage'):
                item = self._item(window, route)
                before = item.width()
                item.click()
                QTest.qWait(60)
                flush_layout(self.app, window)
                self.assertTrue(sidebar.is_expanded(), route)
                self.assertEqual(sidebar.width_hint(), px(SHELL_WIDTH['expanded']))
                self.assertGreaterEqual(item.width(), px(HIT_MIN), route)
                self.assertEqual(item.width(), before, route)
                self.assertIs(window.stackedWidget.currentWidget(), self._page(window, route))
        finally:
            window.close()
            window.deleteLater()
            QTest.qWait(200)
            temp.cleanup()

    def test_expand_toggle_round_trip_keeps_widths(self):
        temp, window = self._window()
        try:
            sidebar = window._shell_sidebar
            for _ in range(2):
                window._toggle_shell_sidebar()
                QTest.qWait(SHELL_MOTION['sidebar'] + 60)
                flush_layout(self.app, window)
                for route in ('historyPage', 'settingsPage'):
                    item = self._item(window, route)
                    before = item.width()
                    item.click()
                    QTest.qWait(60)
                    flush_layout(self.app, window)
                    self.assertGreaterEqual(item.width(), px(HIT_MIN), route)
                    self.assertEqual(item.width(), before, route)
            self.assertFalse(sidebar.is_expanded())
            self.assertEqual(sidebar.width_hint(), px(SHELL_WIDTH['collapsed']))
            for route in ('historyPage', 'settingsPage', 'workspacePage'):
                item = self._item(window, route)
                self.assertGreaterEqual(item.width(), px(HIT_MIN), route)
                self.assertLessEqual(item.width(), sidebar.width(), route)
        finally:
            window.close()
            window.deleteLater()
            QTest.qWait(200)
            temp.cleanup()


class NavSelectionSingletonTests(unittest.TestCase):
    """选中胶囊只标识当前页；双态与缩放均保持唯一选中和可读文字/图标。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        from core.config_manager import ConfigManager
        from ui.main_window import MainWindow
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.manager = ConfigManager(Path(self.temp.name) / 'config.json')
        self.manager.load_config()
        self.window = MainWindow(self.manager, network_time=False, model_sync=False)
        self.window._responsive_resize.callback = lambda: None
        self.window.resize(1200, 800)
        self.window.show()
        QTest.qWait(300)
        flush_layout(self.app, self.window)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        QTest.qWait(100)

    def _item(self, route):
        return next(it for it in self.window._shell_sidebar._items if it._key == route)

    def _page(self, route):
        return next(self.window.stackedWidget.widget(i)
                    for i in range(self.window.stackedWidget.count())
                    if self.window.stackedWidget.widget(i).objectName() == route)

    def _set_mode(self, expanded):
        sidebar = self.window._shell_sidebar
        if sidebar.is_expanded() != expanded:
            self.window._toggle_shell_sidebar()
            QTest.qWait(SHELL_MOTION['sidebar'] + 60)
        flush_layout(self.app, self.window)
        self.assertEqual(sidebar.is_expanded(), expanded)

    def _assert_single_selection(self, route):
        sidebar = self.window._shell_sidebar
        item = self._item(route)
        self.assertTrue(item.isChecked(), route)
        self.assertEqual([it._key for it in sidebar._items if it.isChecked()], [route])
        self.assertEqual(item.height(), px(SHELL_WIDTH['nav_row']), route)
        self.assertGreaterEqual(item.height(), px(HIT_MIN), route)
        self.assertFalse(item.icon().isNull(), route)
        if sidebar.is_expanded():
            self.assertTrue(item.text().strip(), route)
        else:
            self.assertTrue(item.toolTip().strip(), route)
            self.assertTrue(item.accessibleName().strip(), route)
        # 选中提示由自绘胶囊承担：同步到位后几何必须贴合当前项。
        sidebar._sync_capsule(animate=False)
        capsule = sidebar._capsule
        self.assertFalse(capsule.isHidden(), route)
        self.assertEqual(capsule.height(), item.height(), route)
        self.assertGreaterEqual(capsule.width(), item.width(), route)
        item_top = item.mapTo(sidebar._rows, QPoint(0, 0)).y()
        self.assertLessEqual(abs(capsule.y() - item_top), px(4), route)

    def test_default_collapsed_rail_has_single_filled_selection(self):
        self._set_mode(False)
        self.window.switchTo(self.window.workspace_page)
        QTest.qWait(60)
        self._assert_single_selection('workspacePage')

    def test_expanded_and_collapsed_toggles_keep_single_filled_selection(self):
        self.window.switchTo(self.window.workspace_page)
        for round_index in range(10):
            self._set_mode(round_index % 2 == 0)
            self.window.switchTo(self.window.workspace_page)
            QTest.qWait(40)
            self._assert_single_selection('workspacePage')

    def test_ten_page_switch_rounds_never_stack_selections(self):
        pages = {
            'workspacePage': self.window.workspace_page,
            'settingsPage': self.window.settings_page,
            'historyPage': self.window.history_page,
            'ecommercePage': self.window.ecommerce_page,
            'replicaPage': self.window.replica_page,
        }
        groups = (('workspacePage', 'settingsPage'), ('historyPage', 'ecommercePage'),
                  ('replicaPage', 'workspacePage'))
        for round_index in range(10):
            for route in groups[round_index % len(groups)]:
                self.window.switchTo(pages[route])
                QTest.qWait(30)
                self._assert_single_selection(route)

    def test_filled_selection_tracks_interface_scale(self):
        sidebar = self.window._shell_sidebar
        for choice in ('1.0', '1.25', '1.5', '1.75'):
            with self.subTest(scale=choice):
                self.manager.config['appearance']['ui_scale'] = choice
                self.window._apply_interface_scale()
                sidebar.set_expanded(False, animate=False)
                flush_layout(self.app, self.window)
                self.window.switchTo(self.window.workspace_page)
                QTest.qWait(80)
                self._assert_single_selection('workspacePage')
                self.assertEqual(self._item('workspacePage').height(),
                                 px(SHELL_WIDTH['nav_row']))
        self.manager.config['appearance']['ui_scale'] = '1.0'
        self.window._apply_interface_scale()
        sidebar.set_expanded(False, animate=False)
        flush_layout(self.app, self.window)
        self.window.switchTo(self.window.workspace_page)
        QTest.qWait(80)
        self._assert_single_selection('workspacePage')

    def test_full_row_edges_click_through_at_all_scales_in_both_modes(self):
        pages = [self._page(route) for route in (
            'workspacePage', 'imageGenerationPage', 'videoCreationPage',
            'replicaPage', 'ecommercePage', 'historyPage', 'settingsPage')]
        for scale in ('1.0', '1.25', '1.5', '1.75'):
            self.manager.config['appearance']['ui_scale'] = scale
            self.window._apply_interface_scale()
            for expanded in (False, True):
                self.window._shell_sidebar.set_expanded(expanded, animate=False)
                flush_layout(self.app, self.window)
                for page in pages:
                    item = self._item(page.objectName())
                    for point in (QPoint(1, item.height() // 2),
                                  QPoint(item.width() - 2, item.height() // 2),
                                  QPoint(item.width() // 2, item.height() - 2)):
                        with self.subTest(scale=scale, expanded=expanded,
                                          route=page.objectName(), point=point):
                            self.window.switchTo(pages[1] if page is pages[0] else pages[0])
                            QTest.mouseClick(item, Qt.LeftButton, pos=point)
                            self.assertIs(self.window.stackedWidget.currentWidget(), page)
                            self.assertTrue(item.isChecked())
                            self.assertEqual(item.height(), px(SHELL_WIDTH['nav_row']))
                            self.assertGreaterEqual(item.width(), px(HIT_MIN))

if __name__ == '__main__':
    unittest.main()
