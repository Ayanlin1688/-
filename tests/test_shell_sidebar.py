"""整壳侧栏回归：选中胶囊可见性 / 选中态非颜色线索 / 胶囊层级 / 连点稳定性。

对应 DESIGN_EXTRACT.md：
- R16 滑动胶囊（G01）：启动即有选中项，胶囊可见且几何 == 目标项矩形；
- R09 状态不得只靠颜色：选中项字重必须与未选中项不同；
- D6 胶囊是背景层：胶囊在导航项之下，导航项背景透明（正文不被色膜压住）；
- G02 连点 20 次不错位；
- R11 折叠态 tooltip / accessibleName 齐全。

探针依据：docs/review/shell-review-20261205.md（C1/C2/C3/I4）。
"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtGui import QFont  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from tests.qt_scale_support import flush_layout, reset_interface_scaling  # noqa: E402
from ui import materials  # noqa: E402
from ui.tokens import px  # noqa: E402


class ShellSidebarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        self.window, self._temp = self._make_window(1400, 900)

    def tearDown(self):
        try:
            self.window.close()
        except RuntimeError:
            pass
        self._temp.cleanup()

    # ---- 夹具 ----
    def _make_window(self, width, height):
        from core.config_manager import ConfigManager
        from ui.main_window import MainWindow
        temp = tempfile.TemporaryDirectory()
        manager = ConfigManager(Path(temp.name) / 'config.json')
        manager.load_config()
        window = MainWindow(manager, network_time=False, model_sync=False)
        window.resize(width, height)
        window.show()
        QTest.qWait(300)
        flush_layout(self.app, window)
        return window, temp

    def _settle(self, ms=260):
        QTest.qWait(ms)
        flush_layout(self.app, self.window)

    @property
    def sidebar(self):
        return self.window._shell_sidebar

    def _item_rect(self, item):
        top_left = item.mapTo(self.sidebar._rows, item.rect().topLeft())
        return (top_left.x(), top_left.y(), item.width(), item.height())

    # ---- G01 ----
    def test_capsule_visible_and_aligned_on_startup(self):
        capsule = self.sidebar._capsule
        self.assertTrue(capsule.isVisible(), '启动即须显示选中胶囊（C1）')

        selected = [it for it in self.sidebar._items if it.is_selected()]
        self.assertEqual(len(selected), 1, '任意时刻只有一个选中项')
        target = selected[0]

        self._settle()
        rect = capsule.geometry()
        expected = self._item_rect(target)
        self.assertEqual(
            (rect.x(), rect.y(), rect.width(), rect.height()), expected,
            '胶囊几何必须与选中项完全一致（R16 / I4：左右内缩 8px）')

    def test_capsule_stays_aligned_after_route_change(self):
        capsule = self.sidebar._capsule
        for key in ('historyPage', 'settingsPage', 'workspacePage'):
            item = next(it for it in self.sidebar._items if it._key == key)
            QTest.mouseClick(item, Qt.LeftButton)
            self._settle()
            rect = capsule.geometry()
            self.assertEqual((rect.x(), rect.y(), rect.width(), rect.height()),
                             self._item_rect(item), '切页后胶囊必须跟随 %s' % key)

    # ---- R09 ----
    def test_selected_item_has_weight_change(self):
        selected = next(it for it in self.sidebar._items if it.is_selected())
        unselected = next(it for it in self.sidebar._items if not it.is_selected())
        self.assertNotEqual(
            selected.font().weight(), unselected.font().weight(),
            '选中态必须有字重变化，不能只靠颜色（R09）')
        self.assertGreaterEqual(selected.font().weight(), QFont.DemiBold)
        self.assertLess(unselected.font().weight(), QFont.DemiBold)

    # ---- D6 ----
    def test_capsule_paints_below_nav_items(self):
        capsule = self.sidebar._capsule
        rows = self.sidebar._rows
        siblings = [w for w in rows.children() if hasattr(w, 'geometry')]
        self.assertIn(capsule, siblings)
        self.assertEqual(siblings.index(capsule), 0, '胶囊必须压在最底层（D6）')
        for item in self.sidebar._items:
            self.assertTrue(
                item.testAttribute(Qt.WA_TranslucentBackground),
                '导航项背景必须透明，否则会遮住胶囊（C2）')
            self.assertLess(
                siblings.index(capsule), siblings.index(item),
                '胶囊必须在导航项之下，正文才不会被主题色膜压住')

    # ---- G02 ----
    def test_twenty_rapid_clicks_end_on_target(self):
        capsule = self.sidebar._capsule
        items = self.sidebar._items
        order = [items[(index * 3) % len(items)] for index in range(20)]
        for item in order:
            QTest.mouseClick(item, Qt.LeftButton)
            QTest.qWait(15)
        last = order[-1]
        self._settle(400)
        rect = capsule.geometry()
        self.assertEqual((rect.x(), rect.y(), rect.width(), rect.height()),
                         self._item_rect(last), '连点 20 次后胶囊必须落在最后点击项上')

    # ---- R11 ----
    def test_collapsed_items_keep_tooltip_and_accessible_name(self):
        self.sidebar.set_expanded(False)
        self._settle()
        for item in self.sidebar._items:
            self.assertTrue(item.toolTip(), '折叠态必须有 tooltip（R11）')
            self.assertEqual(item.accessibleName(), item.toolTip())
            self.assertEqual(item.text(), '', '折叠态不显示文字')

    def test_expanded_width_and_capsule_inset(self):
        self.sidebar.set_expanded(True)
        self._settle()
        self.assertEqual(self.sidebar.width(), px(240))
        capsule = self.sidebar._capsule
        self._settle()
        rect = capsule.geometry()
        self.assertEqual(rect.x(), px(8), '胶囊左内缩 8px（I4）')
        self.assertEqual(rect.width(), self.sidebar.width() - px(16))
        self.sidebar.set_expanded(False)
        self._settle()
        self.assertEqual(self.sidebar.width(), px(64))

    # ---- R14 ----
    def test_hover_feedback_animates_and_reduced_motion_is_instant(self):
        from PyQt5.QtCore import QEvent
        from ui.motion import set_reduced_motion
        item = self.sidebar._items[0]
        self.addCleanup(set_reduced_motion, False)

        QApplication.sendEvent(item, QEvent(QEvent.Enter))
        QTest.qWait(200)
        self.assertGreater(item.hoverLevel, 0.9, 'hover 必须提亮（R14，120ms）')

        QApplication.sendEvent(item, QEvent(QEvent.Leave))
        QTest.qWait(200)
        self.assertLess(item.hoverLevel, 0.1, '离开后回落到常态')

        set_reduced_motion(True)
        QApplication.sendEvent(item, QEvent(QEvent.Enter))
        self.assertEqual(item.hoverLevel, 1.0, '减弱动效下直接到位（R10）')

    # ---- 主题刷新不丢选中态 ----
    def test_theme_refresh_keeps_selection(self):
        selected = next(it for it in self.sidebar._items if it.is_selected())
        weight = selected.font().weight()
        materials.run_theme_callbacks()
        self.sidebar.refresh_theme()
        self.assertIs(next(it for it in self.sidebar._items if it.is_selected()), selected)
        self.assertEqual(selected.font().weight(), weight)


if __name__ == '__main__':
    unittest.main()
