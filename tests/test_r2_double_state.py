"""R2 双态复核：品牌行、触发器、首个导航项不重叠，头像不再压 logo。"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint, QRect, Qt
from PyQt5.QtWidgets import QApplication

from core.config_manager import ConfigManager
from core.i18n import set_language, tr
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui.shell.sidebar import ShellNavItem


class R2DoubleStateTests(unittest.TestCase):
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
        from ui.main_window import MainWindow
        self.window = MainWindow(manager, network_time=False, model_sync=False)
        self.addCleanup(self.window.close)
        self.addCleanup(self.window.deleteLater)
        self.window.show()
        flush_layout(self.app, self.window)

    def _mapped(self, widget, rect):
        origin = widget.mapTo(self.sidebar, rect.topLeft())
        return QRect(origin, rect.size())

    def _geometry(self):
        brand = self.sidebar._brand
        logo = self._mapped(brand, brand.logo_geometry())
        toggle = self._mapped(brand, brand.toggle_geometry())
        first = next(item for item in self.sidebar._items if isinstance(item, ShellNavItem))
        first_rect = self._mapped(first, first.rect())
        return logo, toggle, first_rect

    def test_double_state_geometry_and_flyout_triggers(self):
        self.sidebar = self.window._shell_sidebar
        self.assertFalse(self.window.user_avatar.isVisible())

        self.sidebar.set_expanded(False, animate=False)
        flush_layout(self.app, self.window)
        logo, toggle, first = self._geometry()
        self.assertLessEqual(logo.bottom(), toggle.top())
        self.assertLessEqual(toggle.bottom(), first.top())

        for title, trigger in self.sidebar._group_triggers.items():
            count = len(self.sidebar._group_items[title])
            with self.subTest(group=title, count=count):
                self.assertEqual(trigger.isVisible(), count >= 2)
                if count >= 2:
                    self.assertFalse(trigger.icon().isNull())
                    self.assertTrue(trigger.accessibleName())
                    self.assertEqual(trigger.text(), '')

        self.sidebar.set_expanded(True, animate=False)
        flush_layout(self.app, self.window)
        logo, toggle, first = self._geometry()
        self.assertLessEqual(logo.right(), toggle.left())
        self.assertTrue(all(not trigger.isVisible()
                            for trigger in self.sidebar._group_triggers.values()))


if __name__ == '__main__':
    unittest.main()
