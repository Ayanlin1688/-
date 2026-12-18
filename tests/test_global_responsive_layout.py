"""Main-window layout matrix with isolated local data and blocked HTTP."""
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint, QRect, QSize
from PyQt5.QtWidgets import QApplication, QAbstractButton, QBoxLayout

from core.config_manager import ConfigManager
from ui.main_window import MainWindow
from ui.shell.tokens import BREAK_COLLAPSE, CONTENT_MAX
from ui.tokens import px
from ui.pages.history_page import HISTORY_ROW_HEIGHT  # v3.8.11 F2：行高 38→40，随实现口径同步
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from tests.test_interface_scaling import FakeScreen


WINDOW_SIZES = ((1024, 768), (1024, 700), (1366, 768),
                (1280, 800), (1600, 900), (1920, 1080))
INTERFACE_SCALES = ('1.0', '1.25', '1.5', '1.75')


class GlobalResponsiveLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.temporary = tempfile.TemporaryDirectory()
        self.patches = ExitStack()
        self.patches.enter_context(patch(
            'requests.sessions.Session.request',
            side_effect=AssertionError('layout fixtures must not access HTTP')))
        self.patches.enter_context(patch.object(MainWindow, '_check_updates'))
        if sys.platform == 'win32':
            self.patches.enter_context(patch(
                'qframelesswindow.windows.win32gui.SetWindowPos'))
        self.config = ConfigManager(Path(self.temporary.name) / 'config.json')
        self.config.config['appearance']['reduce_motion'] = True
        self.config.config['appearance']['ui_scale'] = '1.0'
        self.config.save_config()
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.show()
        self.window._on_screen_changed(FakeScreen())
        flush_layout(self.app, self.window)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        reset_interface_scaling(self.app)
        self.patches.close()
        self.temporary.cleanup()

    def matrix(self, page, check):
        self.window.switchTo(page)
        for scale in INTERFACE_SCALES:
            self.config.config['appearance']['ui_scale'] = scale
            self.window._apply_interface_scale()
            for width, height in WINDOW_SIZES:
                with self.subTest(page=page.objectName(), scale=scale,
                                  width=width, height=height):
                    self.window.resize(width, height)
                    flush_layout(self.app, self.window)
                    self.assertEqual(self.window.size(), QSize(width, height))
                    self.assertAlmostEqual(self.window._interface_factors['z'], float(scale))
                    if width < px(BREAK_COLLAPSE):
                        self.assertFalse(self.window._shell_sidebar.is_expanded())
                    check()

    def assert_no_horizontal_scroll(self, area):
        self.assertEqual(area.horizontalScrollBar().maximum(), 0,
                         (area.objectName(), area.viewport().size(), area.widget().size()))
        self.assertLessEqual(area.widget().width(), area.viewport().width() + 1)

    def assert_reachable(self, area, widget):
        self.assertTrue(widget.isVisible(), widget.objectName())
        bounds = QRect(widget.mapTo(area.viewport(), QPoint()), widget.size())
        scrollbar = area.verticalScrollBar()
        scrollbar.setValue(scrollbar.value() + bounds.center().y()
                           - area.viewport().rect().center().y())
        self.app.processEvents()
        bounds = QRect(widget.mapTo(area.viewport(), QPoint()), widget.size())
        viewport = area.viewport().rect().adjusted(-1, -1, 1, 1)
        if widget.height() <= viewport.height() and widget.width() <= viewport.width():
            self.assertTrue(viewport.contains(bounds),
                            (widget.objectName(), bounds.getRect(), viewport.getRect()))
        else:
            self.assertTrue(viewport.contains(bounds.center()), widget.objectName())

    def assert_widgets_do_not_overlap(self, parent, widgets):
        rectangles = []
        for widget in widgets:
            if not widget.isVisible():
                continue
            self.assertTrue(parent is widget or parent.isAncestorOf(widget),
                            (parent.objectName(), widget.objectName()))
            rect = QRect(widget.mapTo(parent, QPoint()), widget.size())
            self.assertFalse(rect.isEmpty(), widget.objectName())
            for other in rectangles:
                self.assertFalse(rect.intersects(other), (rect.getRect(), other.getRect()))
            rectangles.append(rect)

    def assert_layout_does_not_overlap(self, layout):
        rectangles = []
        for index in range(layout.count()):
            item = layout.itemAt(index)
            widget = item.widget()
            if item.spacerItem() is not None or (widget is not None and not widget.isVisible()):
                continue
            rect = item.geometry()
            if rect.isEmpty():
                continue
            for other in rectangles:
                self.assertFalse(rect.intersects(other), (rect.getRect(), other.getRect()))
            rectangles.append(rect)

    def test_workspace_matrix(self):
        page = self.window.workspace_page

        def check():
            self.assert_no_horizontal_scroll(page.body_scroll)
            for layout in (page.toolbar.layout(), page.directory_bar.layout(),
                           page.task_monitor.layout(), page.summary.metrics_row):
                self.assert_layout_does_not_overlap(layout)
            for widget in (page.start_button, page.pause_button,
                           page.directory_bar.match_button, page.queue_panel.more_button):
                self.assert_reachable(page.body_scroll, widget)

        self.matrix(page, check)

    def test_image_matrix(self):
        page = self.window.image_generation_page

        def check():
            self.assert_no_horizontal_scroll(page.body_scroll)
            for widget in (page.prompt_edit, page.model_combo, page.ratio_combo,
                           page.submit_button, page.cta_button):
                self.assert_reachable(page.body_scroll, widget)
            self.assert_widgets_do_not_overlap(page.body_content, (
                page.prompt_edit, page.model_combo, page.version_combo,
                page.ratio_combo, page.tier_combo, page.submit_button, page.cta_button))
            self.assert_layout_does_not_overlap(page.body_layout)

        self.matrix(page, check)

    def test_history_columns_and_actions_fit_during_window_scale_round_trip(self):
        page = self.window.history_page
        project = self.window.replica_page.repository.create(
            title='历史布局样例', prompt='检查复刻历史操作区', model='video-v3',
            status='failed', error='本地布局样例')
        page.refresh_records()
        self.window.switchTo(page)
        for width, height in ((1024, 768), (1366, 768), (1920, 1080),
                              (1366, 768), (1024, 768)):
            with self.subTest(width=width, height=height):
                self.window.switchTo(self.window.workspace_page)
                self.window.resize(width, height)
                flush_layout(self.app, self.window)
                self.assertEqual(page.table.verticalHeader().defaultSectionSize(), px(HISTORY_ROW_HEIGHT))
                self.window.switchTo(page)
                flush_layout(self.app, self.window)
                header = page.table.horizontalHeader()
                self.assertEqual(header.minimumSectionSize(), px(44))
                self.assertEqual(page.table.verticalHeader().defaultSectionSize(), px(HISTORY_ROW_HEIGHT))
                self.assertEqual(page.table.horizontalScrollBar().maximum(), 0)
                row = next(index for index, record in enumerate(page.records)
                           if record.get('project_id') == project['id'])
                actions = page.table.cellWidget(row, page.table.columnCount() - 1)
                # Action buttons are intentionally materialized only when
                # accessed; exercise that path before checking their bounds.
                if hasattr(actions, '_materialize'):
                    actions._materialize()
                action_layout = actions._materialized_action.layout()
                buttons = [action_layout.itemAt(index).widget()
                           for index in range(action_layout.count())]
                self.assertTrue(buttons)
                viewport = page.table.viewport()
                for button in buttons:
                    bounds = QRect(button.mapTo(viewport, QPoint()), button.size())
                    self.assertGreaterEqual(bounds.left(), 0, button.objectName())
                    self.assertLessEqual(bounds.right(), viewport.rect().right(),
                                         (button.objectName(), bounds, viewport.rect()))

    def test_video_matrix(self):
        page = self.window.video_creation_page

        def check():
            self.assert_no_horizontal_scroll(page.body_scroll)
            for widget in (page.model_combo, page.prompt_edit, page.generate_button,
                           page.history_search, page.history_next_button):
                self.assert_reachable(page.body_scroll, widget)
            self.assert_widgets_do_not_overlap(page.body_content, (
                page.model_combo, page.prompt_edit, page.generate_button,
                page.preview_area, page.history_search, page.history_next_button))
            self.assert_layout_does_not_overlap(page.body_layout)
            if page.body_scroll.viewport().width() < px(1280):
                self.assertEqual(page.body_layout.direction(), QBoxLayout.TopToBottom)

        self.matrix(page, check)

    def test_replica_matrix(self):
        page = self.window.replica_page
        page.new_project()
        project_id = page.current_project_id
        page.show_projects()

        def check():
            page.show_projects()
            flush_layout(self.app, self.window)
            self.assert_no_horizontal_scroll(page.body_scroll)
            for widget in (page.search_edit, page.status_filter, page.new_button,
                           page.refresh_button):
                self.assert_reachable(page.body_scroll, widget)
            # ``new_button`` belongs to the shared page header, not to
            # ``list_page``. Map all four controls to their common ancestor so
            # Qt never receives a non-ancestor coordinate target (which can
            # crash on Windows), while keeping the overlap assertion intact.
            self.assert_widgets_do_not_overlap(page.body_content, (
                page.search_edit, page.status_filter, page.new_button, page.refresh_button))
            page.open_project(project_id)
            flush_layout(self.app, self.window)
            self.assert_no_horizontal_scroll(page.body_scroll)
            for widget in (page.choose_video_button, page.add_images_button,
                           page.prompt_edit, page.model_combo, page.generate_button):
                self.assert_reachable(page.body_scroll, widget)
            self.assert_widgets_do_not_overlap(page.body_content, (
                page.choose_video_button, page.add_images_button, page.prompt_edit,
                page.prompt_count_label, page.model_combo, page.generate_button))
            self.assert_layout_does_not_overlap(page.editor_columns)

        self.matrix(page, check)

    def test_ecommerce_single_matrix(self):
        page = self.window.ecommerce_page
        page.show_single_creation()

        def check():
            self.assert_no_horizontal_scroll(page.single_columns_scroll)
            self.assert_no_horizontal_scroll(page.body_scroll)
            self.assert_no_horizontal_scroll(page.result_scroll)
            page.body_scroll.ensureWidgetVisible(page.start_button, 0, 0)
            self.assert_reachable(page.single_columns_scroll, page.start_button)
            self.assert_widgets_do_not_overlap(page.body_content, (
                page.analysis_model_picker, page.image_model_picker, page.start_button))
            self.assert_layout_does_not_overlap(page.single_columns_layout)

        self.matrix(page, check)

    def test_ecommerce_task_matrix(self):
        page = self.window.ecommerce_page
        self.window.switchTo(page)
        page.show_task_list()

        def check():
            task_list = page.task_list
            viewport = page.task_scroll.viewport()
            self.assert_no_horizontal_scroll(page.task_scroll)
            self.assertLessEqual(task_list.width(), px(CONTENT_MAX) + 1,
                                 (task_list.width(), page.task_scroll.maximumWidth()))
            rect = QRect(task_list.mapTo(viewport, QPoint()), task_list.size())
            left, right = rect.left(), viewport.width() - rect.right()
            self.assertLess(abs(left - right), 2, (rect.getRect(), viewport.size()))

        self.matrix(page, check)

    def test_ecommerce_batch_matrix(self):
        page = self.window.ecommerce_page
        self.window.switchTo(page)
        page._show_batch_view()
        batch = page.batch_page
        row = batch.rows[0]
        row.set_group_state(dict(group_id='layout-fixture', status='succeeded',
                                totals=dict(total=1, succeeded=1)))

        def check():
            self.assert_no_horizontal_scroll(batch.body_scroll)
            for widget in (batch.add_one_button, batch.analysis_model_picker,
                           row.name_edit, row.info_edit, row.detail_button):
                self.assert_reachable(batch.body_scroll, widget)
            self.assertTrue(batch.rect().contains(QRect(
                batch.submit_button.mapTo(batch, QPoint()), batch.submit_button.size())))
            self.assert_widgets_do_not_overlap(row, (
                row.image_cell, row.name_edit, row.info_edit, row.status_badge,
                row.detail_button, row.regenerate_button, row.platform_preview_button))
            self.assert_layout_does_not_overlap(batch.toolbar)

        self.matrix(page, check)

    def test_history_matrix(self):
        page = self.window.history_page

        def check():
            self.assert_no_horizontal_scroll(page.body_scroll)
            for widget in (page.filter_box, page.type_filter_box, page.open_button,
                           page.batch_resolve_button, page.delete_button,
                           page.clean_cache_button):
                self.assert_reachable(page.body_scroll, widget)
            self.assert_widgets_do_not_overlap(page.body_content, (
                page.filter_box, page.type_filter_box, page.open_button,
                page.batch_resolve_button, page.delete_button, page.clean_cache_button))

        self.matrix(page, check)

    def test_history_header_and_footer_fit_with_records_at_common_widths(self):
        page = self.window.history_page
        for index in range(5):
            self.window.replica_page.repository.create(
                title=f'响应式历史样例 {index + 1}', prompt='检查任务历史页工具条和页脚',
                model='video-v3', status='failed', error='离线布局样例')
        page.refresh_records()
        self.assertGreaterEqual(len(page.records), 5)
        self.window.switchTo(page)

        controls = (page.search_edit, page.filter_box, page.type_filter_box,
                    page.batch_resolve_button, page.open_button, page.delete_button,
                    page.clean_cache_button)
        for width in (1366, 1449, 1600, 1720):
            with self.subTest(width=width):
                self.window.resize(width, 900)
                flush_layout(self.app, self.window)
                area = page.body_scroll
                viewport = area.viewport().rect().adjusted(-1, -1, 1, 1)
                self.assert_no_horizontal_scroll(area)
                self.assertEqual(page.table.horizontalScrollBar().maximum(), 0,
                                 (page.table.width(), page.table.viewport().width(),
                                  sum(page.table.columnWidth(i) for i in range(page.table.columnCount())
                                      if not page.table.isColumnHidden(i)),
                                  [page.table.columnWidth(i) for i in range(page.table.columnCount())],
                                  page.table.horizontalHeader().minimumSectionSize()))
                for widget in (*controls, page.footer_left, page.footer_right):
                    self.assertTrue(widget.isVisible(), widget.objectName())
                    bounds = QRect(widget.mapTo(area.viewport(), QPoint()), widget.size())
                    self.assertTrue(viewport.contains(bounds),
                                    (widget.objectName(), bounds.getRect(), viewport.getRect()))
                self.assert_widgets_do_not_overlap(page.body_content, controls)
                self.assert_widgets_do_not_overlap(page.footer,
                                                   (page.footer_left, page.footer_right))

    def test_settings_matrix(self):
        page = self.window.settings_page

        def check():
            for key in page._page_order:
                with self.subTest(settings_page=key):
                    page._switch_page(key)
                    flush_layout(self.app, self.window)
                    area, content = page._pages[key]
                    self.assert_no_horizontal_scroll(area)
                    buttons = [button for button in content.findChildren(QAbstractButton)
                               if button.isVisible() and button.width() > 0]
                    for button in buttons:
                        with self.subTest(button=button.text()):
                            self.assert_reachable(area, button)
                            self.assertTrue(button.parentWidget().rect().contains(button.geometry()),
                                            (key, button.text(), button.geometry().getRect()))
                    for parent in {button.parentWidget() for button in buttons}:
                        self.assert_widgets_do_not_overlap(
                            parent, [button for button in buttons
                                     if button.parentWidget() is parent])

        self.matrix(page, check)


if __name__ == '__main__':
    unittest.main()
