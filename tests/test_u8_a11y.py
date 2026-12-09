# -*- coding: utf-8 -*-
"""U8：可访问名 / 热区 / 焦点环回归。

口径同 temp/probe_u8.py：MainWindow 1400x900 + 8 页 + 关键弹窗，
库控件 SwitchButton / Indicator / ArrowButton 单列豁免（整区域可点或库内槽位）。
"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import (QApplication, QAbstractButton, QComboBox, QDialog,
                             QToolButton, QWidget)  # noqa: E402

from core.config_manager import ConfigManager  # noqa: E402
from core.i18n import set_language, tr  # noqa: E402
from ui import materials  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.theme import _theme_rules  # noqa: E402
from ui.components.history_dialog import DeleteHistoryDialog  # noqa: E402
from ui.components.platform_preview_dialog import PlatformPreviewDialog  # noqa: E402
from ui.tokens import px  # noqa: E402

WAIVE = {'SwitchButton', 'Indicator', 'ArrowButton'}
INTERACTIVE_CLASSES = ('QAbstractButton', 'Indicator', 'SwitchButton', 'ComboBox',
                       'LineEdit', 'SpinBox', 'Slider')
PAGES = ('workspace_page', 'image_generation_page', 'video_creation_page',
         'replica_page', 'media_reverse_page', 'ecommerce_page',
         'history_page', 'settings_page')


def is_interactive(widget):
    return isinstance(widget, QAbstractButton) or widget.__class__.__name__ in INTERACTIVE_CLASSES[1:]


def effective_hotzone(widget):
    """有效热区 = 宿主矩形：向上找第一个不小于 28×28 的祖先。

    qfluentwidgets 的指示器 / 滚动条箭头自身只有 10×10～42×22，指针事件由外层
    宿主（``SwitchButton`` 整行、``ScrollBarGroove``）接收，所以豁免要看宿主是否
    达到 28×28，而不是只看类名。找不到合格宿主时返回 ``None``，由调用方判失败。
    """
    host = widget.parentWidget()
    while host is not None:
        if host.width() >= px(28) and host.height() >= px(28):
            return host
        host = host.parentWidget()
    return None


class U8A11yTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        config = ConfigManager(Path(self.temp.name) / 'config.json')
        config.config['updates']['check_on_start'] = False
        self.window = MainWindow(config, network_time=False, model_sync=False)
        self.window.resize(1400, 900)
        self.window.show()
        QTest.qWait(100)

    def tearDown(self):
        set_language('zh-CN')
        self.window.close()
        self.window.deleteLater()
        QTest.qWait(30)
        self.temp.cleanup()

    def pages(self):
        return [getattr(self.window, name) for name in PAGES]

    def walk_pages(self):
        seen = set()
        for page in self.pages():
            self.window.switchTo(page)
            QTest.qWait(40)
            for widget in self.window.findChildren(QAbstractButton):
                if id(widget) in seen:
                    continue
                seen.add(id(widget))
                if widget.isVisible():
                    yield widget

    def test_accessible_names_all_pages_and_titlebar(self):
        missing = [(widget.__class__.__name__, widget.text() if hasattr(widget, 'text') else '')
                   for widget in self.walk_pages()
                   if not (widget.accessibleName() or '').strip()]
        self.assertEqual(missing, [], missing[:10])
        bar = self.window.titleBar
        for attr, key in (('minBtn', '最小化'), ('maxBtn', '最大化'), ('closeBtn', '关闭')):
            self.assertEqual(getattr(bar, attr).accessibleName(), tr(key))

    def test_interactive_hotzones_at_least_28(self):
        waived = []
        too_small = []
        no_host = []
        roots = [self.window]
        dialogs = [DeleteHistoryDialog([], {}, self.window),
                   PlatformPreviewDialog(self.window, {'platforms': [], 'manifest': {'items': []}})]
        roots.extend(dialogs)
        for dialog in dialogs:
            dialog.show()
        QTest.qWait(80)
        seen = set()
        for root in roots:
            for widget in [root] + root.findChildren(QWidget := __import__(
                    'PyQt5.QtWidgets', fromlist=['QWidget']).QWidget):
                if id(widget) in seen or not is_interactive(widget) or not widget.isVisible():
                    continue
                seen.add(id(widget))
                if widget.width() >= px(28) and widget.height() >= px(28):
                    continue
                if widget.__class__.__name__ in WAIVE:
                    # V21 / T6.3：豁免的判据不是「类名在名单里」就放行，而是
                    # **有效热区 = 宿主矩形**——库内部件（指示器、滚动条箭头）
                    # 的视觉尺寸可以小于 28，但它必须落在一个 ≥28×28 的宿主里，
                    # 指针事件由该宿主接收。找不到这样的宿主就不许豁免。
                    # 详见 docs/review/waivers-hotzone-20261209.md。
                    host = effective_hotzone(widget)
                    if host is None:
                        no_host.append((widget.__class__.__name__,
                                        widget.width(), widget.height()))
                    else:
                        waived.append((widget.__class__.__name__,
                                       widget.width(), widget.height(),
                                       host.__class__.__name__, host.width(), host.height()))
                else:
                    too_small.append((widget.__class__.__name__, widget.width(), widget.height()))
        self.assertEqual(too_small, [], too_small[:10])
        self.assertEqual(no_host, [], '豁免件缺少 ≥28×28 宿主：%s' % no_host[:10])
        self.assertGreaterEqual(len(waived), 4, waived)  # SwitchButton + Indicator + 2 ArrowButton
        for dialog in dialogs:
            dialog.close()
            dialog.deleteLater()

    def test_focus_ring_rules_and_tab_traversal(self):
        accent = materials.palette()['accent']
        for kind in ('primary', 'push', 'input'):
            rules = _theme_rules(kind)
            self.assertIn(':focus', rules, kind)
            self.assertIn(accent, rules, kind)
        tool_buttons = [button for button in self.window.findChildren(QToolButton)
                        if button.__class__.__name__ == 'ShellNavItem' and button.isVisible()]
        self.assertTrue(tool_buttons)
        button = tool_buttons[0]
        button.setFocus()
        self.assertEqual(self.window.focusWidget(), button)
        self.assertIn(':focus', button.styleSheet())
        self.assertIn(accent, button.styleSheet())
        for page in self.pages():
            self.window.switchTo(page)
            QTest.qWait(30)
            QTest.keyClick(self.window, Qt.Key_Tab)
            self.assertIsNotNone(self.window.focusWidget())

    def test_dialog_hotzones(self):
        delete = DeleteHistoryDialog([], {}, self.window)
        delete.show()
        QTest.qWait(60)
        for button in (delete.keep_files, delete.delete_files):
            self.assertGreaterEqual(button.height(), px(28))
        preview = PlatformPreviewDialog(self.window,
                                        {'platforms': [], 'manifest': {'items': []}})
        preview.show()
        QTest.qWait(60)
        clears = [button for button in preview.findChildren(QAbstractButton)
                  if button.isVisible() and button.text() == tr('取消全选')]
        self.assertEqual(len(clears), 2)
        for button in clears:
            self.assertGreaterEqual(button.height(), px(28))
        delete.close()
        preview.close()

    def test_language_switch_refreshes_accessible_names(self):
        set_language('en-US')
        QTest.qWait(120)
        self.assertEqual(self.window.titleBar.closeBtn.accessibleName(), 'Close')
        self.assertEqual(self.window.titleBar.minBtn.accessibleName(), '最小化')  # 目录无对应英译
        missing = [(widget.__class__.__name__, widget.text() if hasattr(widget, 'text') else '')
                   for widget in self.walk_pages()
                   if not (widget.accessibleName() or '').strip()]
        self.assertEqual(missing, [], missing[:10])
        # 自动命名的控件在语言切换后必须跟随重翻（accName == 当前文案）。
        stale = [(widget.text(), widget.accessibleName())
                 for widget in self.walk_pages()
                 if widget.property('_a11yAutoName') and widget.text().strip()
                 and widget.accessibleName() != widget.text().strip()]
        self.assertEqual(stale, [], stale[:10])


if __name__ == '__main__':
    unittest.main()
