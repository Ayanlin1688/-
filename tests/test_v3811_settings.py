"""v3.8.11 G/H 断言：设置页去重、16px 栅格、焦点来源与策略行居中。

基座沿用 spec-v3811-ux §5：unittest + PyQt5 offscreen + flush_layout。
所有数值取自 ui.tokens.METRICS / ui.tokens.FONT / ui.palettes.THEMES，
不在测试里另造阈值。
"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QEvent, QPoint, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QVBoxLayout, QWidget

from core.config_manager import ConfigManager
from core.i18n import tr
from core.version import APP_NAME
from ui import tokens
from ui.pages.settings_page import ResponsiveSettingCard, SettingsPage
from tests.qt_scale_support import flush_layout, reset_interface_scaling


class V3811SettingsAssertions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.temp = tempfile.TemporaryDirectory()
        self.root = QWidget()
        self.root.setObjectName('v3811SettingsRoot')
        self.root.resize(1400, 880)
        config = ConfigManager(Path(self.temp.name) / 'config.json')
        config.load_config()
        self.page = SettingsPage(config, lambda *args: None, self.root)
        self.page.stop_timers()
        layout = QVBoxLayout(self.root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.page)
        self.root.show()
        flush_layout(self.app, self.root)

    def tearDown(self):
        self.root.close()
        self.root.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        reset_interface_scaling(self.app)
        self.temp.cleanup()

    @staticmethod
    def _widget_texts(root):
        """可读文本节点（跳过 text 属性不是方法的控件）。"""
        out = []
        for widget in root.findChildren(QWidget):
            getter = getattr(widget, 'text', None)
            if not callable(getter):
                continue
            try:
                text = getter()
            except RuntimeError:
                continue
            out.append(text)
        return out

    # ------------------------------------------------------------------
    # G1 内容区不得复述应用名，品牌只在 chrome 出现一次
    # ------------------------------------------------------------------
    def test_g1_app_name_only_in_chrome(self):
        self.assertNotIn(APP_NAME, self.page.version_caption.text())
        self.assertTrue(self.page.version_caption.text().startswith('v'))
        self.assertNotIn(APP_NAME, self._widget_texts(self.page))
        header = getattr(self.page, 'page_header', None)
        self.assertIsNotNone(header)
        self.assertEqual(header.title_label.text(), tr('设置中心'))

    def test_g1_full_window_app_name_count_is_one(self):
        from PyQt5.QtGui import QFont
        from ui.main_window import MainWindow
        font_before = QFont(self.app.font())
        font_flag_before = getattr(self.app, '_yanlin_ui_font_initialized', None)
        skin_filter_before = getattr(self.app, '_studioSkinFilter', None)
        config = ConfigManager(Path(self.temp.name) / 'v3811-window.json')
        config.load_config()
        window = MainWindow(config, network_time=False, model_sync=False)
        try:
            window.resize(1400, 880)
            window.show()
            QTest.qWait(120)
            flush_layout(self.app, window)
            hits = [text for text in self._widget_texts(window) if APP_NAME in text]
            self.assertEqual(len(hits), 1, hits)
        finally:
            window.close()
            window.deleteLater()
            QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            # MainWindow 先把 app 字体改成 9pt 并装一个以 9pt 为基线的
            # InterfaceScaler；scaler.dispose() 会按这条基线重新 setFont。
            # 因此必须先销毁 scaler，再恢复字体，否则 12pt 会被写回 9pt，
            # 后续依赖「放大字体后卡片长高」的用例就会假失败。
            reset_interface_scaling(self.app)
            self.app.setFont(font_before)
            if font_flag_before is None:
                self.app.setProperty('_yanlin_ui_font_initialized', None)
                try:
                    delattr(self.app, '_yanlin_ui_font_initialized')
                except AttributeError:
                    pass
            else:
                self.app._yanlin_ui_font_initialized = font_flag_before
            # MainWindow 还会装应用级 Show 套皮钩子；它会给之后新建的卡片
            # 注入 14px QLabel 字体，覆盖测试里 setFont() 的效果。
            skin_filter_after = getattr(self.app, '_studioSkinFilter', None)
            if skin_filter_after is not skin_filter_before:
                if skin_filter_after is not None:
                    self.app.removeEventFilter(skin_filter_after)
                if skin_filter_before is None:
                    try:
                        delattr(self.app, '_studioSkinFilter')
                    except AttributeError:
                        pass
                else:
                    self.app._studioSkinFilter = skin_filter_before
            self.app.processEvents()

    # ------------------------------------------------------------------
    # G2 内容区 16px 栅格 + 左栏首项/页标题同一顶部起点
    # ------------------------------------------------------------------
    def test_g2_content_insets_are_symmetric(self):
        inset = tokens.METRICS['CONTENT_INSET']
        tol = tokens.METRICS['INSET_TOL']
        for key in ('overview', 'api', 'task', 'license'):
            with self.subTest(page=key):
                content = self.page._pages[key][1]
                margins = content.layout().contentsMargins()
                self.assertLessEqual(abs(margins.left() - margins.right()), tol)
                self.assertLessEqual(abs(margins.top() - inset), tol)
                self.assertLessEqual(abs(margins.left() - inset), tol)

    def test_g2_rail_first_item_and_page_title_share_top(self):
        first = self.page.rail.buttons().get(tr('设置中心'))
        title = self.page.page_header.title_label
        self.assertIsNotNone(first)
        first_top = first.mapTo(self.page, QPoint(0, 0)).y()
        title_top = title.mapTo(self.page, QPoint(0, 0)).y()
        self.assertLessEqual(abs(first_top - title_top), tokens.METRICS['INSET_TOL'])
        self.assertGreaterEqual(title.minimumHeight(), tokens.METRICS['TITLE_ROW_H'])
        # 文字基线（垂直居中后的首行基线）差 ≤INSET_TOL。
        def _baseline(widget):
            metrics = widget.fontMetrics()
            return (widget.mapTo(self.page, QPoint(0, 0)).y()
                    + (widget.height() - metrics.height()) // 2 + metrics.ascent())

        self.assertLessEqual(abs(_baseline(first) - _baseline(title)),
                             tokens.METRICS['INSET_TOL'])

    # ------------------------------------------------------------------
    # H1 焦点来源：Tab 主色环 / 鼠标中性边框 / popup 关闭恢复来源
    # ------------------------------------------------------------------
    def test_h1_keyboard_focus_uses_two_pixel_keyboard_ring(self):
        combo = self.page.unmatched
        QTest.keyClick(combo, Qt.Key_Tab)
        self.app.processEvents()
        self.assertEqual(combo.property('focusSource'), 'keyboard')
        style = combo.styleSheet()
        ring = tokens.METRICS['FOCUS_RING_W']
        self.assertIn('border:%dpx solid' % ring, style)
        self.assertIn('ComboBox[focusSource="keyboard"]:focus', style)
        if combo.dropMenu is not None:
            combo.dropMenu.close()
            self.app.processEvents()

    def test_h1_mouse_focus_has_no_keyboard_ring_and_survives_popup_close(self):
        combo = self.page.unmatched
        QTest.mouseClick(combo, Qt.LeftButton)
        self.app.processEvents()
        self.assertEqual(combo.property('focusSource'), 'mouse')
        style = combo.styleSheet()
        neutral_width = tokens.METRICS['FOCUS_MOUSE_BORDER_W']
        self.assertIn('ComboBox:focus {border:%dpx solid' % neutral_width, style)
        # mouse 规则的边框宽度必须是中性值，不得出现 FOCUS_RING_W。
        mouse_rule = style[style.index('ComboBox[focusSource="mouse"]'):]
        self.assertIn('border:%dpx solid' % neutral_width, mouse_rule)
        self.assertNotIn('border:%dpx solid' % tokens.METRICS['FOCUS_RING_W'], mouse_rule)
        self.assertIsNotNone(combo.dropMenu)
        combo.dropMenu.close()
        self.app.processEvents()
        self.assertEqual(combo.property('focusSource'), 'mouse')

    def test_h1_popup_close_restores_preopen_keyboard_source(self):
        combo = self.page.unmatched
        QTest.keyClick(combo, Qt.Key_Tab)
        self.app.processEvents()
        self.assertEqual(combo.property('focusSource'), 'keyboard')
        combo._showComboMenu()
        self.app.processEvents()
        self.assertIsNotNone(combo.dropMenu)
        combo.dropMenu.close()
        self.app.processEvents()
        self.assertEqual(combo.property('focusSource'), 'keyboard')

    def test_h1_all_task_strategy_combos_expose_focus_source(self):
        combos = (self.page.fallback_model, self.page.unmatched)
        for combo in combos:
            name = combo.objectName() or type(combo).__name__
            with self.subTest(combo=name):
                self.assertIn(combo.property('focusSource'), ('keyboard', 'mouse'))
                self.assertIn('focusSource', combo.styleSheet())

    # ------------------------------------------------------------------
    # H2 任务策略行高 56 + 控件垂直居中 ≤1px
    # ------------------------------------------------------------------
    def test_h2_task_rows_height_and_control_centers(self):
        group = self.page.task_group
        rows = [group.cardLayout.itemAt(i).widget()
                for i in range(group.cardLayout.count())]
        rows = [row for row in rows if isinstance(row, ResponsiveSettingCard)]
        self.assertGreaterEqual(len(rows), 15)
        row_height = tokens.METRICS['ROW_H']
        tol = tokens.METRICS['ROW_CENTER_TOL']
        for row in rows:
            with self.subTest(row=row.titleLabel.text()):
                self.assertEqual(row.height(), row_height)
                self.assertLessEqual(
                    abs(row.titleLabel.mapTo(row, row.titleLabel.rect().center()).y()
                        - row.rect().center().y()), tol)
                for child in row._responsive_controls.findChildren(QWidget):
                    if child.parentWidget() is not row._responsive_controls:
                        continue
                    center = child.mapTo(row, child.rect().center()).y()
                    self.assertLessEqual(abs(center - row.rect().center().y()), tol)

    def test_h2_row_spacing_uses_space_sm(self):
        group = self.page.task_group
        self.assertEqual(group.cardLayout.spacing(), tokens.SPACE['sm'])


if __name__ == '__main__':
    unittest.main()
