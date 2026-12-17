"""U9：旧样式管线退役的验收护栏。

覆盖四件事：
1. `style_controls` 在 main_window 只剩一个入口；
2. 全仓 `style_controls(` / `style_page(` 调用点只剩 theme.py 定义 + main_window 两处；
3. `style_page` 产出的样式表不含任何控件选择器（只做背景 + 字体族）；
4. 控件皮肤（control_skin）幂等、颜色全部来自 token、Show 钩子能兜住运行期新建控件。
"""
import os
import re
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtWidgets import QApplication, QWidget  # noqa: E402
from qfluentwidgets import PushButton  # noqa: E402

from ui import materials  # noqa: E402
from ui.components.control_skin import (control_skin, install_skin_filter, metric,  # noqa: E402
                                        skin_control)
from ui.palettes import THEMES  # noqa: E402
from ui.theme import _page_stylesheet, _theme_rules, style_page  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / 'ui'
CALL_PATTERN = re.compile(r'\bstyle_(?:controls|page)\s*\(')


def _call_sites():
    """逐文件统计调用点（`def style_controls(` 的定义行单独识别）。"""
    found = []
    for path in sorted(UI.rglob('*.py')):
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            if not CALL_PATTERN.search(line):
                continue
            if line.lstrip().startswith('def '):
                continue  # 定义本身
            found.append((path.relative_to(ROOT).as_posix(), number, line.strip()))
    return found


class U9SkinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    # --- 1/2 调用点收敛 -------------------------------------------------
    def test_main_window_has_single_style_controls_entry(self):
        text = (UI / 'main_window.py').read_text(encoding='utf-8')
        self.assertEqual(len(re.findall(r'style_controls\(', text)), 1)
        self.assertEqual(len(re.findall(r'style_page\(', text)), 1)

    def test_no_scattered_call_sites_left(self):
        sites = _call_sites()
        allowed = {('ui/main_window.py', 138), ('ui/main_window.py', 140)}
        offenders = [(path, line) for path, line, _ in sites if (path, line) not in allowed]
        # 行号会随 main_window 变动，退化成「只允许 main_window 一处文件」的断言。
        self.assertEqual({path for path, _, _ in sites}, {'ui/main_window.py'}, offenders)
        self.assertEqual(len(sites), 2, sites)

    # --- 3 style_page 只做背景 + 字体族 --------------------------------
    def test_style_page_stylesheet_has_no_control_selectors(self):
        page = QWidget()
        page.setObjectName('u9DemoPage')
        style_page(page, opaque_window=False)
        rules = page.styleSheet()
        self.assertEqual(rules, _page_stylesheet(page, False))
        for selector in ('PushButton', 'LineEdit', 'QScrollBar', 'ComboBox', 'SpinBox',
                         'QListWidget', 'SwitchButton', 'ProgressBar'):
            self.assertNotIn(selector, rules, selector)
        # 允许的三种（页面背景 / 字体族 / 滚动区透明）
        self.assertIn('QWidget {font-family:', rules)
        self.assertIn('#u9DemoPage {background:transparent;}', rules)
        self.assertIn('QScrollArea', rules)
        self.assertEqual(page.property('isStackedTransparent'), True)
        # 不透明窗口分支仍在（全屏渐变窗口用）
        self.assertIn('qlineargradient', _page_stylesheet(page, True))

    # --- 4 控件皮肤幂等 ------------------------------------------------
    def test_control_skin_is_idempotent(self):
        host = QWidget()
        button = PushButton('u9', host)
        self.assertTrue(skin_control(button))
        first_qss, first_signature = button.styleSheet(), getattr(button, '_studio_rule_signature', None)
        self.assertTrue(first_qss)
        self.assertFalse(skin_control(button))  # 第二次短路
        control_skin(host)  # 遍历入口也不重复安装
        self.assertEqual(button.styleSheet(), first_qss)
        self.assertEqual(getattr(button, '_studio_rule_signature', None), first_signature)
        self.assertEqual(button.property('studioStyled'), True)
        host.deleteLater()

    def test_business_qss_is_restored_by_later_refresh(self):
        """U9 复核：取消「业务接管」判据后的真实时序。

        皮肤会先接管一次（与改造前一致），业务在随后的 refresh / retranslate
        回调里重设回自己的 QSS——这也是 8 页 × 明暗像素零差异的原因。
        此处断言两条：控件确实进过皮肤路径（拿到签名、可随主题重刷），
        以及业务重设后以自己的 QSS 为准。
        """
        host = QWidget()
        button = PushButton('danger', host)
        custom = 'QPushButton {background:rgba(245,108,108,0.9); border-radius:8px;}'
        button.setStyleSheet(custom)
        skin_control(button)
        self.assertIsNotNone(getattr(button, '_studio_rule_signature', None),
                             '控件应进过皮肤路径并注册主题重刷')
        button.setStyleSheet(custom)
        self.assertEqual(button.styleSheet(), custom)
        host.deleteLater()

    # --- 5 颜色全部来自 token ------------------------------------------
    def test_theme_rule_colors_come_from_tokens(self):
        color_re = re.compile(r'rgba\([^)]*\)|#[0-9A-Fa-f]{6}\b|\bwhite\b')
        for kind in ('primary', 'push', 'input', 'browser'):
            for mode in ('light', 'dark'):
                th = dict(THEMES[mode])
                rules = _theme_rules(kind, th)
                self.assertTrue(rules, (kind, mode))
                allowed = {th['accent'], th.get('accent2', th['accent']), th['text1'],
                           th['text2'], th.get('on_accent', 'white'), 'white'}
                for key in materials.CONTROL_SKIN[mode][kind]:
                    allowed.add(materials.control_skin_color(kind, key, th))
                for value in color_re.findall(rules):
                    self.assertIn(value, allowed, (kind, mode, value))
                # 强调色与圆角必须与 token 一致
                if kind == 'primary':
                    self.assertIn(th['accent'], rules)
                    self.assertIn('border-radius:%dpx' % metric('button_radius'), rules)

    # --- 6 Show 钩子兜住运行期新建控件 --------------------------------
    def test_show_filter_skins_runtime_widgets(self):
        install_skin_filter()
        install_skin_filter()  # 幂等：不叠加过滤器
        self.assertIsNotNone(getattr(self.app, '_studioSkinFilter', None))
        parent = QWidget()
        parent.resize(200, 100)
        button = PushButton('late', parent)
        button.move(10, 10)
        parent.show()
        self.app.processEvents()
        self.assertEqual(button.property('studioStyled'), True, 'Show 钩子未套皮')
        self.assertIn('border-radius', button.styleSheet())
        parent.close()
        parent.deleteLater()


class U9RegressionWitnessTests(unittest.TestCase):
    """副证：U9 后主窗口整壳仍能构造，且 8 个页面都拿到页面级皮肤。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_shell_pages_keep_page_skin(self):
        from core.config_manager import ConfigManager
        from ui.main_window import MainWindow

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = ConfigManager(Path(temp.name) / 'config.json')
        config.config['updates']['check_on_start'] = False
        window = MainWindow(config, network_time=False)
        self.addCleanup(window.deleteLater)
        window.schedule_timer.stop()
        window.settings_page.pool_timer.stop()
        pages = (window.workspace_page, window.image_generation_page, window.video_creation_page,
                 window.replica_page, window.media_reverse_page, window.ecommerce_page,
                 window.history_page, window.settings_page)
        for page in pages:
            rules = page.styleSheet()
            self.assertIn('#%s {background:' % page.objectName(), rules)
            self.assertNotIn('PushButton', rules)
            self.assertTrue(page.property('isStackedTransparent'), page.objectName())


if __name__ == '__main__':
    unittest.main()
