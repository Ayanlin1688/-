"""W4.6 设置页重建验收：SettingsSubNav + PaneStack + 拆 SettingCardGroup。

硬断言（来自 verdict-W4a-20261207.md 第 75-76 行）：
- findChildren(SettingCardGroup) == 0
- 子导航恰有一项 checked
- <1200px 导航方向 vertical → horizontal
- 重启回到原窗格（appearance.settings_pane）
"""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtWidgets import QApplication, QBoxLayout, QWidget
from qfluentwidgets import SettingCardGroup

from core.config_manager import ConfigManager
from ui.pages.settings_page import SettingsPage
from ui.shell.settings_subnav import SettingsSubNav
from ui.shell.pane_stack import PaneStack
from tests.qt_scale_support import flush_layout


class SettingsSubNavTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _page(self, cfg=None):
        cfg = cfg or ConfigManager()
        return SettingsPage(cfg, lambda *args: None)

    def test_no_setting_card_group_remains(self):
        """旧行式容器被全部替换：运行期不应再有 SettingCardGroup。"""
        page = self._page()
        try:
            self.assertEqual(len(page.findChildren(SettingCardGroup)), 0)
        finally:
            page.deleteLater()

    def test_subnav_is_settings_subnav_with_exactly_one_checked(self):
        page = self._page()
        try:
            self.assertIsInstance(page.rail, SettingsSubNav)
            self.assertIsInstance(page.page_stack, PaneStack)
            all_buttons = list(page.rail.buttons().values())
            checked = [b for b in all_buttons if b.isChecked()]
            self.assertEqual(len(checked), 1, '子导航恰有一项 checked')
            # railActive 兼容属性同样恰一项（bool 真值）。
            active = [b for b in all_buttons if b.property('railActive')]
            self.assertEqual(len(active), 1)
        finally:
            page.deleteLater()

    def test_indicator_target_matches_checked_entry_only(self):
        """R1：checked 项 == 胶囊目标；分组标题不进入按钮表、不参与定位。"""
        page = self._page()
        try:
            rail = page.rail
            rail.show()
            flush_layout(self.app, rail)
            self.assertTrue(rail._headers)
            self.assertFalse(any(header in rail._buttons.values() for header in rail._headers))
            for key, button in rail.buttons().items():
                with self.subTest(key=key):
                    rail.set_checked(key, False)
                    self.app.processEvents()
                    self.assertEqual(rail.indicator_target_key(), key)
                    self.assertTrue(button.isChecked())
                    target = button.geometry()
                    capsule = rail.indicator_geometry()
                    self.assertEqual(capsule.x(), target.x())
                    self.assertEqual(capsule.y(), target.y())
                    self.assertEqual(capsule.width(), target.width())
                    self.assertEqual(capsule.height(), target.height())
        finally:
            page.deleteLater()

    def test_narrow_switches_orientation_vertical_to_horizontal(self):
        page = self._page()
        try:
            page._apply_settings_responsive(False)
            self.assertEqual(page.rail.orientation(), 'vertical')
            page._apply_settings_responsive(True)
            self.assertEqual(page.rail.orientation(), 'horizontal')
            # 响应式 shell 方向同步切换。
            self.assertEqual(page.shell_layout.direction(), QBoxLayout.TopToBottom)
        finally:
            page.deleteLater()

    def test_settings_pane_restored_after_restart(self):
        cfg = ConfigManager()
        page = self._page(cfg)
        try:
            page._switch_page('task')
            self.assertEqual(cfg.config['appearance'].get('settings_pane'), 'task')
            restored = self._page(cfg)
            try:
                self.assertEqual(restored._current_page_key(), 'task')
            finally:
                restored.deleteLater()
        finally:
            page.deleteLater()


if __name__ == '__main__':
    unittest.main()
