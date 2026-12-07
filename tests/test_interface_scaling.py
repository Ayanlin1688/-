"""Extra interface zoom: no double DPI, cumulative growth or stale layouts."""
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5 import sip
from PyQt5.QtCore import QCoreApplication, QEvent, QObject, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from core.config_manager import ConfigManager, DEFAULT_CONFIG
from ui import tokens
from ui.shell.tokens import SHELL_WIDTH
from ui.scaling import (AUTO_MAX_TOTAL, SCALE_CHOICES, apply_interface_scale, auto_window_scale,
                        interface_factors)
from tests.qt_scale_support import flush_layout, reset_interface_scaling


class FakeScreen(QObject):
    logicalDotsPerInchChanged = pyqtSignal(float)

    def __init__(self, dpi=96, width=1920, height=1080, available_height=1040):
        super().__init__()
        self.dpi = dpi
        self.screen_size = QSize(width, height)
        self.available = QRect(0, 0, width, available_height)

    def name(self):
        return 'interface-scale-fixture'

    def logicalDotsPerInch(self):
        return self.dpi

    def size(self):
        return self.screen_size

    def availableGeometry(self):
        return self.available


class InterfaceFactorsTests(unittest.TestCase):
    def test_auto_window_scale_fits_the_design_size_and_keeps_the_screen_cap(self):
        # 段40收尾：窗口宽度推导的倍率不低于所选倍率（下限 1.0），窄窗不再整体缩小。
        # 未来自动缩放段将改为 width/1920 并加最小可读倍率（如 0.85）。
        for width, height in ((800, 560), (1000, 700), (1024, 768), (1366, 768), (1400, 900), (1920, 1080), (2200, 1440)):
            with self.subTest(size=(width, height)):
                self.assertEqual(auto_window_scale(width, height, 1.4), 1.4)
                self.assertEqual(auto_window_scale(width, height, 1.0), 1.0)
                self.assertGreaterEqual(auto_window_scale(width, height, 1.0), 1.0)
        self.assertEqual(auto_window_scale(3200, 1440, 1.4), 1.4)
    def test_auto_window_scale_has_a_floor_and_safe_invalid_fallback(self):
        # 段40收尾：窗口宽度推导的倍率不低于所选倍率（下限 1.0），窄窗不再整体缩小。
        # 未来自动缩放段将改为 width/1920 并加最小可读倍率（如 0.85）。
        self.assertEqual(auto_window_scale(800, 560, 1.0), 1.0)
        self.assertEqual(auto_window_scale(100, 560, 1.0), 1.0)
        for values in ((0, 560, 1), (800, 0, 1), (800, 560, float('nan')), ('invalid', 560, 1)):
            with self.subTest(values=values):
                self.assertEqual(auto_window_scale(*values), 1.0)
    def test_window_scale_preserves_design_width_at_every_supported_setting_and_height(self):
        # 段40收尾：窗口宽度推导的倍率不低于所选倍率（下限 1.0），窄窗不再整体缩小。
        # 未来自动缩放段将改为 width/1920 并加最小可读倍率（如 0.85）。
        for setting in SCALE_CHOICES:
            cap = interface_factors(FakeScreen(), setting)['z']
            for width in (800, 1024, 1366, 1920):
                for height in (560, 700, 768, 1080):
                    with self.subTest(setting=setting, size=(width, height)):
                        scale = auto_window_scale(width, height, cap)
                        self.assertAlmostEqual(scale, cap)
                        self.assertGreaterEqual(scale, min(1.0, cap))
    def test_tokens_accept_the_shared_minimum_window_scale(self):
        try:
            scale = auto_window_scale(800, 560)
            tokens.set_interface_scale(scale)
            self.assertEqual(tokens.interface_scale(), scale)
            self.assertEqual(scale, 1.0)
            self.assertAlmostEqual(tokens.logical_width(800), 800)
        finally:
            tokens.set_interface_scale(1.0)
    def test_logical_width_keeps_breakpoints_in_the_design_coordinate_system(self):
        try:
            tokens.set_interface_scale(0.8)
            self.assertAlmostEqual(tokens.logical_width(1024), 1280)
            tokens.set_interface_scale(1.5)
            self.assertAlmostEqual(tokens.logical_width(1500), 1000)
            tokens.set_interface_scale(1.0)
            self.assertEqual(tokens.logical_width(1024), 1024)
        finally:
            tokens.set_interface_scale(1.0)

    def test_auto_1080p_96dpi_is_identity(self):
        factors = interface_factors(FakeScreen())
        self.assertEqual(factors['z'], 1)
        self.assertEqual(factors['total'], 1)

    def test_auto_unscaled_4k_is_damped_resolution_compensation(self):
        factors = interface_factors(FakeScreen(96, 3840, 2160, 2080))
        self.assertAlmostEqual(factors['z'], math.sqrt(2))
        self.assertAlmostEqual(factors['total'], math.sqrt(2))
        self.assertLessEqual(factors['total'], AUTO_MAX_TOTAL)

    def test_auto_1440p_100_percent_is_converged_not_oversized(self):
        factors = interface_factors(FakeScreen(96, 2560, 1440, 1400))
        self.assertAlmostEqual(factors['z'], math.sqrt(4 / 3))
        self.assertGreater(factors['z'], 1.0)
        self.assertLessEqual(factors['total'], 1.33)

    def test_auto_4k_200_percent_is_not_scaled_twice(self):
        factors = interface_factors(FakeScreen(192, 1920, 1080))
        self.assertEqual(factors['z'], 1)
        self.assertEqual(factors['total'], 2)

    def test_auto_4k_150_percent_is_damped_below_total_cap(self):
        factors = interface_factors(FakeScreen(144, 2560, 1440))
        self.assertAlmostEqual(factors['total'], 1.5 * math.sqrt(4 / 3))
        self.assertLessEqual(factors['total'], AUTO_MAX_TOTAL)
        self.assertGreater(factors['total'], 1.5)

    def test_auto_total_scale_never_exceeds_cap(self):
        for dpi, width, height in ((96, 5120, 2880), (120, 3840, 2160), (144, 3840, 2160),
                                   (168, 3840, 2160)):
            with self.subTest(dpi=dpi, height=height):
                factors = interface_factors(FakeScreen(dpi, width, height))
                self.assertLessEqual(factors['total'], AUTO_MAX_TOTAL + 1e-9)

    def test_dpi_125_150_175_are_continuous_and_monotonic(self):
        physical = ((3840, 2160), (2560, 1440), (1920, 1080))
        for width, height in physical:
            with self.subTest(physical=f'{width}x{height}'):
                totals = []
                for percent in (100, 125, 150, 175):
                    dpi = 96.0 * percent / 100.0
                    logical_width = round(width * 96.0 / dpi)
                    logical_height = round(height * 96.0 / dpi)
                    factors = interface_factors(FakeScreen(dpi, logical_width, logical_height))
                    self.assertAlmostEqual(factors['total'], factors['dpi'] * factors['z'])
                    totals.append(factors['total'])
                for previous, current in zip(totals, totals[1:]):
                    self.assertGreaterEqual(current, previous, totals)
                    self.assertLessEqual(current - previous, 0.3, totals)
        # 1080p 100% 是重置基准，任何位置切回都必须回到 1.0。
        self.assertEqual(interface_factors(FakeScreen(96, 1920, 1080))['z'], 1.0)
        self.assertEqual(interface_factors(FakeScreen(96, 1920, 1080))['total'], 1.0)

    def test_manual_choices_are_extra_scale(self):
        for choice in SCALE_CHOICES[1:]:
            with self.subTest(choice=choice):
                factors = interface_factors(FakeScreen(192), choice)
                self.assertAlmostEqual(factors['z'], float(choice))
                self.assertAlmostEqual(factors['total'], 2 * float(choice))

    def test_auto_uses_logical_screen_height_not_work_area(self):
        screen = FakeScreen(96, 3840, 2160, 800)
        screen.available = QRect(-3840, 40, 3800, 800)
        self.assertAlmostEqual(interface_factors(screen)['z'], math.sqrt(2))

    def test_auto_clamps_small_large_and_extreme_dpi(self):
        expected_values = ((96, 720, 1), (96, 8640, AUTO_MAX_TOTAL), (48, 2160, 2), (288, 720, 1))
        for dpi, height, expected in expected_values:
            with self.subTest(dpi=dpi, height=height):
                self.assertAlmostEqual(interface_factors(FakeScreen(dpi, 3840, height))['z'], expected)

    def test_invalid_settings_and_dpi_have_safe_fallback(self):
        for dpi in (0, -1, float('nan'), float('inf')):
            with self.subTest(dpi=dpi):
                self.assertEqual(interface_factors(FakeScreen(dpi))['z'], 1)
        for choice in (None, '', 'invalid', 'nan', 'inf'):
            with self.subTest(choice=choice):
                self.assertAlmostEqual(interface_factors(FakeScreen(96, 3840, 2160), choice)['z'],
                                       math.sqrt(2))

    def test_manual_out_of_range_values_are_clamped(self):
        self.assertEqual(interface_factors(FakeScreen(), '-2')['z'], 1)
        self.assertEqual(interface_factors(FakeScreen(), '10')['z'], 1.75)

    def test_manual_175_percent_is_available_without_changing_auto(self):
        self.assertIn('1.75', SCALE_CHOICES)
        self.assertEqual(interface_factors(FakeScreen(), '1.75')['z'], 1.75)
        self.assertAlmostEqual(interface_factors(FakeScreen(96, 3840, 2160))['z'], math.sqrt(2))


class InterfaceApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        apply_interface_scale(self.app, FakeScreen(), '1.0')
        QTest.qWait(10)
        self.base_font = QFont(self.app.font())
        self.root = QWidget()
        self.layout = QVBoxLayout(self.root)
        self.layout.setContentsMargins(12, 8, 12, 8)
        self.layout.setSpacing(10)
        self.layout.addSpacing(20)
        self.button = QPushButton('scale fixture')
        self.button.setFixedHeight(40)
        self.button.setIconSize(QSize(20, 20))
        self.button.setStyleSheet('QPushButton {border-radius:8px; padding:4px 12px;}')
        self.caption = QLabel('explicit font')
        font = QFont(self.caption.font())
        font.setPixelSize(12)
        self.caption.setFont(font)
        self.layout.addWidget(self.button)
        self.layout.addWidget(self.caption)
        self.root.show()
        QTest.qWait(20)

    def tearDown(self):
        apply_interface_scale(self.app, FakeScreen(), '1.0')
        self.root.close()
        self.root.deleteLater()
        QTest.qWait(20)

    def test_application_font_is_scaled_in_points(self):
        apply_interface_scale(self.app, FakeScreen(192), '1.6')
        self.assertAlmostEqual(self.app.font().pointSizeF(), self.base_font.pointSizeF() * 1.6)

    def test_visible_windows_remain_frozen_until_scale_hook_and_layout_commit(self):
        observed = []
        self.root.on_interface_scale_committed = lambda old, new: observed.append(
            (old, new, self.root.updatesEnabled()))
        apply_interface_scale(self.app, FakeScreen(), '1.25')
        self.assertEqual(observed, [(1.0, 1.25, False)])
        self.assertTrue(self.root.updatesEnabled())

    def test_window_updates_are_restored_if_widget_refresh_raises(self):
        scaler = self.app._interface_scaler
        with patch.object(scaler, '_refresh_widget', side_effect=RuntimeError('fixture')):
            with self.assertRaisesRegex(RuntimeError, 'fixture'):
                scaler.apply(1.25)
        self.assertTrue(self.root.updatesEnabled())
        self.assertFalse(scaler.applying)

    def test_window_updates_are_restored_if_commit_hook_raises(self):
        self.root.on_interface_scale_committed = lambda *_args: (_ for _ in ()).throw(RuntimeError('hook'))
        with self.assertRaisesRegex(RuntimeError, 'hook'):
            apply_interface_scale(self.app, FakeScreen(), '1.25')
        self.assertTrue(self.root.updatesEnabled())
        del self.root.on_interface_scale_committed

    def test_style_tokens_layout_controls_and_icons_scale_together(self):
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        self.assertIn('border-radius:12.8px', self.button.styleSheet())
        self.assertIn('padding:6.4px 19.2px', self.button.styleSheet())
        self.assertEqual(self.button.height(), 64)
        self.assertEqual(self.button.iconSize(), QSize(32, 32))
        self.assertEqual(self.caption.font().pixelSize(), 19)
        self.assertEqual(self.layout.contentsMargins().left(), 19)
        self.assertEqual(self.layout.spacing(), 16)
        self.assertEqual(self.layout.itemAt(0).sizeHint().height(), 32)
        self.assertEqual(tokens.RADIUS['container'], 19)
        self.assertEqual(tokens.NAV_EXPAND_WIDTH, 384)

    def test_first_apply_captures_layout_before_polish_at_its_construction_scale(self):
        fresh = QWidget()
        self.addCleanup(fresh.deleteLater)
        self.addCleanup(fresh.close)
        layout = QVBoxLayout(fresh)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(12)
        layout.addSpacing(20)
        self.assertFalse(fresh.testAttribute(Qt.WA_WState_Polished))
        self.assertNotIn(layout, self.app._interface_scaler.layouts)

        apply_interface_scale(self.app, FakeScreen(), extra_scale=5 / 6)
        margins = layout.contentsMargins()
        self.assertEqual((margins.left(), margins.top(), margins.right(), margins.bottom()),
                         (10, 7, 10, 7))
        self.assertEqual(layout.spacing(), 10)
        self.assertEqual(layout.itemAt(0).sizeHint().height(), 17)

        apply_interface_scale(self.app, FakeScreen(), '1.0')
        margins = layout.contentsMargins()
        self.assertEqual((margins.left(), margins.top(), margins.right(), margins.bottom()),
                         (12, 8, 12, 8))
        self.assertEqual(layout.spacing(), 12)
        self.assertEqual(layout.itemAt(0).sizeHint().height(), 20)

    def test_unpolished_dynamic_layout_uses_current_px_before_scale_switch(self):
        apply_interface_scale(self.app, FakeScreen(), '1.25')
        fresh = QWidget()
        self.addCleanup(fresh.deleteLater)
        self.addCleanup(fresh.close)
        layout = QVBoxLayout(fresh)
        layout.setContentsMargins(tokens.px(12), tokens.px(8), tokens.px(12), tokens.px(8))
        layout.setSpacing(tokens.px(12))
        layout.addSpacing(tokens.px(20))
        self.layout.insertSpacing(0, tokens.px(12))
        self.assertFalse(fresh.testAttribute(Qt.WA_WState_Polished))
        self.assertNotIn(layout, self.app._interface_scaler.layouts)

        apply_interface_scale(self.app, FakeScreen(), extra_scale=5 / 6)
        margins = layout.contentsMargins()
        self.assertEqual((margins.left(), margins.top(), margins.right(), margins.bottom()),
                         (10, 7, 10, 7))
        self.assertEqual(layout.spacing(), 10)
        self.assertEqual(layout.itemAt(0).sizeHint().height(), 17)
        self.assertEqual(self.layout.itemAt(0).sizeHint().height(), 10)

        apply_interface_scale(self.app, FakeScreen(), '1.0')
        self.assertEqual(layout.spacing(), 12)
        self.assertEqual(layout.contentsMargins().left(), 12)
        self.assertEqual(layout.itemAt(0).sizeHint().height(), 20)
        self.assertEqual(self.layout.itemAt(0).sizeHint().height(), 12)

    def test_repeated_scale_and_round_trip_preserve_baselines(self):
        for choice in ('1.6', '1.6', '1.25', '1.6', '1.0'):
            apply_interface_scale(self.app, FakeScreen(), choice)
            QTest.qWait(20)
        self.assertEqual(self.button.height(), 40)
        self.assertEqual(self.button.iconSize(), QSize(20, 20))
        self.assertEqual(self.caption.font().pixelSize(), 12)
        self.assertIn('border-radius:8px', self.button.styleSheet())
        self.assertEqual(self.layout.contentsMargins().left(), 12)
        self.assertEqual(self.layout.itemAt(0).sizeHint().height(), 20)
        self.assertAlmostEqual(self.app.font().pointSizeF(), self.base_font.pointSizeF())

    def test_auto_mode_reset_to_1080p_restores_unscaled_baseline(self):
        factors = apply_interface_scale(self.app, FakeScreen(96, 3840, 2160), 'auto')
        self.assertAlmostEqual(factors['z'], math.sqrt(2))
        QTest.qWait(20)
        factors = apply_interface_scale(self.app, FakeScreen(), 'auto')
        self.assertEqual(factors['z'], 1)
        self.assertEqual(tokens.interface_scale(), 1.0)
        self.assertEqual(self.button.height(), 40)
        self.assertEqual(self.caption.font().pixelSize(), 12)
        self.assertIn('border-radius:8px', self.button.styleSheet())
        self.assertAlmostEqual(self.app.font().pointSizeF(), self.base_font.pointSizeF())

    def test_new_controls_inherit_zoom_and_do_not_accumulate(self):
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        child = QPushButton('late control', self.root)
        child.setFixedHeight(30)
        child.setStyleSheet('QPushButton {font-size:13px; border-radius:8px;}')
        self.layout.addWidget(child)
        child.show()
        QTest.qWait(40)
        self.assertEqual(child.height(), 48)
        self.assertIn('font-size:20.8px', child.styleSheet())
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        QTest.qWait(20)
        self.assertIn('font-size:20.8px', child.styleSheet())
        apply_interface_scale(self.app, FakeScreen(), '1.0')
        QTest.qWait(20)
        self.assertEqual(child.height(), 30)
        self.assertEqual(child.font().pixelSize(), 13)

    def test_new_combo_popup_keeps_its_anchor_width_and_item_hit_regions(self):
        from qfluentwidgets import ComboBox
        combo = ComboBox(self.root)
        combo.addItems(['保持待确认', '未创建', '已创建', '填写任务 ID', '作废记录'])
        combo.setFixedWidth(340)
        self.layout.addWidget(combo)
        self.root.resize(600, 500)
        self.root.move(30, 30)
        for scale in (0.57, 0.57, 1.75):
            with self.subTest(scale=scale):
                apply_interface_scale(self.app, FakeScreen(), extra_scale=scale)
                QTest.qWait(30)
                QTest.mouseClick(combo, Qt.LeftButton)
                menu = combo.dropMenu
                self.assertIsNotNone(menu)
                QTest.qWait(300)
                self.assertGreaterEqual(menu.view.width(), combo.width())
                viewport = menu.view.viewport()
                for index in range(combo.count()):
                    item_rect = menu.view.visualRect(menu.view.model().index(index, 0))
                    point = viewport.mapTo(menu, item_rect.center())
                    self.assertTrue(menu.mask().contains(point), (index, menu.mask(), point))
                    self.assertIs(menu.childAt(point), viewport)
                QTest.mouseClick(viewport, Qt.LeftButton, pos=item_rect.center())
                QTest.qWait(30)
                self.assertEqual(combo.currentIndex(), combo.count() - 1)
                self.assertIsNone(combo.dropMenu)

    def test_theme_style_reset_uses_original_px_and_colors(self):
        from ui.theme import _theme_rules
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        self.button.setStyleSheet(_theme_rules('input'))
        QTest.qWait(30)
        self.assertEqual(self.button.styleSheet(), tokens.scale_stylesheet(_theme_rules('input')))
        for choice in ('1.25', '1.0'):
            apply_interface_scale(self.app, FakeScreen(), choice)
        self.assertEqual(self.button.styleSheet(), _theme_rules('input'))

    def test_fluent_image_and_card_radii_keep_their_own_baselines(self):
        from qfluentwidgets import CardWidget, ImageLabel
        card = CardWidget(self.root)
        card.setBorderRadius(12)
        image = ImageLabel(self.root)
        image.setBorderRadius(6, 8, 4, 2)
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        self.assertEqual(card.getBorderRadius(), 19)
        self.assertEqual((image._topLeftRadius, image._topRightRadius, image._bottomLeftRadius, image._bottomRightRadius),
                         (10, 13, 6, 3))
        apply_interface_scale(self.app, FakeScreen(), '1.0')
        self.assertEqual(card.getBorderRadius(), 12)
        self.assertEqual(image._topLeftRadius, 6)

    def test_stylesheet_scaling_preserves_non_px_values(self):
        self.assertEqual(tokens.scale_stylesheet('color:rgba(1,2,3,0.5); margin:-2px; font:10pt; width:50%;', 1.5),
                         'color:rgba(1,2,3,0.5); margin:-3px; font:10pt; width:50%;')

    def test_refresh_settles_without_repolishing_unchanged_widgets(self):
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        QTest.qWait(50)
        scaler = self.app._interface_scaler
        with patch.object(self.button, 'setStyleSheet', wraps=self.button.setStyleSheet) as restyle:
            for _ in range(3):
                scaler.pending.add(self.button)
                scaler._refresh_pending()
                QTest.qWait(20)
            restyle.assert_not_called()
        self.assertFalse(scaler.timer.isActive())
        self.assertEqual(self.caption.font().pixelSize(), 19)

    def test_closed_window_is_not_restyled_but_reopening_applies_current_zoom(self):
        self.root.close()
        with patch.object(self.button, 'setStyleSheet', wraps=self.button.setStyleSheet) as restyle:
            apply_interface_scale(self.app, FakeScreen(), '1.6')
            restyle.assert_not_called()
        self.root.show()
        QTest.qWait(40)
        self.assertEqual(self.button.height(), 64)
        self.assertIn('border-radius:12.8px', self.button.styleSheet())

    def test_replaced_spacer_does_not_modify_new_layout_item(self):
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        old = self.layout.takeAt(0)
        self.layout.insertSpacing(0, tokens.px(5))
        apply_interface_scale(self.app, FakeScreen(), '1.0')
        self.assertEqual(self.layout.itemAt(0).sizeHint().height(), 5)
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        self.assertEqual(self.layout.itemAt(0).sizeHint().height(), 8)
        del old

    def test_font_format_change_never_rebases_an_already_scaled_size(self):
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        scaler = self.app._interface_scaler
        font = self.caption.font()
        font.setBold(True)
        self.caption.setFont(font)
        QTest.qWait(30)
        self.assertEqual(scaler.widgets[self.caption]['font'].pixelSize(), 12)
        self.assertEqual(self.caption.font().pixelSize(), 19)
        font = self.caption.font()
        font.setPixelSize(12)
        self.caption.setFont(font)
        scaler._refresh_pending()
        self.assertEqual(self.caption.font().pixelSize(), 19)
        self.assertEqual(scaler.widgets[self.caption]['font'].pixelSize(), 12)
        font = self.caption.font()
        font.setPixelSize(12)
        self.caption.setFont(font)
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        self.assertEqual(self.caption.font().pixelSize(), 19)
        self.assertFalse(scaler.pending)
        self.assertFalse(scaler.timer.isActive())
        for choice in ('1.25', '1.6', '1.0'):
            apply_interface_scale(self.app, FakeScreen(), choice)
        self.assertEqual(self.caption.font().pixelSize(), 12)
        self.assertTrue(self.caption.font().bold())

    def test_deferred_own_style_and_font_events_do_not_restart_refresh(self):
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        scaler = self.app._interface_scaler
        scaler._refresh_pending()
        for kind in (QEvent.StyleChange, QEvent.FontChange, QEvent.Polish, QEvent.Show):
            QCoreApplication.postEvent(self.button, QEvent(kind))
        QCoreApplication.sendPostedEvents(self.button)
        self.assertNotIn(self.button, scaler.pending)
        self.assertFalse(scaler.timer.isActive())

    def test_unrelated_events_do_not_traverse_native_widget_ownership(self):
        scaler = self.app._interface_scaler
        with patch.object(self.button, 'window', side_effect=AssertionError('unrelated event')):
            self.assertFalse(scaler.eventFilter(self.button, QEvent(QEvent.MouseMove)))

    def test_replayed_scaled_stylesheet_uses_its_original_source(self):
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        old_style = self.button.styleSheet()
        apply_interface_scale(self.app, FakeScreen(), '1.25')
        self.button.setStyleSheet(old_style)
        self.app._interface_scaler._refresh_pending()
        self.assertIn('border-radius:10px', self.button.styleSheet())
        apply_interface_scale(self.app, FakeScreen(), '1.0')
        self.assertIn('border-radius:8px', self.button.styleSheet())

    def test_late_control_derived_from_app_font_keeps_original_point_size(self):
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        child = QLabel('late inherited font', self.root)
        font = child.font()
        font.setBold(True)
        child.setFont(font)
        self.layout.addWidget(child)
        child.show()
        self.app._interface_scaler._refresh_pending()
        self.assertAlmostEqual(child.font().pointSizeF(), self.base_font.pointSizeF() * 1.6)
        apply_interface_scale(self.app, FakeScreen(), '1.0')
        self.assertAlmostEqual(child.font().pointSizeF(), self.base_font.pointSizeF())
        self.assertTrue(child.font().bold())

    def test_explicit_flush_stops_timer_and_visits_each_widget_at_most_once(self):
        scaler = self.app._interface_scaler
        for _iteration in range(100):
            scaler.pending.add(self.button)
        scaler.timer.start(0)
        with patch.object(scaler, '_refresh_widget', wraps=scaler._refresh_widget) as refresh:
            scaler._refresh_pending()
        self.assertEqual([call.args[0] for call in refresh.call_args_list], [self.button])
        self.assertFalse(scaler.pending)
        self.assertFalse(scaler.timer.isActive())

    def test_dispose_removes_filter_pending_timer_and_global_scale(self):
        apply_interface_scale(self.app, FakeScreen(), '1.6')
        scaler = self.app._interface_scaler
        scaler.pending.add(self.button)
        scaler.timer.start(0)
        scaler.dispose()
        scaler.dispose()
        self.assertFalse(scaler.timer.isActive())
        self.assertFalse(scaler.pending)
        self.assertFalse(hasattr(self.app, '_interface_scaler'))
        self.assertEqual(tokens.interface_scale(), 1.0)
        self.assertEqual(self.app.font(), self.base_font)
        QCoreApplication.sendEvent(self.button, QEvent(QEvent.FontChange))
        self.assertFalse(scaler.pending)
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertTrue(sip.isdeleted(scaler))

    def test_recreated_scaler_does_not_capture_a_scaled_application_font(self):
        for choice in ('1.6', '1.25', '1.6'):
            apply_interface_scale(self.app, FakeScreen(), choice)
            self.assertAlmostEqual(self.app.font().pointSizeF(), self.base_font.pointSizeF() * float(choice))
            reset_interface_scaling(self.app)
            self.assertEqual(self.app.font(), self.base_font)
            self.assertEqual(self.caption.font().pixelSize(), 12)


class InterfaceWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        from ui.main_window import MainWindow
        apply_interface_scale(self.app, FakeScreen(), '1.0')
        if sys.platform == 'win32':
            native = patch('qframelesswindow.windows.win32gui.SetWindowPos')
            native.start()
            self.addCleanup(native.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / 'config.json'
        self.manager = ConfigManager(self.path)
        self.window = MainWindow(self.manager, network_time=False)
        self.window.show()
        QTest.qWait(100)
        self.window._on_screen_changed(FakeScreen())

    def tearDown(self):
        self.manager.config['appearance']['ui_scale'] = '1.0'
        apply_interface_scale(self.app, FakeScreen(), '1.0')
        self.window.close()
        self.window.deleteLater()
        QTest.qWait(40)
        self.temporary.cleanup()

    def test_settings_choices_persist_and_apply_immediately(self):
        page = self.window.settings_page
        self.assertEqual(DEFAULT_CONFIG['appearance']['ui_scale'], 'auto')
        self.assertEqual([page.ui_scale.itemData(index) for index in range(page.ui_scale.count())], list(SCALE_CHOICES))
        page.ui_scale.setCurrentIndex(SCALE_CHOICES.index('1.25'))
        self.assertEqual(self.window._interface_factors['z'], 1.25)
        self.assertIn('125%', page.ui_scale_status.text())
        self.assertEqual(ConfigManager(self.path).load_config()['appearance']['ui_scale'], '1.25')
        self.assertEqual(self.window._shell_sidebar.width_hint(),
                         tokens.px(SHELL_WIDTH['collapsed']))

    def test_api_key_edit_resets_ecommerce_model_test_status(self):
        ecommerce = self.window.ecommerce_page
        ecommerce.analysis_status_dot.set_color('#67c23a')
        ecommerce.analysis_status_dot.setToolTip('模型测试通过：文本调用成功')
        self.window.settings_page.api_key.setText('offline-fixture-key')
        self.assertEqual(ecommerce.analysis_status_dot._color.name(), '#92929b')
        self.assertEqual(ecommerce.analysis_status_dot.toolTip(), '未测试')

    def test_screen_switch_and_dpi_signal_recompute_without_restart(self):
        screen = FakeScreen(96, 3840, 2160)
        self.window._on_screen_changed(screen)
        self.assertAlmostEqual(self.window._interface_factors['z'], math.sqrt(2))
        screen.dpi = 144
        screen.screen_size = QSize(2560, 1440)
        screen.logicalDotsPerInchChanged.emit(144)
        self.assertAlmostEqual(self.window._interface_factors['z'], math.sqrt(4 / 3))
        self.assertAlmostEqual(self.window._interface_factors['total'], 1.5 * math.sqrt(4 / 3))
        self.assertIn('150%', self.window.settings_page.ui_scale_status.text())
        # 切回 1080p / 100% 必须恢复到 1.0（重置基准）。
        self.window._on_screen_changed(FakeScreen())
        self.assertEqual(self.window._interface_factors['z'], 1)
        self.assertEqual(self.window._interface_factors['total'], 1)
        self.assertEqual(tokens.interface_scale(), 1.0)

    def test_manual_mode_keeps_its_cap_and_window_fit_when_screen_changes(self):
        self.manager.config['appearance']['ui_scale'] = '1.3'
        self.window._on_screen_changed(FakeScreen(192))
        self.assertEqual(self.window._interface_factors['z'], 1.3)
        self.assertIn('260%', self.window.settings_page.ui_scale_status.text())
        self.assertEqual(self.manager.config['appearance']['ui_scale'], '1.3')
    def test_auto_mode_scales_to_window_after_a_debounced_resize_without_resizing_window(self):
        self.manager.config['appearance']['ui_scale'] = 'auto'
        self.window.resize(1100, 780)
        self.window.resize(1024, 768)
        QTest.qWait(180)
        self.assertAlmostEqual(self.window._interface_factors['z'], 1.0)
        self.assertAlmostEqual(tokens.interface_scale(), 1.0)
        self.assertEqual(self.window.width(), 1024)
    def test_manual_scale_adapts_to_window_width_and_keeps_the_selected_cap(self):
        self.manager.config['appearance']['ui_scale'] = '1.25'
        self.window._apply_interface_scale()
        self.window.resize(1024, 768)
        QTest.qWait(180)
        self.assertEqual(self.window._interface_factors['z'], 1.25)
        self.assertEqual(tokens.interface_scale(), 1.25)
        self.assertEqual(self.window.width(), 1024)
        self.assertEqual(self.manager.config['appearance']['ui_scale'], '1.25')
        self.window.resize(2600, 900)
        QTest.qWait(180)
        self.assertEqual(self.window._interface_factors['z'], 1.25)
        self.assertEqual(self.window.width(), 2600)
    def test_auto_scale_waits_until_interactive_resize_finishes(self):
        self.manager.config['appearance']['ui_scale'] = 'auto'
        stable_scale = self.window._interface_factors['z']
        with patch.object(self.window, '_prepare_drag_background'):
            self.window._interactive_move_resize(True)
            self.window.resize(1024, 768)
            self.assertTrue(self.app.property('interactiveWindowResize'))
            self.assertFalse(self.window._auto_scale_resize.isActive())
            self.assertEqual(self.window._interface_factors['z'], stable_scale)
            self.window._interactive_move_resize(False)
        self.assertFalse(self.app.property('interactiveWindowResize'))
        self.assertFalse(self.window._auto_scale_resize.isActive())
        self.assertAlmostEqual(self.window._interface_factors['z'], 1.0)
        with patch.object(self.window, '_apply_interface_scale') as apply_scale:
            QTest.qWait(180)
            apply_scale.assert_not_called()
    def test_manual_scale_waits_until_interactive_resize_finishes(self):
        self.manager.config['appearance']['ui_scale'] = '1.75'
        self.window._apply_interface_scale()
        stable_scale = self.window._interface_factors['z']
        with patch.object(self.window, '_prepare_drag_background'):
            self.window._interactive_move_resize(True)
            self.window.resize(1024, 700)
            self.window._apply_interface_scale()
            self.assertFalse(self.window._auto_scale_resize.isActive())
            self.assertEqual(self.window._interface_factors['z'], stable_scale)
            self.window._interactive_move_resize(False)
        QTest.qWait(180)
        self.assertAlmostEqual(self.window._interface_factors['z'], 1.75)
    def test_window_scale_keeps_the_desktop_structure_at_every_supported_size(self):
        from PyQt5.QtWidgets import QBoxLayout

        # 段40收尾：窗口宽度推导的倍率不低于所选倍率（下限 1.0），窄窗不再整体缩小。
        # 未来自动缩放段将改为 width/1920 并加最小可读倍率（如 0.85）。
        pages = (
            self.window.image_generation_page,
            self.window.video_creation_page,
            self.window.replica_page,
            self.window.ecommerce_page,
            self.window.history_page,
            self.window.workspace_page,
            self.window.settings_page,
        )
        caps = {'auto': 1.0, '1.0': 1.0, '1.5': 1.5, '1.75': 1.75}
        for choice, cap in caps.items():
            self.manager.config['appearance']['ui_scale'] = choice
            self.window._apply_interface_scale()
            for size in ((1920, 1080), (1366, 768), (1024, 700), (1000, 700), (800, 560)):
                self.window.resize(*size)
                QTest.qWait(180)
                flush_layout(self.app, self.window)
                self.assertAlmostEqual(self.window._interface_factors['z'], cap)
                narrow = size[0] <= 1024
                for page in pages:
                    with self.subTest(choice=choice, size=size, page=page.objectName()):
                        self.window.switchTo(page)
                        if page is self.window.ecommerce_page:
                            page.show_single_creation()
                        flush_layout(self.app, self.window)
                        body_scroll = getattr(page, 'body_scroll', None)
                        if isinstance(body_scroll, QScrollArea):
                            self.assertEqual(body_scroll.horizontalScrollBar().maximum(), 0)
                            self.assertLessEqual(body_scroll.widget().width(), body_scroll.viewport().width())
                        if cap != 1.0 or not (narrow or size[0] == 1920):
                            continue
                        expected = QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight
                        if page is self.window.image_generation_page:
                            self.assertEqual(page.body_layout.direction(), expected)
                        elif page is self.window.video_creation_page:
                            self.assertEqual(page.body_layout.direction(), expected)
                        elif page is self.window.replica_page:
                            self.assertEqual(page.editor_columns.direction(), expected)

                ecommerce = self.window.ecommerce_page
                self.assertEqual(ecommerce.single_columns_scroll.horizontalScrollBar().maximum(), 0)
                self.assertLessEqual(ecommerce.single_columns_host.width(),
                                     ecommerce.single_columns_scroll.viewport().width())
    def test_replica_history_navigation_refreshes_records_before_showing_history(self):
        project = self.window.replica_page.repository.create(
            title='历史跳转测试', prompt='保留商品特征', model='wan-3-480', status='failed')
        identity = 'replica:' + project['id']
        self.assertFalse(any(record.get('local_id') == identity
                             for record in self.window.history_page._all_records))

        def check_destination(page):
            self.assertIs(page, self.window.history_page)
            self.assertTrue(any(record.get('local_id') == identity
                                for record in page._all_records))

        with patch.object(self.window, 'switchTo', side_effect=check_destination) as navigate:
            self.window.replica_page.navigate_history.emit()
        navigate.assert_called_once_with(self.window.history_page)

    def test_navigation_and_theme_switch_keep_manual_zoom(self):
        self.manager.config['appearance']['ui_scale'] = '1.6'
        self.window.resize(3200, 1800)
        self.window.apply_appearance()
        sidebar = self.window._shell_sidebar
        brand = sidebar._brand
        for collapsed in (False, True, False, True):
            sidebar.set_expanded(not collapsed, animate=False)
            flush_layout(self.app, self.window)
            self.assertEqual(brand.is_expanded(), not collapsed)
            if collapsed:
                self.assertFalse(brand._name.isVisible())
                self.assertEqual(sidebar.width_hint(), tokens.px(SHELL_WIDTH['collapsed']))
            else:
                self.assertTrue(brand._name.isVisible())
                self.assertEqual(sidebar.width_hint(), tokens.px(SHELL_WIDTH['expanded']))
                self.assertGreaterEqual(sidebar.width_hint(),
                                        brand._name.width() + round(16 * 1.6))
        self.manager.config['appearance']['theme'] = 'light'
        self.window.apply_appearance()
        QTest.qWait(30)
        self.assertEqual(self.window._interface_factors['z'], 1.6)
        self.assertIn('font-size:28.8px', self.window.settings_page.appearance_group.titleLabel.styleSheet())

    def test_expanded_navigation_fits_full_brand_across_pages_and_live_zoom(self):
        # This test exercises the expanded rail on a genuinely wide workspace.
        screen = patch.object(self.window, 'screen', return_value=FakeScreen(96, 3840, 2160, 2080))
        screen.start()
        self.addCleanup(screen.stop)
        self.window.resize(2200, 1000)
        sidebar = self.window._shell_sidebar
        # W2/G08：标题唯一落在内容区头部行；原生 titleBar 不再显示标题。
        shell = self.window._shell_titlebar
        self.assertTrue(shell.title_label.isVisible())
        native = [label for label in self.window.titleBar.findChildren(QLabel)
                  if label.text() == self.window.windowTitle()]
        self.assertFalse(any(label.isVisible() for label in native))
        for choice in ('1.0', '1.5', '1.6', '1.0'):
            with self.subTest(scale=choice):
                self.manager.config['appearance']['ui_scale'] = choice
                self.window._apply_interface_scale()
                sidebar.set_expanded(True, animate=False)
                flush_layout(self.app, self.window)
                for page in (self.window.workspace_page, self.window.history_page, self.window.settings_page):
                    self.window.switchTo(page)
                    flush_layout(self.app, self.window)
                    brand = sidebar._brand
                    self.assertTrue(brand.is_expanded())
                    self.assertTrue(brand._name.isVisible())
                    self.assertLessEqual(
                        brand._name.mapTo(sidebar, QPoint()).x() + brand._name.width(),
                        sidebar.width())
                    self.assertEqual(sidebar.width_hint(), tokens.px(SHELL_WIDTH['expanded']))
                    # 标题在内容区，旧导航面板展开/折叠都不影响其可见性。
                    self.assertTrue(shell.title_label.isVisible())

    def test_task_rows_and_headers_share_scaled_metrics(self):
        panel = self.window.workspace_page.queue_panel
        panel.update_tasks([dict(local_id='scale-task', prompt_name='fixture', prompt_path='C:/fixture.txt',
                                 product='fixture', status='waiting', images=[])])
        self.manager.config['appearance']['ui_scale'] = '1.6'
        self.window.resize(3200, 1800)
        self.window.apply_appearance()
        QTest.qWait(60)
        self.assertEqual(panel.list.item(0).sizeHint().height(), round(56 * 1.6))
        self.assertEqual(panel.rows[0].height(), round(52 * 1.6))
        for column, width in enumerate(panel._widths):
            self.assertEqual(panel._header_grid.columnMinimumWidth(column), width)
            self.assertEqual(panel.rows[0].grid.columnMinimumWidth(column), width)

    def test_history_row_height_and_selection_header_update_live(self):
        table = self.window.history_page.table
        self.window.resize(3200, 1800)
        self.manager.config['appearance']['ui_scale'] = '1.0'
        self.window.apply_appearance()
        base = table.verticalHeader().defaultSectionSize()
        self.manager.config['appearance']['ui_scale'] = '1.6'
        self.window.apply_appearance()
        QTest.qWait(40)
        self.assertEqual(table.verticalHeader().defaultSectionSize(), round(base * 1.6))
        header = table.horizontalHeader()
        self.assertEqual(header.checkBox.text(), '')
        self.assertGreater(header.checkBox.width(), header._checkbox_size.width())
        self.assertGreaterEqual(header.checkBox.x(), header.sectionViewportPosition(0))
        self.assertLessEqual(header.checkBox.geometry().right(), header.sectionViewportPosition(0) + header.sectionSize(0) - 1)

    def test_page_switch_after_fractional_scaling_reaches_an_idle_fixed_point(self):
        scaler = self.app._interface_scaler
        for choice in ('1.6', '1.25', '1.0'):
            self.manager.config['appearance']['ui_scale'] = choice
            self.window.apply_appearance()
            for page in (self.window.history_page, self.window.settings_page, self.window.workspace_page):
                self.window.switchTo(page)
                flush_layout(self.app, self.window)
                self.assertFalse(scaler.pending)
                self.assertFalse(scaler.timer.isActive())
                with patch.object(scaler, '_refresh_pending', wraps=scaler._refresh_pending) as refresh:
                    QCoreApplication.sendPostedEvents()
                    self.app.processEvents()
                    refresh.assert_not_called()


if __name__ == '__main__':
    unittest.main()
