"""U7-a：全部 StudioDialog 子类统一到 surface.floating 材质的回归门。

覆盖 10 个子类（history 2 / image_pickers 3 / submission 2 / match 1 /
workspace_surface 1 / workspace_page 1），逐项断言外壳 token、内容卡材质、
标题规格、按钮归一、圆角真实生效与主题联动。
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import tempfile
import unittest
from pathlib import Path

from PyQt5.QtCore import QCoreApplication, QEvent
from PyQt5.QtGui import QColor, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QPushButton

from core import i18n
from core.config_manager import ConfigManager
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui import materials
from ui.components.glass_surface import GlassSurface
from ui.components.studio_dialog import WINDOW_MARGIN, WINDOW_RADIUS
from ui.theme import apply_ui_mode
from ui.tokens import px


class _EmptyStore:
    """UsedImagePickerDialog 的最小 store 桩：无分组即空态，不触库。"""

    def list_groups(self, limit=50):
        return []

    def list_items(self, group_id):
        return []


class U7AStudioDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        i18n.set_language('zh-CN')
        apply_ui_mode('dark')
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = ConfigManager(self.root / 'config.json')
        self.config.load_config()
        from ui.main_window import MainWindow
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.resize(1400, 900)
        self.window.show()
        QTest.qWait(120)
        flush_layout(self.app, self.window)
        self.image_path = self._make_image()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        i18n.set_language('zh-CN')
        apply_ui_mode('light')
        reset_interface_scaling(self.app)
        self.temp.cleanup()

    def _make_image(self):
        path = self.root / 'u7a_ref.png'
        pixmap = QPixmap(64, 48)
        pixmap.fill(QColor('#3366CC'))
        pixmap.save(str(path))
        return path

    # -- 10 个子类的构造器（顺序即报告顺序） ---------------------------------
    def dialog_factories(self):
        from ui.components.history_dialog import DeleteHistoryDialog, PermanentDeleteDialog
        from ui.components.image_pickers import (
            GalleryPickerDialog, UrlImageDialog, UsedImagePickerDialog,
        )
        from ui.components.match_dialog import MatchDialog
        from ui.components.submission_dialog import (
            SubmissionRecoveryBatchDialog, SubmissionRecoveryDialog,
        )
        from ui.pages.workspace_page import _CancelAllDialog
        from ui.widgets.workspace_surface import ImagePreview

        parent = self.window
        return [
            ('DeleteHistoryDialog', lambda: DeleteHistoryDialog(
                [dict(status='completed', kind='image')],
                dict(file_count=1, size_bytes=1048576), parent)),
            ('PermanentDeleteDialog', lambda: PermanentDeleteDialog(2, parent)),
            ('UsedImagePickerDialog', lambda: UsedImagePickerDialog(
                parent, _EmptyStore(), max_count=6)),
            ('GalleryPickerDialog', lambda: GalleryPickerDialog(
                parent, self.config, max_count=6)),
            ('UrlImageDialog', lambda: UrlImageDialog(
                parent, self.root / 'cache', max_count=6)),
            ('SubmissionRecoveryDialog', lambda: SubmissionRecoveryDialog(
                parent, dict(status='submission_unknown', prompt_name='p.md'))),
            ('SubmissionRecoveryBatchDialog', lambda: SubmissionRecoveryBatchDialog(
                [dict(status='submission_unknown', prompt_name='a.md'),
                 dict(status='failed', prompt_name='b.md')], parent)),
            ('MatchDialog', lambda: MatchDialog(
                parent, lambda *a: None, self.config, [], [])),
            ('ImagePreview', lambda: ImagePreview(str(self.image_path), parent)),
            ('_CancelAllDialog', lambda: _CancelAllDialog(parent)),
        ]

    def open_dialog(self, factory):
        dialog = factory()
        dialog.show()
        QTest.qWait(220)
        flush_layout(self.app, dialog)
        return dialog

    def close_dialog(self, dialog):
        dialog.close()
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    # -- 外壳断言 -----------------------------------------------------------
    def assert_floating_shell(self, name, dialog):
        self.assertEqual(WINDOW_RADIUS, 20, name)
        self.assertEqual(dialog._window_radius, WINDOW_RADIUS, name)
        self.assertEqual(dialog._window_margin, px(WINDOW_MARGIN), name)
        self.assertEqual(dialog._window_margin, px(16), name)

        self.assertIsInstance(dialog.body, GlassSurface, name)
        self.assertEqual(dialog.body.objectName(), 'studioDialogBody', name)
        self.assertEqual(dialog.body._radius, px(16), name)
        self.assertFalse(dialog.body._floating, name)
        self.assertFalse(dialog.body._refraction, name)
        self.assertIsNone(dialog.body.graphicsEffect(), name)

        self.assertEqual(dialog.header.height(), px(48), name)
        self.assertGreaterEqual(dialog.header.title_label.font().pixelSize(), px(18), name)
        self.assertTrue(dialog.header.title_label.font().bold(), name)
        self.assertEqual(dialog.header.close_button.accessibleName(), '关闭', name)
        self.assertEqual((dialog.header.close_button.width(),
                          dialog.header.close_button.height()), (px(32), px(32)), name)

        buttons = dialog.findChildren(QPushButton)
        self.assertTrue(buttons, name)
        for button in buttons:
            self.assertGreaterEqual(button.minimumHeight(), px(32),
                                    (name, button.text(), button.minimumHeight()))

    def assert_rounded_paint(self, name, dialog):
        """圆角真实生效：四角近透明、中心不透明。"""
        pixmap = dialog.grab()
        self.assertFalse(pixmap.isNull(), name)
        image = pixmap.toImage()
        width, height = image.width(), image.height()
        self.assertGreater(width, 200, name)
        self.assertGreater(height, 120, name)

        def alpha(x, y):
            # QColor(int) 会丢弃 alpha，必须用 fromRgba。
            return QColor.fromRgba(image.pixel(x, y)).alpha()

        corner_alpha = max(alpha(0, 0), alpha(width - 1, 0),
                           alpha(0, height - 1), alpha(width - 1, height - 1))
        center_alpha = alpha(width // 2, height // 2)
        # 圆角外应透明；32px 模糊环带被窗边裁切后仍会落在四角留下极淡墨色，
        # 因此四角以「几乎透明」为界（<= 12/255），中心必须是实体内容卡。
        self.assertLessEqual(corner_alpha, 12, (name, corner_alpha))
        self.assertGreater(center_alpha, 200, (name, center_alpha))

    # -- 用例 ---------------------------------------------------------------
    def test_all_studio_dialogs_use_surface_floating_shell(self):
        factories = self.dialog_factories()
        self.assertEqual(len(factories), 10, [name for name, _ in factories])
        for name, factory in factories:
            with self.subTest(dialog=name):
                dialog = self.open_dialog(factory)
                try:
                    self.assert_floating_shell(name, dialog)
                finally:
                    self.close_dialog(dialog)

    def test_all_studio_dialogs_render_rounded_float_in_both_themes(self):
        factories = self.dialog_factories()
        for name, factory in factories:
            for mode in ('dark', 'light'):
                with self.subTest(dialog=name, theme=mode):
                    apply_ui_mode(mode)
                    dialog = self.open_dialog(factory)
                    try:
                        self.assert_rounded_paint(name, dialog)
                    finally:
                        self.close_dialog(dialog)
            apply_ui_mode('dark')

    def test_floating_fill_follows_theme_and_shell_repaints(self):
        apply_ui_mode('dark')
        dark = materials.floating_fill()
        dark_rgba = (dark.red(), dark.green(), dark.blue(), dark.alpha())
        dialog = self.open_dialog(self.dialog_factories()[8][1])  # ImagePreview：轻量且必有内容
        try:
            apply_ui_mode('light')
            light = materials.floating_fill()
            light_rgba = (light.red(), light.green(), light.blue(), light.alpha())
            self.assertNotEqual(dark_rgba, light_rgba)
            # 主题切换后外壳仍可绘制且不抛异常。
            pixmap = dialog.grab()
            self.assertFalse(pixmap.isNull())
            self.assertGreater(QColor.fromRgba(pixmap.toImage().pixel(
                pixmap.width() // 2, pixmap.height() // 2)).alpha(), 200)
            apply_ui_mode('dark')
            self.assertFalse(dialog.grab().isNull())
        finally:
            self.close_dialog(dialog)

    def test_normalize_is_idempotent_and_keeps_larger_specs(self):
        dialog = self.open_dialog(lambda: self._recovery_dialog())
        try:
            buttons = dialog.findChildren(QPushButton)
            self.assertTrue(buttons)
            # 恢复弹窗的 34px 按钮不被压低。
            self.assertGreaterEqual(dialog.cancelButton.minimumHeight(), px(34))
            self.assertGreaterEqual(dialog.yesButton.minimumHeight(), px(34))
            before = [(b.minimumWidth(), b.minimumHeight()) for b in buttons]
            dialog._normalize_dialog_controls()
            dialog._normalize_dialog_controls()
            after = [(b.minimumWidth(), b.minimumHeight()) for b in buttons]
            self.assertEqual(before, after)
        finally:
            self.close_dialog(dialog)

    def _recovery_dialog(self):
        from ui.components.submission_dialog import SubmissionRecoveryDialog
        return SubmissionRecoveryDialog(
            self.window, dict(status='submission_unknown', prompt_name='p.md'))


if __name__ == '__main__':
    unittest.main()
