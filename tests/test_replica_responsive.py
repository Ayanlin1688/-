"""Replica cards and editor reflow at Windows interface scales."""
import unittest
from unittest.mock import patch

from PyQt5.QtCore import QPoint
from PyQt5.QtWidgets import QBoxLayout

from tests.qt_scale_support import flush_layout, reset_interface_scaling
from tests.test_interface_scaling import FakeScreen
from tests import test_replica_page as replica
from ui.scaling import apply_interface_scale
from ui.shell.tokens import CONTENT_MAX, GUTTER
from ui.theme import apply_ui_mode
from ui.tokens import logical_width, px


class ReplicaResponsiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        replica.ReplicaPageTests.setUpClass()
        cls.app = replica.ReplicaPageTests.app

    def setUp(self):
        self.fixture = replica.ReplicaPageTests()
        self.fixture.setUp()
        self.page = self.fixture.page

    def tearDown(self):
        self.fixture.tearDown()
        apply_ui_mode('light')

    def test_three_column_breakpoint_is_not_reduced_for_four_cards(self):
        for index in range(4):
            self.fixture.repository.create(title=f'复刻项目 {index}', model='video-v3')
        self.page.refresh_projects()
        self.page.resize(1366, 768)
        flush_layout(self.app, self.page)
        self.assertEqual(self.page.cards_layout.columns, 3)

    def test_editor_reflows_and_all_controls_remain_scroll_reachable(self):
        self.fixture._new()
        self.fixture._materials()
        for scale in ('1.0', '1.25', '1.5', '1.75'):
            reset_interface_scaling(self.app)
            apply_interface_scale(self.app, FakeScreen(), scale)
            self.page.refresh_interface_scale()
            for theme in ('light', 'dark'):
                apply_ui_mode(theme)
                self.page.refresh_colors()
                for size in ((1024, 768), (1366, 768), (1920, 1080)):
                    with self.subTest(scale=scale, theme=theme, size=size):
                        self.page.resize(*size)
                        flush_layout(self.app, self.page)
                        scroll = self.page.body_scroll
                        stacked = scroll.viewport().width() < px(1280)
                        expected = QBoxLayout.TopToBottom if stacked else QBoxLayout.LeftToRight
                        self.assertEqual(self.page.editor_columns.direction(), expected)
                        left, right = self.page.left_column, self.page.right_column
                        if stacked:
                            self.assertLess(left.geometry().bottom(), right.y())
                            self.assertAlmostEqual(left.width(), right.width(), delta=1)
                        else:
                            self.assertLess(left.geometry().right(), right.x())
                            self.assertAlmostEqual(left.width() / right.width(), 1.5, delta=0.02)
                        self.assertLessEqual(scroll.widget().width(), scroll.viewport().width())
                        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
                        scroll.verticalScrollBar().setValue(0)
                        title_center = self.page.materials_title.mapTo(
                            scroll.viewport(), self.page.materials_title.rect().center())
                        self.assertTrue(scroll.viewport().rect().contains(title_center))
                        self.assertLessEqual(self.page.materials_card.y(), px(2))
                        self.assertAlmostEqual(self.page.stack.height(),
                                               self.page.editor_page.heightForWidth(self.page.stack.width()), delta=2)
                        for target in (self.page.choose_video_button, self.page.prompt_count_label,
                                       self.page.open_file_button, self.page.model_combo,
                                       self.page.generate_button):
                            scroll.ensureWidgetVisible(target, 0, 0)
                            flush_layout(self.app, self.page)
                            center = target.mapTo(scroll.viewport(), target.rect().center())
                            self.assertTrue(scroll.viewport().rect().contains(center))
                        self.assertGreaterEqual(self.page.model_combo.height(), px(33))
                        self.assertGreaterEqual(self.page.model_combo.height(),
                                                self.page.model_combo.fontMetrics().height() + px(12))
                        preview = self.page.reference_preview
                        self.assertGreater(preview.height(), px(150))
                        self.assertLessEqual(preview.width(), self.page.materials_card.width())

    def test_parameter_bar_is_one_row_at_full_width_and_wraps_in_small_window(self):
        self.fixture._new()
        fields = (self.page.model_field, self.page.version_field,
                  self.page.ratio_combo.parentWidget(), self.page.duration_combo.parentWidget(),
                  self.page.resolution_combo.parentWidget(), self.page.generation_action)
        self.page.resize(1920, 1080)
        flush_layout(self.app, self.page)
        # R1 内容列封顶 1120：第 6 个控件可能自然换到第二行，但不允许互压或越界。
        rows = {field.geometry().center().y() for field in fields}
        self.assertLessEqual(len(rows), 2)
        for field in fields:
            self.assertTrue(self.page.prompt_card.rect().contains(field.geometry()))
        for previous, current in zip(fields, fields[1:]):
            if previous.geometry().center().y() == current.geometry().center().y():
                self.assertLess(previous.geometry().right(), current.x())
        self.page.resize(800, 768)
        flush_layout(self.app, self.page)
        self.assertGreater(max(field.y() for field in fields), min(field.y() for field in fields))
        self.assertEqual(self.page.body_scroll.horizontalScrollBar().maximum(), 0)
        for field in fields:
            self.assertTrue(self.page.prompt_card.rect().contains(field.geometry()))

    def test_list_grid_uses_one_to_five_columns_without_overflow(self):
        for index in range(8):
            self.fixture.repository.create(title=f'复刻项目 {index}', model='video-v3')
        self.page.refresh_projects()
        self.page.open_project(self.fixture.repository.list_projects()[0]['id'])
        flush_layout(self.app, self.page)
        self.page.show_projects()
        for scale in ('1.0', '1.5', '1.75'):
            reset_interface_scaling(self.app)
            apply_interface_scale(self.app, FakeScreen(), scale)
            self.page.refresh_interface_scale()
            for size in ((800, 768), (1024, 768), (1366, 768),
                         (1600, 900), (1920, 1080)):
                with self.subTest(scale=scale, size=size):
                    self.page.resize(*size)
                    flush_layout(self.app, self.page)
                    scroll = self.page.body_scroll
                    self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
                    self.assertLessEqual(scroll.widget().width(), scroll.viewport().width())
                    self.assertGreaterEqual(self.page.cards_layout.columns, 1)
                    width = self.page.cards_layout.geometry().width()
                    spacing = self.page.cards_layout.spacing()
                    fitted_columns = max(1, (width + spacing) // (px(280) + spacing))
                    layout_width = logical_width(scroll.viewport().width())
                    expected_maximum = (
                        5 if layout_width >= 1800 else
                        4 if layout_width >= 1500 else
                        3 if layout_width >= 1200 else
                        2 if layout_width >= 900 else 1
                    )
                    self.assertEqual(self.page.cards_layout.columns,
                                     min(expected_maximum, fitted_columns))
                    self.assertLessEqual(self.page.list_content.width(), px(CONTENT_MAX))
                    self.assertLessEqual(self.page.cards_host.width(), self.page.list_content.width())
                    self.assertLessEqual(abs(self.page.list_content.geometry().center().x()
                                             - self.page.list_page.rect().center().x()), 1)
                    if scale == '1.0':
                        # 列数由封顶后的内容列推导，不再假定视口全宽铺满。
                        content_width = min(scroll.viewport().width() - 2 * px(GUTTER),
                                            px(CONTENT_MAX))
                        content_fitted = max(1, (content_width + spacing) // (px(280) + spacing))
                        self.assertEqual(self.page.cards_layout.columns,
                                         min(expected_maximum, content_fitted))
                    if size[0] == 1920 and scale == '1.0':
                        self.assertEqual(scroll.verticalScrollBar().maximum(), 0)
                    scroll.verticalScrollBar().setValue(0)
                    first = self.page._card_widgets[0]
                    first_top = first.mapTo(self.page.list_page, QPoint(0, 0)).y()
                    toolbar_bottom = max(widget.geometry().bottom() for widget in (
                        self.page.search_edit, self.page.status_filter,
                        self.page.refresh_button, self.page.new_button))
                    self.assertLessEqual(first_top - toolbar_bottom, px(16) + 1)
                    self.assertGreaterEqual(first_top - toolbar_bottom, 0)
                    self.assertGreaterEqual(first.height(), px(100))
                    self.assertLessEqual(first.height(), px(250))
                    self.assertGreaterEqual(first.width(), px(280))
                    self.assertLessEqual(first.width(), px(320))
                    title_center = first.findChildren(replica.replica_page.QLabel)[0].mapTo(
                        scroll.viewport(), first.findChildren(replica.replica_page.QLabel)[0].rect().center())
                    self.assertTrue(scroll.viewport().rect().contains(title_center))
                    self.assertAlmostEqual(self.page.stack.height(),
                                           self.page.list_page.heightForWidth(self.page.stack.width()), delta=2)
                    for card in self.page._card_widgets:
                        self.assertTrue(self.page.cards_host.rect().contains(card.geometry()))

    def test_cards_and_preview_render_distinct_theme_surfaces(self):
        self.fixture._new()
        for theme in ('light', 'dark'):
            with self.subTest(theme=theme):
                apply_ui_mode(theme)
                self.page.refresh_colors()
                self.page.resize(1366, 768)
                flush_layout(self.app, self.page)
                card = self.page.materials_card.grab().toImage()
                outside = card.pixelColor(0, 0)
                surface = card.pixelColor(8, card.height() // 2)
                self.assertNotEqual(surface.rgba(), outside.rgba())
                preview = self.page.reference_preview.grab().toImage()
                self.assertNotEqual(preview.pixelColor(8, preview.height() // 2).rgba(),
                                    preview.pixelColor(0, 0).rgba())

    def test_plain_model_menu_and_long_id_tooltip_stay_inside_viewport(self):
        self.fixture._new()
        model = 'video-v2-480P（按秒计费）'
        combo = self.page.model_combo
        combo.setCurrentText(model)
        for scale in ('1.0', '1.5', '1.75'):
            reset_interface_scaling(self.app)
            apply_interface_scale(self.app, FakeScreen(), scale)
            self.page.refresh_interface_scale()
            for size in ((1024, 768), (1366, 768), (1920, 1080)):
                with self.subTest(scale=scale, size=size):
                    self.page.resize(*size)
                    flush_layout(self.app, self.page)
                    scroll = self.page.body_scroll
                    scroll.ensureWidgetVisible(combo, 0, 0)
                    flush_layout(self.app, self.page)
                    self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
                    self.assertLessEqual(combo.width(), scroll.viewport().width())
                    self.assertEqual(combo.itemText(combo.currentIndex()), model)
                    self.assertEqual(combo.toolTip(), model)
                    with patch('qfluentwidgets.components.widgets.menu.getCurrentScreenGeometry',
                               return_value=self.page.frameGeometry()):
                        combo._showComboMenu()
                    self.app.processEvents()
                    try:
                        menu = combo.dropMenu
                        self.assertIsNotNone(menu)
                        menu.aniManager.ani.setCurrentTime(menu.aniManager.ani.duration())
                        window_left = self.page.mapToGlobal(QPoint()).x()
                        window_right = window_left + self.page.width() - 1
                        self.assertGreaterEqual(menu.geometry().left(), window_left)
                        self.assertLessEqual(menu.geometry().right(), window_right)
                        self.assertLessEqual(menu.width(), self.page.width())
                        self.assertEqual(
                            [action.text() for action in menu.actions()],
                            [combo.itemData(index) for index in range(combo.count())],
                        )
                        self.assertTrue(all(action.toolTip() == action.text()
                                            for action in menu.actions()))
                    finally:
                        combo._closeComboMenu()
                        self.app.processEvents()
        combo.setMaximumWidth(px(120))
        flush_layout(self.app, self.page)
        self.assertNotEqual(combo.text(), model)
        self.assertEqual(combo.toolTip(), model)
        self.assertEqual(combo.currentText(), model)
        self.assertEqual(self.page.body_scroll.horizontalScrollBar().maximum(), 0)


if __name__ == '__main__':
    unittest.main()
