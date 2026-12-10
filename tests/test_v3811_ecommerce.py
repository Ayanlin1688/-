"""v3.8.11 电商返工断言：D1/D2 任务列表 + E1/E2 结果区 + E3 可复用标题契约。

口径来自 docs/review/spec-v3811-ux.md §5 与 spec-v3811-visual.md D/E 裁决表。
offscreen 下 hover/alpha 过渡不可靠，按 §6.2 断言代码契约（property）而非像素。
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import tempfile
import unittest
from pathlib import Path

from PyQt5.QtCore import QEvent, QPoint, Qt
from PyQt5.QtGui import QColor, QImage, QPainter
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QAbstractButton, QApplication, QSizePolicy

from core.config_manager import ConfigManager
from core.i18n import set_language
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui import materials, tokens
from ui.components.ecommerce_result_panel import EcommerceResultPanel
from ui.components.ecommerce_task_list import EcommerceTaskList
from ui.pages.ecommerce_page import EcommercePage


class V3811EcommerceAssertions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('zh-CN')
        self.addCleanup(set_language, 'zh-CN')
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        self._widgets = []
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)

    def tearDown(self):
        for widget in reversed(self._widgets):
            try:
                widget.close()
                widget.deleteLater()
            except RuntimeError:
                pass
        self.app.processEvents()

    def _track(self, widget):
        self._widgets.append(widget)
        return widget

    # -- fixtures -----------------------------------------------------
    def _group(self, group_id='g1', status='succeeded'):
        return dict(group_id=group_id, created_at=1700000000, updated_at=1700000000,
                    status=status, product_name='陶瓷茶杯', platforms=[],
                    config=dict(carousel_count=1), manifest={'items': []}, thumbs=[])

    def _task_panel(self, count=2):
        panel = self._track(EcommerceTaskList(lambda status: status))
        panel.resize(tokens.px(1200), tokens.px(800))
        panel.show()
        panel.update_groups([self._group(f'g{index}') for index in range(count)])
        panel.set_manage_mode(True)
        QTest.qWait(0)
        flush_layout(self.app, panel)
        return panel

    def _result_panel(self):
        panel = self._track(EcommerceResultPanel())
        panel.resize(tokens.px(700), tokens.px(500))
        panel.update_item(dict(item_id='a', kind='carousel', seq=1, status='succeeded'))
        panel.show()
        flush_layout(self.app, panel)
        return panel, panel.cards['a']

    # -- D1 -----------------------------------------------------------
    def test_d1_top_bottom_buttons_same_text_enabled_and_no_scroll(self):
        panel = self._task_panel()
        pairs = (
            (panel.top_select_page_button, panel.select_page_button),
            (panel.top_clear_selection_button, panel.clear_selection_button),
            (panel.top_delete_selected_button, panel.delete_selected_button),
        )
        # 按 objectName 配对（ecommerceTop/Bottom × SelectPage/ClearSelection/
        # DeleteSelected），text/enabled/tooltip/accessibleName 逐项相等。
        for top, bottom in pairs:
            self.assertEqual(top.objectName().replace('Top', 'Bottom'),
                             bottom.objectName())
            self.assertEqual(top.text(), bottom.text())
            self.assertEqual(top.isEnabled(), bottom.isEnabled())
            self.assertEqual(top.toolTip(), bottom.toolTip())
            self.assertEqual(top.accessibleName(), bottom.accessibleName())
            self.assertLessEqual(top.height(), tokens.METRICS['TOOLBAR_H'])

        # 顶部三按钮在列表滚动区上方，不滚动即可见。
        top_y = panel.top_bar.mapTo(panel, QPoint(0, 0)).y()
        scroll_y = panel.rows_scroll.mapTo(panel, QPoint(0, 0)).y()
        self.assertLess(top_y, scroll_y)
        for top, _ in pairs:
            self.assertTrue(top.isVisible())

        # 空选：删除 disabled + tooltip 说明原因。
        for top, bottom in pairs[2:]:
            self.assertFalse(top.isEnabled())
            self.assertEqual(top.isEnabled(), bottom.isEnabled())
            self.assertTrue(bool(top.toolTip()))

        # 勾选一行：顶/底逐项同帧同步。
        panel._set_group_selected('g0', True)
        for top, bottom in pairs:
            self.assertEqual(top.text(), bottom.text())
            self.assertEqual(top.isEnabled(), bottom.isEnabled())
        self.assertIn('1', panel.top_delete_selected_button.text())
        self.assertEqual(panel.top_delete_selected_button.accessibleName(),
                         '删除已选中的 1 项')
        self.assertEqual(panel.delete_selected_button.accessibleName(),
                         panel.top_delete_selected_button.accessibleName())

        # 全选本页 / 清空选择：两个视图共享同一 selected_ids。
        panel.top_select_page_button.click()
        self.assertEqual(len(panel.selected_ids()), 2)
        self.assertEqual(panel.top_delete_selected_button.text(),
                         panel.delete_selected_button.text())
        panel.top_clear_selection_button.click()
        self.assertEqual(len(panel.selected_ids()), 0)
        self.assertFalse(panel.top_delete_selected_button.isEnabled())

    def test_d1_top_delete_uses_same_handler_as_bottom(self):
        panel = self._task_panel()
        panel._set_group_selected('g0', True)
        captured = []
        panel.request_delete = lambda ids: captured.append(list(ids)) or True
        panel.top_delete_selected_button.click()
        self.assertEqual(captured, [['g0']])

    def test_v3811_metrics_are_scale_aware_without_double_scaling(self):
        """度量从 tokens.METRICS 取运行期缩放值，禁止「已缩放再 px()」。"""
        for scale in (1.25, 1.5):
            with self.subTest(scale=scale):
                tokens.set_interface_scale(scale)
                panel = self._track(EcommerceTaskList(lambda status: status))
                self.assertEqual(panel.top_bar.height(), tokens.METRICS['TOOLBAR_H'])
                for button in (panel.top_select_page_button, panel.top_clear_selection_button,
                               panel.top_delete_selected_button):
                    self.assertEqual(button.height(), tokens.METRICS['CONTROL_H'])
                result = self._track(EcommerceResultPanel())
                result.update_item(dict(item_id='s', kind='carousel', seq=1,
                                        status='succeeded'))
                result.resize(tokens.px(700), tokens.px(500))
                result.show()
                flush_layout(self.app, result)
                card = result.cards['s']
                for button in (card.regenerate_button, card.folder_button):
                    self.assertEqual(button.width(), tokens.METRICS['OVERLAY_BTN'])
                self.assertEqual(card.image_content_rect().y(),
                                 tokens.METRICS['OVERLAY_STRIP_H'])
                tokens.set_interface_scale(1.0)

    # -- D2 -----------------------------------------------------------
    def test_d2_selected_row_shallow_fill_and_two_pixel_bar(self):
        panel = self._task_panel(1)
        card = panel.cards['g0']
        buttons_before = [(b.text(), b.isEnabled())
                          for b in (card.view_button, card.preview_button, card.delete_button)]

        panel._set_group_selected('g0', True)
        self.assertIs(card.property('selected'), True)
        # D2 共用件契约：apply_selected_row 暴露 selectionBarWidth / selectionBar。
        width = tokens.METRICS['SELECT_BAR_W']
        self.assertEqual(card.property('selectionBarWidth'), width)
        bar = card.property('selectionBar')
        self.assertIsNotNone(bar)
        self.assertEqual(bar.objectName(), 'v3811SelectionBar')
        self.assertEqual(bar.rect().width(), width)
        self.assertEqual(bar.rect().height(), card.height())
        self.assertEqual(bar.x(), 0)
        self.assertTrue(bar.isVisible())

        buttons_after = [(b.text(), b.isEnabled())
                         for b in (card.view_button, card.preview_button, card.delete_button)]
        self.assertEqual(buttons_before, buttons_after)

        # 选中行内与主色相近的高饱和像素占比 S ≤ 20%（跳过左条/复选框边缘）。
        image = QImage(card.size(), QImage.Format_RGB32)
        image.fill(Qt.white)
        painter = QPainter(image)
        card.render(painter)
        painter.end()
        accent = QColor(*materials.accent_rgb())
        total = high = 0
        for y in range(tokens.px(8), image.height() - tokens.px(8), 3):
            for x in range(tokens.px(10), image.width() - tokens.px(10), 3):
                color = image.pixelColor(x, y)
                if color.alpha() < 200:
                    continue
                total += 1
                if color.saturationF() > 0.20 and abs(color.hue() - accent.hue()) < 20:
                    high += 1
        self.assertLessEqual(high / max(1, total), 0.20)

    # -- E1 -----------------------------------------------------------
    def test_e1_overlay_action_strip_geometry_alpha_and_hit_test(self):
        _panel, card = self._result_panel()
        content = card.image_content_rect()
        for button in (card.regenerate_button, card.folder_button):
            self.assertEqual(button.width(), tokens.METRICS['OVERLAY_BTN'])
            self.assertEqual(button.height(), tokens.METRICS['OVERLAY_BTN'])
            self.assertFalse(button.geometry().intersects(content))
            self.assertAlmostEqual(button.property('overlayAlpha'), 0.55, places=2)
            self.assertEqual(button.property('transitionMs'), tokens.MOTION['fast'])

        # 命中区仅按钮自身：点图像中心命中 thumbnail，点按钮中心命中按钮。
        image_center = card.thumbnail.mapToGlobal(card.thumbnail.rect().center())
        self.assertIs(QApplication.widgetAt(image_center), card.thumbnail)
        button = card.regenerate_button
        button_center = button.mapToGlobal(button.rect().center())
        self.assertIs(QApplication.widgetAt(button_center), button)

        # §6.2 代码契约：hover → 1.0，离开 → 0.55（不依赖 offscreen 动画帧）。
        self.app.sendEvent(button, QEvent(QEvent.Enter))
        self.assertAlmostEqual(button.property('overlayAlpha'), 1.0)
        self.app.sendEvent(button, QEvent(QEvent.Leave))
        self.assertAlmostEqual(button.property('overlayAlpha'), 0.55)

        # 键盘焦点兜底（键盘用户无法 hover）。
        button.setFocus()
        button.setProperty('focusSource', 'keyboard')
        self.app.processEvents()
        self.assertAlmostEqual(button.property('overlayAlpha'), 1.0)

    # -- E2 -----------------------------------------------------------
    def test_e2_checkbox_and_adaptive_switch_are_on_separate_rows(self):
        panel, _card = self._result_panel()
        checkbox = panel.select_all_checkbox
        label = panel.adaptive_label
        switch = panel.adaptive_switch
        self.assertFalse(checkbox.geometry().intersects(label.geometry()))
        self.assertFalse(checkbox.geometry().intersects(switch.geometry()))
        self.assertGreaterEqual(switch.geometry().top() - checkbox.geometry().bottom(),
                                tokens.SPACE['lg'])
        # 控件未删：两者仍可见且可达。
        self.assertTrue(checkbox.isVisible())
        self.assertTrue(switch.isVisible())

    # -- E3 -----------------------------------------------------------
    def test_e3_reusable_status_title_contract(self):
        panel, _card = self._result_panel()
        text = '部分完成（成功 10 / 共 11 张）'
        panel.set_status_title(text)
        self.assertEqual(panel.title_label.toolTip(), text)
        self.assertEqual(panel.title_label.font().pixelSize(),
                         tokens.FONT['subtitle'])
        panel.resize(tokens.px(320), tokens.px(400))
        flush_layout(self.app, panel)
        self.assertLessEqual(panel.title_label.sizeHint().width(), panel.width())

    @staticmethod
    def assert_completion_bar_gap(page):
        """E3 验收口径：供页面工程师在 ecommerce_page.py 所有权内直接调用。

        断言「部分完成（成功 10 / 共 11 张）」标题左、「重新生成 / 打开文件夹」
        按钮右，间隙 ≥ SPACE.md(12)，按钮 rect 完整。真实控件位于
        ui/pages/ecommerce_page.py::_setup_completion_bar，不在 fe-ecommerce
        的两个所有权文件内，故本套件不自行实例化该页面。
        """
        title = page.completion_title_label
        actions = (page.completion_regenerate_button, page.completion_open_button)
        left = min(button.geometry().left() for button in actions)
        assert left - title.geometry().right() >= tokens.SPACE['md']
        for button in actions:
            assert button.geometry().isValid()
            assert not button.isHidden()

    def test_e3_completion_bar_gap(self):
        """真实页面控件：标题左 elide + tooltip 全文，四按钮右对齐且不被压。"""
        config = ConfigManager(str(Path(self._temp.name) / 'config.json'))
        page = self._track(EcommercePage(config))
        page.resize(tokens.px(1449), tokens.px(876))
        page.show_single_creation()
        page.show()
        group = self._group(status='partial')
        group['config']['carousel_count'] = 11
        group['totals'] = dict(total=11, succeeded=10, failed=1)
        page._group = group
        page._items = {('carousel', seq): dict(kind='carousel', seq=seq,
                                               status='succeeded' if seq <= 10 else 'failed')
                       for seq in range(1, 12)}
        page._sync_right_states()
        flush_layout(self.app, page)

        title = page.completion_title_label
        full = '部分完成（成功 10 / 共 11 张）'
        self.assertEqual(title.text(), full)
        self.assertEqual(title.toolTip(), full)
        self.assertEqual(title.font().pixelSize(), tokens.FONT['subtitle'])
        self.assertFalse(title.wordWrap())
        self.assertEqual(title.sizePolicy().horizontalPolicy(), QSizePolicy.Expanding)
        # 可见文本 elide 到控件宽度以内；全文由 text()/tooltip 保留。
        self.assertLessEqual(title.fontMetrics().width(title.elidedText()), title.width())

        buttons = (page.completion_regenerate_button, page.completion_open_button,
                   page.completion_prompt_button, page.completion_preview_button)
        # 复用 fe-ecommerce 提供的可复用契约（前两个按钮 + 标题间距）。
        self.assert_completion_bar_gap(page)
        self.assertGreaterEqual(min(button.x() for button in buttons) - title.geometry().right(),
                                tokens.SPACE['md'])
        for button in buttons:
            self.assertTrue(button.geometry().isValid())
            self.assertFalse(button.isHidden())
            self.assertGreaterEqual(button.width(), button.minimumSizeHint().width())
            self.assertEqual(button.height(), tokens.METRICS['CONTROL_H'])
        self.assertEqual(len(page.completion_bar.findChildren(QAbstractButton)), 4)
        self.assertEqual([button.x() for button in buttons],
                         sorted(button.x() for button in buttons))


if __name__ == '__main__':
    unittest.main()
