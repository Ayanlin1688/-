# -*- coding: utf-8 -*-
"""U7-c 数据面板统一回归：数据行高 38 / 徽章 20 / surface.card 底 / 滚动条 6px / 队列空态。

口径（见 docs/review/audit-hidden-ui-20261208.md 第四节 U7-c）：
- 数据行（只读信息行/操作行）统一 px(38)，按钮、输入控件规格不动（U8 已定）；
- 徽章统一 px(20) 高、宽按文字自适应且 ≥px(20)；
- 面板容器底统一走 materials.surface_fill()（surface.card），描边走 materials.surface_border()；
- 滚动条保持 6px（四处副本口径一致，本轮不合并）；
- 工作台任务队列空态由子类 WorkspaceTaskTable 的 EmptyStateWidget 唯一承担，基类无独立空态。
"""
import os
import re
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QScrollBar  # noqa: E402

from core.config_manager import ConfigManager  # noqa: E402
from ui import materials, theme  # noqa: E402
from ui.components.ecommerce_analysis_view import EcommerceAnalysisView  # noqa: E402
from ui.components.ecommerce_result_panel import EcommerceResultCard, EcommerceResultPanel  # noqa: E402
from ui.components.ecommerce_submission_view import EcommerceSubmissionView  # noqa: E402
from ui.components.empty_state import EmptyStateWidget  # noqa: E402
from ui.tokens import px  # noqa: E402
from ui.widgets.params_card import ParamsCard  # noqa: E402
from ui.widgets.task_monitor_bar import TaskMonitorBar  # noqa: E402
from ui.widgets.task_queue_panel import TaskQueuePanel  # noqa: E402
from ui.widgets.workspace_log import WorkspaceLog  # noqa: E402
from ui.widgets.workspace_task_table import WorkspaceTaskTable  # noqa: E402

_RGBA = re.compile(r'rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*[\d.]+\s*)?\)')


def _background_rgb(style):
    """取样式表里第一个 background 的颜色三元组（面板底必须是 token 推出的 rgba）。"""
    match = re.search(r'background:\s*(rgba?\([^)]*\))', style or '')
    assert match, style
    channel = _RGBA.match(match.group(1))
    assert channel, style
    return tuple(int(channel.group(index)) for index in (1, 2, 3))


class U7cPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.widgets = []
        self.temp = tempfile.TemporaryDirectory()
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.config.load_config()

    def tearDown(self):
        for widget in self.widgets:
            widget.close()
            widget.deleteLater()
        self.app.processEvents()
        self.temp.cleanup()

    def _track(self, widget):
        self.widgets.append(widget)
        return widget

    # ------------------------------------------------------------------ 徽章 20
    def test_result_card_badge_is_20_high(self):
        card = self._track(EcommerceResultCard(dict(
            item_id='badge', kind='carousel', seq=3, status='succeeded')))
        card.resize(px(140), px(140))
        card.show()
        self.app.processEvents()
        self.assertEqual(card.badge_label.height(), px(20))
        self.assertGreaterEqual(card.badge_label.minimumWidth(), px(20))

    def test_submission_cell_badge_is_20_high(self):
        view = self._track(EcommerceSubmissionView())
        view.set_items([dict(kind='carousel', seq=1, status='pending'),
                        dict(kind='detail', seq=2, status='pending')])
        view.show()
        self.app.processEvents()
        badges = [cell.badge_label for cell in view.cells.values()]
        self.assertTrue(badges)
        for badge in badges:
            self.assertEqual(badge.height(), px(20))
            self.assertEqual(badge.minimumHeight(), px(20))
            self.assertGreaterEqual(badge.minimumWidth(), px(20))

    # ----------------------------------------------------------- 数据行高 38
    def test_data_rows_are_38_high(self):
        # 提交格状态行（原 58，单行状态文案）
        view = self._track(EcommerceSubmissionView())
        view.set_items([dict(kind='carousel', seq=1, status='pending')])
        cell = view.cells[('carousel', 1)]
        self.assertEqual(cell.status_label.minimumHeight(), px(38))
        self.assertEqual(view.cancel_button.height(), px(38))

        # 分析卡：思考占位行 + 重试操作行（原 36 / 30）
        analysis = self._track(EcommerceAnalysisView())
        self.assertEqual(analysis.reasoning_placeholder.minimumHeight(), px(38))
        self.assertEqual(analysis.reasoning_edit.minimumHeight(), px(38))
        self.assertEqual(analysis.retry_button.height(), px(38))

        # 参数卡：参数控件行（原 32）
        params = self._track(ParamsCard(self.config))
        for control in (params.model, params.ratio, params.resolution, params.duration,
                        params.seed):
            self.assertEqual(control.height(), px(38), control.__class__.__name__)

        # 任务监看带：条内操作行（原 30）
        monitor = self._track(TaskMonitorBar())
        for button in (monitor.skip_button, monitor.details_button, monitor.resolve_button):
            self.assertEqual(button.height(), px(38))
        self.assertEqual(monitor.minimumHeight(), 62)  # 两行带本体的最小高保持

    def test_result_cards_keep_thumbnail_grid_minimum(self):
        """结果面板是缩略图网格（非行列表）：最小高 <90 不动，避免压扁缩略图。"""
        panel = self._track(EcommerceResultPanel(config_manager=self.config))
        panel.set_adaptive(False)
        panel.update_item(dict(item_id='grid', kind='detail', seq=1,
                               status='succeeded', file_path=''))
        card = panel.cards['grid']
        self.assertEqual(card.minimumHeight(), px(90))

    # -------------------------------------------------- 面板底 surface.card
    def test_panels_use_surface_card_tokens(self):
        expected = materials.surface_fill()
        expected_rgb = (expected.red(), expected.green(), expected.blue())
        cases = {}

        submission = self._track(EcommerceSubmissionView())
        cases['ecommerceSubmissionView'] = submission
        analysis = self._track(EcommerceAnalysisView())
        cases['ecommerceAnalysisView'] = analysis
        log = self._track(WorkspaceLog())
        cases['workspaceLog'] = log

        for name, widget in cases.items():
            with self.subTest(panel=name):
                style = widget.styleSheet()
                actual = _background_rgb(style)
                for left, right in zip(actual, expected_rgb):
                    self.assertLessEqual(abs(left - right), 2, (name, actual, expected_rgb))
                # 面板底只允许 token 推出的 rgba()，不得出现十六进制色字面量。
                self.assertNotIn('#', style.split('{', 1)[-1])

        # 数据卡（缩略图格）与监看带底色同样取 surface.token，不再走库内白微染。
        card = EcommerceResultCard(dict(item_id='bg', kind='carousel', seq=1,
                                       status='succeeded'))
        tint = card._normalBackgroundColor()
        self.assertLessEqual(abs(tint.red() - expected_rgb[0]), 2)
        self.assertLessEqual(abs(tint.green() - expected_rgb[1]), 2)
        self.assertLessEqual(abs(tint.blue() - expected_rgb[2]), 2)
        card.deleteLater()

        monitor = self._track(TaskMonitorBar())
        fill = materials.surface_fill()
        subtle = max(24, fill.alpha() // 3)
        self.assertIn('rgba(%d,%d,%d,%d)' % (fill.red(), fill.green(), fill.blue(), subtle),
                      monitor.styleSheet().replace(' ', ''))

    # ------------------------------------------------------------- 滚动条 6px
    def _measured_scrollbar_width(self, style):
        """把样式串挂到真实滚动条上，量出落地宽度（不是只查字符串）。"""
        from PyQt5.QtWidgets import QScrollArea, QWidget
        area = QScrollArea()
        host = QWidget()
        host.setMinimumHeight(px(600))
        area.setWidget(host)
        area.setWidgetResizable(True)
        area.resize(px(200), px(120))
        area.verticalScrollBar().setStyleSheet(style)
        area.show()
        QTest.qWait(20)
        width = area.verticalScrollBar().width()
        area.close()
        area.deleteLater()
        return width

    def test_scrollbars_stay_6px(self):
        from ui.components.ecommerce_task_list import _thin_scrollbar_style as ecommerce_scroll
        from ui.widgets.workspace_task_table import _thin_scrollbar_style as task_scroll

        for name, style in (('theme', theme.scroll_style()),
                            ('ecommerce_task_list', ecommerce_scroll()),
                            ('workspace_task_table', task_scroll())):
            with self.subTest(source=name):
                self.assertIn('width:6px', style)
                self.assertEqual(self._measured_scrollbar_width(style), px(6))

        # 真实实例：工作台任务表把 6px 规则挂到了列表与表格两层滚动条上。
        table = self._track(WorkspaceTaskTable({}))
        table.resize(px(600), px(400))
        table.show()
        QTest.qWait(30)
        bars = (table.list.verticalScrollBar(), table.table_scroll.verticalScrollBar())
        for bar in bars:
            self.assertIsInstance(bar, QScrollBar)
            self.assertIn('width:6px', bar.styleSheet())

        # 历史页的滚动条样式内联在表格样式表里（第四份副本）。
        source = (Path(__file__).resolve().parents[1] / 'ui' / 'pages' / 'history_page.py').read_text(
            encoding='utf-8')
        self.assertIn('QScrollBar:vertical {width:%dpx', source)
        self.assertIn('px(6)', source)

    # ------------------------------------------------------------- 队列空态
    def test_task_queue_empty_state_only_in_subclass(self):
        # 归属边界：基类空态是 taskQueueEmptyPanel，默认隐藏，只由基类的
        # update_tasks([]) 接管；子类 WorkspaceTaskTable 自己管唯一可见空态。
        base = self._track(TaskQueuePanel())
        base.show()
        self.app.processEvents()
        base_states = [state for state in base.findChildren(EmptyStateWidget)
                       if state.objectName() == 'taskQueueEmptyPanel']
        self.assertEqual(len(base_states), 1)
        base_empty = base_states[0]
        self.assertTrue(base_empty.isHidden())
        base.update_tasks([])
        self.assertTrue(base_empty.isVisible())
        base.update_tasks([dict(prompt_name='旧任务', product='', status='completed')])
        self.assertTrue(base_empty.isHidden())

        table = self._track(WorkspaceTaskTable({}))
        table.update_tasks([])
        table.show()
        self.app.processEvents()
        panels = table.findChildren(EmptyStateWidget)
        visible_panels = [panel for panel in panels if panel.isVisible()]
        self.assertEqual(visible_panels, [table.empty_panel])


if __name__ == '__main__':
    unittest.main()
