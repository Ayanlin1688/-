"""v3.8.11 基础设施断言：token / 共用视觉件 / 对称清单脚本。

沿用 spec-v3811-ux §5 的 ``UxAssertions`` 基座（unittest.TestCase + pytest 收集 +
PyQt5 offscreen）。**本文件只测基础设施**；页面级断言由各页面负责的工程师补在
各自测试里，避免并发冲突。

运行::

    QT_QPA_PLATFORM=offscreen py -3.12 -X utf8 -m pytest tests/test_v3811_ui_visual.py -q
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QEvent, Qt  # noqa: E402
from PyQt5.QtGui import QMouseEvent  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QFrame, QHBoxLayout, QPushButton  # noqa: E402

from tests.qt_scale_support import flush_layout, reset_interface_scaling  # noqa: E402
from ui import materials, palettes, tokens  # noqa: E402
from ui.components.ui_visual_common import (  # noqa: E402
    FocusSourceFilter, OverlayActionButton, apply_selected, make_badge,
)


# ---------------------------------------------------------------------------
# spec-v3811-ux §5 统一测试基座
# ---------------------------------------------------------------------------
class UxAssertions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        reset_interface_scaling(cls.app)

    def _window(self):
        from core.config_manager import ConfigManager
        from ui.main_window import MainWindow

        temp = tempfile.TemporaryDirectory(prefix='v3811-visual-')
        self.addCleanup(temp.cleanup)
        manager = ConfigManager(Path(temp.name) / 'config.json')
        manager.load_config()
        window = MainWindow(manager, network_time=False, model_sync=False)
        window.resize(1449, 876)
        window.show()
        QTest.qWait(120)
        flush_layout(self.app, window)
        self.addCleanup(window.close)
        return temp, window


EXPECTED_METRICS = {
    'CONTENT_INSET': 16, 'TITLE_ROW_H': 24, 'DROPZONE_HEADER_H': 24,
    'DROPZONE_H': 200, 'CONTROL_H': 32, 'TOOLBAR_H': 40, 'ROW_H': 56,
    'TABLE_ROW_H': 40, 'TABLE_CELL_LINE_H': 20, 'URL_BTN_W': 72,
    'COMBO_MIN_W': 140, 'COMBO_MIN_W_MODEL': 160,
    'COL_TYPE_MIN': 96, 'COL_PRODUCT_MIN': 120,
    'SELECT_BAR_W': 2, 'FOCUS_RING_W': 2, 'FOCUS_MOUSE_BORDER_W': 1,
    'OVERLAY_BTN': 24, 'OVERLAY_INSET': 4, 'OVERLAY_STRIP_H': 32,
    'BADGE_H': 20, 'BADGE_PAD_X': 8, 'BADGE_PAD_Y': 2, 'BADGE_GAP': 8,
    'BASELINE_TOL': 1, 'INSET_TOL': 2, 'ROW_CENTER_TOL': 1,
    'EMPTY_GAP': 12,
}

EXPECTED_COLORS = (
    'surface_selected', 'focus_keyboard', 'focus_neutral',
    'overlay_button_bg', 'overlay_button_bg_hover',
    'overlay_button_fg', 'overlay_button_fg_hover',
    'badge_success_bg', 'badge_success_fg',
    'badge_warning_bg', 'badge_warning_fg',
    'badge_error_bg', 'badge_error_fg',
)


class VisualTokenTests(UxAssertions):
    def test_metric_tokens_exist_and_scale(self):
        previous = tokens.interface_scale()
        try:
            tokens.set_interface_scale(1.0)
            for name, base in EXPECTED_METRICS.items():
                self.assertTrue(hasattr(tokens, name), name)
                self.assertEqual(getattr(tokens, name), base, name)
                self.assertIn(name, tokens._BASE_METRICS['METRICS'], name)
            self.assertEqual(tokens.RADIUS['badge'], 4)
            self.assertIn('badge', tokens._BASE_METRICS['RADIUS'])

            tokens.set_interface_scale(1.5)
            for name, base in EXPECTED_METRICS.items():
                scaled = tokens.px(base)
                self.assertEqual(tokens.METRICS[name], scaled, name)
                self.assertEqual(getattr(tokens, name), scaled, name)
            self.assertEqual(tokens.RADIUS['badge'], tokens.px(4))
        finally:
            tokens.set_interface_scale(previous)

    def test_palette_tokens_present_in_both_themes(self):
        for theme_id in ('dark', 'light'):
            theme = palettes.THEMES[theme_id]
            for name in EXPECTED_COLORS:
                self.assertIn(name, theme, '%s/%s' % (theme_id, name))
                value = theme[name]
                if isinstance(value, str):
                    self.assertTrue(value.startswith('#'), '%s/%s' % (theme_id, name))
                else:
                    self.assertEqual(len(value), 4, '%s/%s' % (theme_id, name))


class SharedVisualTests(UxAssertions):
    def test_make_badge_spec(self):
        palette = materials.palette()
        for kind in ('success', 'warning', 'error'):
            badge = make_badge(kind, kind)
            self.addCleanup(badge.deleteLater)
            self.assertEqual(badge.property('badgeKind'), kind)
            self.assertEqual(badge.text(), kind)
            self.assertEqual(badge.height(), tokens.METRICS['BADGE_H'])
            self.assertEqual(badge.font().pixelSize(), tokens.FONT['micro'])
            qss = badge.styleSheet()
            self.assertIn(materials.rgba(palette['badge_%s_bg' % kind]), qss)
            self.assertIn(palette['badge_%s_fg' % kind], qss)
            self.assertIn('%dpx' % tokens.RADIUS['badge'], qss)
            self.assertIn('%dpx %dpx' % (tokens.METRICS['BADGE_PAD_Y'],
                                        tokens.METRICS['BADGE_PAD_X']), qss)
        with self.assertRaises(ValueError):
            make_badge('unknown', 'x')

    def test_apply_selected_keeps_buttons_unchanged(self):
        card = QFrame()
        card.setObjectName('v3811TestCard')
        self.addCleanup(card.deleteLater)
        layout = QHBoxLayout(card)
        buttons = [QPushButton(label, card) for label in ('下载', '复制', '删除')]
        for button, name in zip(buttons, ('下载', '复制', '删除')):
            button.setObjectName(name)
            layout.addWidget(button)

        def snapshot():
            return [(b.objectName(), b.text(), b.isVisible(), b.isEnabled(),
                     b.geometry().getRect()) for b in buttons]

        before = snapshot()
        apply_selected(card, True)
        self.assertTrue(card.property('selected'))
        self.assertEqual(snapshot(), before)
        self.assertIn(materials.rgba(materials.palette()['surface_selected']),
                      card.styleSheet())
        apply_selected(card, False)
        self.assertFalse(card.property('selected'))
        self.assertEqual(snapshot(), before)

    def test_overlay_button_alpha_contract(self):
        button = OverlayActionButton(accessibleName='删除第 1 张图片')
        self.addCleanup(button.deleteLater)
        self.assertEqual(button.width(), tokens.METRICS['OVERLAY_BTN'])
        self.assertEqual(button.height(), tokens.METRICS['OVERLAY_BTN'])
        self.assertAlmostEqual(button.property('overlayAlpha'), 0.55)
        self.assertEqual(button.property('transitionMs'), tokens.MOTION['fast'])
        self.assertEqual(button.accessibleName(), '删除第 1 张图片')

        self.app.sendEvent(button, QEvent(QEvent.Enter))
        self.assertAlmostEqual(button.property('overlayAlpha'), 1.0)
        self.app.sendEvent(button, QEvent(QEvent.Leave))
        self.assertAlmostEqual(button.property('overlayAlpha'), 0.55)

    def test_focus_source_filter_contract(self):
        focus_filter = FocusSourceFilter(self.app)
        self.addCleanup(focus_filter.uninstall)
        widget = QPushButton('焦点探针')
        widget.setFocusPolicy(Qt.StrongFocus)
        widget.show()
        self.addCleanup(widget.deleteLater)

        # 键盘来源：无鼠标按下上下文的 FocusIn。
        self.app.sendEvent(widget, QEvent(QEvent.FocusIn))
        self.assertEqual(widget.property('focusSource'), 'keyboard')
        self.assertIn('%dpx solid' % tokens.METRICS['FOCUS_RING_W'],
                      widget.styleSheet())

        # 鼠标来源：同一个事件循环内 MouseButtonPress 后的 FocusIn。
        press = QMouseEvent(QEvent.MouseButtonPress, widget.rect().center(),
                            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        self.app.sendEvent(widget, press)
        self.app.sendEvent(widget, QEvent(QEvent.FocusIn))
        self.assertEqual(widget.property('focusSource'), 'mouse')
        qss = widget.styleSheet()
        self.assertIn('%dpx solid' % tokens.METRICS['FOCUS_MOUSE_BORDER_W'], qss)
        self.assertNotIn(materials.palette()['focus_keyboard'], qss)


class SymmetryScriptTests(UxAssertions):
    def test_run_checks_returns_five_lists(self):
        from scripts.ui_symmetry_check import CHECKS, format_report, run_checks

        _temp, window = self._window()
        result = run_checks(self.app, window)
        self.assertIsInstance(result, dict)
        for key, _title in CHECKS:
            self.assertIn(key, result)
            self.assertIsInstance(result[key], list)
        self.assertIn('totals', result)
        self.assertEqual(result['totals']['all'],
                         sum(result['totals'][key] for key, _ in CHECKS))
        self.assertEqual(len(result['pages']), 8)
        report = format_report(result)
        self.assertIn('总计', report)
        for _key, title in CHECKS:
            self.assertIn(title, report)


if __name__ == '__main__':
    unittest.main()
