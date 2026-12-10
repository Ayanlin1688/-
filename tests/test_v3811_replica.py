"""v3.8.11 爆款复刻页定向断言（A1-A5 + B1）。

口径来自 docs/review/spec-v3811-ux.md §5，数值来自 spec-v3811-visual.md /
ui/tokens.py。统一基座：offscreen + ConfigManager 临时目录 + MainWindow
1449×876 + flush_layout 沉降。
"""
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint, QRect, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QAbstractButton, QApplication, QWidget

from core.config_manager import ConfigManager
from core.i18n import set_language
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from tests.test_interface_scaling import FakeScreen
from ui import tokens
from ui.main_window import MainWindow


def _rect_in(widget, ancestor):
    """把子控件 geometry 映射到共同祖先坐标，便于跨父级比较 rect。"""
    return QRect(widget.mapTo(ancestor, QPoint(0, 0)), widget.size())


class V3811ReplicaAssertions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('zh-CN')
        reset_interface_scaling(self.app)
        self.temp = tempfile.TemporaryDirectory()
        self.patches = ExitStack()
        self.patches.enter_context(patch(
            'requests.sessions.Session.request',
            side_effect=AssertionError('v3811 fixtures must not access HTTP')))
        self.patches.enter_context(patch.object(MainWindow, '_check_updates'))
        if sys.platform == 'win32':
            self.patches.enter_context(patch(
                'qframelesswindow.windows.win32gui.SetWindowPos'))
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.config.config['appearance']['reduce_motion'] = True
        self.config.config['appearance']['ui_scale'] = '1.0'
        self.config.save_config()
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.resize(1449, 876)
        self.window.show()
        self.window._on_screen_changed(FakeScreen())
        flush_layout(self.app, self.window)
        self.page = self.window.replica_page
        self.page._poll_timer.stop()
        self.window.switchTo(self.page)
        flush_layout(self.app, self.window)

    def tearDown(self):
        self.page.shutdown_workers(wait_ms=1)
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.patches.close()
        self.temp.cleanup()
        reset_interface_scaling(self.app)
        set_language('zh-CN')

    def _open_editor(self):
        self.page.new_project()
        flush_layout(self.app, self.window)
        return self.page.materials_card

    @staticmethod
    def _buttons(parent, text=None):
        buttons = parent.findChildren(QAbstractButton)
        if text is None:
            return buttons
        return [button for button in buttons if button.text() == text]

    # -- A1 -------------------------------------------------------------
    def test_a1_dropzones_share_top_and_height_and_sync_label_is_in_footer(self):
        card = self._open_editor()
        left = _rect_in(self.page.video_drop, card)
        right = _rect_in(self.page.images_box, card)
        self.assertLessEqual(abs(left.y() - right.y()), tokens.BASELINE_TOL,
                             (left, right))
        self.assertEqual(left.height(), tokens.METRICS['DROPZONE_H'])
        self.assertEqual(right.height(), tokens.METRICS['DROPZONE_H'])
        # 注记必须落在表头行内（dropzone 顶边之上），不再下推盒体。
        note = _rect_in(self.page.product_label, card)
        self.assertLessEqual(note.bottom(), right.y() + 1)
        # 同步说明进 footer 右侧：与标题不相交、水平间隙 ≥CONTENT_INSET。
        sync = _rect_in(self.page.materials_sync_label, card)
        title = _rect_in(self.page.materials_title, card)
        self.assertFalse(sync.intersects(title), (sync, title))
        self.assertGreaterEqual(sync.left() - title.right(), tokens.METRICS['CONTENT_INSET'])
        self.assertLessEqual(abs(card.rect().right() - sync.right()
                                 - tokens.METRICS['CONTENT_INSET']), tokens.METRICS['INSET_TOL'])

    # -- A2 -------------------------------------------------------------
    def test_a2_single_clickable_entry_per_upload_action(self):
        self._open_editor()
        self.assertEqual(len(self._buttons(self.page.video_drop, '手动上传')), 1)
        self.assertEqual(len(self._buttons(self.page.images_box, '添加图片')), 1)
        self.assertEqual(len(self._buttons(self.page.editor_page, '手动上传')), 1)
        self.assertEqual(len(self._buttons(self.page.editor_page, '添加图片')), 1)
        # 两个 URL 行各自保留一个「导入」。
        self.assertEqual(len(self._buttons(self.page.editor_page, '导入')), 2)
        for button in (self.page.choose_video_button, self.page.add_images_button):
            self.assertEqual(button.height(), tokens.METRICS['CONTROL_H'])
        # 保留入口仍在盒内，距盒底 CONTENT_INSET（A2 几何口径）。
        for box, button in ((self.page.video_drop, self.page.choose_video_button),
                            (self.page.images_box, self.page.add_images_button)):
            gap = box.rect().bottom() - button.geometry().bottom()
            # dashed 1.5px 边框会让外缘多出 ~2px，按 INSET_TOL 判定。
            self.assertLessEqual(abs(gap - tokens.METRICS['CONTENT_INSET']), tokens.METRICS['INSET_TOL'],
                                 (box.objectName(), box.rect().getRect(),
                                  button.text(), button.geometry().getRect()))

    # -- A3 -------------------------------------------------------------
    def test_a3_url_rows_align_with_dropzones_and_import_button_is_fixed(self):
        card = self._open_editor()
        vzone = _rect_in(self.page.video_drop, card)
        izone = _rect_in(self.page.images_box, card)
        vrow = _rect_in(self.page.video_url_row, card)
        irow = _rect_in(self.page.image_url_row, card)
        self.assertLessEqual(abs(vrow.left() - vzone.left()), tokens.METRICS['INSET_TOL'])
        self.assertLessEqual(abs(vrow.right() - vzone.right()), tokens.METRICS['INSET_TOL'])
        self.assertLessEqual(abs(irow.left() - izone.left()), tokens.METRICS['INSET_TOL'])
        self.assertLessEqual(abs(irow.right() - izone.right()), tokens.METRICS['INSET_TOL'])
        self.assertEqual(vrow.height(), tokens.METRICS['CONTROL_H'])
        self.assertEqual(irow.height(), tokens.METRICS['CONTROL_H'])
        self.assertLessEqual(abs(vrow.bottom() - irow.bottom()), tokens.BASELINE_TOL)
        for edit, button, row in ((self.page.video_url_edit, self.page.video_url_button, vrow),
                                  (self.page.images_url_edit, self.page.images_url_button, irow)):
            self.assertEqual(button.width(), tokens.METRICS['URL_BTN_W'])
            brect = _rect_in(button, card)
            erect = _rect_in(edit, card)
            self.assertLessEqual(abs(brect.left() - erect.right()
                                     - tokens.SPACE['sm']), tokens.METRICS['INSET_TOL'])
            self.assertLessEqual(brect.right(), row.right())
            self.assertGreaterEqual(brect.top(), row.top())

    # -- A4 -------------------------------------------------------------
    def test_a4_combos_keep_token_min_widths_and_full_id_tooltip(self):
        self._open_editor()
        self.assertGreaterEqual(self.page.model_combo.minimumWidth(),
                                tokens.METRICS['COMBO_MIN_W_MODEL'])
        self.assertGreaterEqual(self.page.version_combo.minimumWidth(),
                                tokens.METRICS['COMBO_MIN_W'])
        model_id = 'video-v3-flash-720p'
        self.page.model_combo.addItem(model_id, userData=model_id)
        self.page.model_combo.setCurrentIndex(self.page.model_combo.count() - 1)
        self.assertEqual(self.page.model_combo.toolTip(), model_id)
        self.assertEqual(self.page.version_value.toolTip(), model_id)
        self.assertNotIn('…', self.page.version_value.toolTip())

    # -- A5 -------------------------------------------------------------
    def test_a5_prompt_heading_and_note_share_baseline(self):
        self._open_editor()
        card = self.page.prompt_card
        title = _rect_in(self.page.prompt_title, card)
        note = _rect_in(self.page.prompt_hint_label, card)
        self.assertLessEqual(abs(title.bottom() - note.bottom()), tokens.BASELINE_TOL,
                             (title, note))
        self.assertLessEqual(abs(card.rect().right() - note.right()
                                 - tokens.METRICS['CONTENT_INSET']), tokens.METRICS['INSET_TOL'])

    # -- B1 -------------------------------------------------------------
    def test_b1_selected_state_never_changes_action_button_snapshot(self):
        self.page.repository.create(title='选中态样例')
        self.page.show_projects()
        flush_layout(self.app, self.window)
        card = self.page._card_widgets[0]
        host = card.findChild(QWidget, 'replicaCardActions')
        self.assertIsNotNone(host)

        def snap():
            result = []
            for button in host.findChildren(QAbstractButton):
                effect = button.graphicsEffect()
                opacity = round(effect.opacity(), 4) if effect is not None else 1.0
                rect = button.geometry().getRect()
                result.append((button.text(), button.objectName(), button.isEnabled(),
                               opacity, button.isVisible(), rect))
            return tuple(result)

        before = snap()
        self.assertGreaterEqual(len(before), 4)
        card.setChecked(True)
        flush_layout(self.app, self.window)
        after = snap()
        self.assertEqual(before, after)
        for left, right in zip(before, after):
            for a, b in zip(left[5], right[5]):
                self.assertLessEqual(abs(a - b), tokens.BASELINE_TOL)
            self.assertEqual(left[2], right[2])
            self.assertEqual(left[3], right[3])
            self.assertEqual(left[4], right[4])
            self.assertTrue(left[4])
        self.assertTrue(card.isChecked())
        card.setChecked(False)
        self.assertFalse(card.isChecked())
        self.assertEqual(snap(), before)


if __name__ == '__main__':
    unittest.main()
