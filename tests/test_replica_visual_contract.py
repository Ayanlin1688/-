"""Regression checks for the replica screens' visible layout contract."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtWidgets import QApplication, QAbstractButton, QLabel
from PyQt5.QtTest import QTest

from core.config_manager import ConfigManager
from core.i18n import set_language
from core.model_catalog import _record_from_upstream
from core.replica_repository import ReplicaRepository
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui.pages.replica_page import ReplicaPage


def _catalog():
    names = ('MiniMax-H3', 'video-v2', 'video-v2-480P（按秒计费）',
             'video-v3', 'video-v3-480p', 'video-v3-flash-480p',
             'video-v3-flash-720p', 'muse', 'muse（按秒计费）',
             'wan-3-480', 'wan-3.0', 'seedance-2.5')
    return {name: _record_from_upstream(dict(
        id=name, supported_endpoint_types=['openai-video'])) for name in names}


class ReplicaVisualContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('zh-CN')
        reset_interface_scaling(self.app)
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = ConfigManager(self.root / 'config.json')
        controller = Mock()
        controller.snapshot_for.return_value = _catalog()
        self.config.model_catalog_controller = controller
        self.repository = ReplicaRepository(self.root / 'replica.sqlite3')
        self.service = Mock()
        self.service.recover.return_value = []
        self.media_patch = patch('ui.pages.replica_page.QMediaPlayer', None)
        self.media_patch.start()
        self.page = ReplicaPage(self.config, repository=self.repository, service=self.service)
        self.page.resize(1366, 900)
        self.page.show()
        self.page._poll_timer.stop()
        flush_layout(self.app, self.page)

    def tearDown(self):
        self.page.shutdown_workers()
        self.page.close()
        self.page.deleteLater()
        self.app.processEvents()
        self.media_patch.stop()
        self.temp.cleanup()
        reset_interface_scaling(self.app)
        set_language('zh-CN')

    def _create_projects(self, count):
        projects = []
        for index in range(count):
            projects.append(self.repository.create(
                title=f'视觉契约项目 {index + 1}',
                prompt='保留参考视频的动作和镜头节奏',
                language='zh-CN'))
        self.page.refresh_projects()
        flush_layout(self.app, self.page)
        return projects

    def test_project_card_shows_four_visible_actions_and_full_timestamp(self):
        self._create_projects(1)
        card = self.page._card_widgets[0]
        flush_layout(self.app, card)

        self.assertIsNone(
            card._actions_host.graphicsEffect(),
            '操作行不能套在卡片阴影效果里的透明度效果中')
        visible = {button.objectName(): button for button in
                   card._actions_host.findChildren(QAbstractButton) if button.isVisible()}
        self.assertEqual(
            set(visible),
            {'replicaCardContinue', 'replicaCardOpen',
             'replicaCardArchive', 'replicaCardDelete'})
        self.assertEqual(visible['replicaCardContinue'].text(), '继续制作')
        self.assertEqual(visible['replicaCardOpen'].toolTip(), '下载结果视频')
        self.assertEqual(visible['replicaCardArchive'].toolTip(), '归档项目')
        self.assertEqual(visible['replicaCardDelete'].toolTip(), '删除')
        time_label = card.findChild(QLabel, 'replicaProjectTime')
        self.assertIsNotNone(time_label)
        self.assertGreaterEqual(len(time_label.text()), 19, time_label.text())
        self.assertLessEqual(time_label.y() + time_label.height(), card._actions_host.y())
        self.assertLessEqual(card._actions_host.x(), 20)
        self.assertLessEqual(card.height(), 250)
        self.assertFalse(card.findChild(QLabel, 'replicaProjectShots').isVisible())
        self.assertFalse(card.findChild(QLabel, 'replicaProjectStatus').isVisible())

    def test_project_cards_reflow_to_five_columns_at_wide_size(self):
        self._create_projects(5)
        self.page.resize(1720, 980)
        self.page._reflow()
        QTest.qWait(160)
        flush_layout(self.app, self.page)
        # 末行不足列数时会居中，不能用“所有卡片 x 坐标去重”当列数；
        # 取第一行的卡片数作为实际列数。
        wide_rows = {}
        for card in self.page._card_widgets:
            wide_rows.setdefault(card.geometry().y(), []).append(card)
        wide_columns = len(wide_rows[min(wide_rows)])
        self.assertEqual(wide_columns, 5)

        self.page.resize(1120, 820)
        self.page._reflow()
        QTest.qWait(160)
        flush_layout(self.app, self.page)
        narrow_rows = {}
        for card in self.page._card_widgets:
            narrow_rows.setdefault(card.geometry().y(), []).append(card)
        narrow_columns = len(narrow_rows[min(narrow_rows)])
        self.assertLess(narrow_columns, wide_columns)
        self.assertLessEqual(narrow_columns, 4)

    def test_history_items_keep_full_card_height_and_actions(self):
        project = self.repository.create(
            title='历史视觉项目', status='processing', task_id='task-visual-001',
            last_progress=10, language='zh-CN')
        for index in range(2):
            self.repository.create(title=f'其他历史项目 {index + 1}', status='succeeded',
                                   last_progress=100, language='zh-CN')
        self.page._show_history_page()
        flush_layout(self.app, self.page)

        self.assertEqual(self.page.history_list.count(), 3)
        item = next(self.page.history_list.item(index)
                    for index in range(self.page.history_list.count())
                    if self.page.history_list.item(index).data(Qt.UserRole) == project['id'])
        widget = self.page.history_list.itemWidget(item)
        self.assertIsNotNone(widget)
        self.assertGreater(item.sizeHint().height(), 80)
        self.assertLess(item.sizeHint().height(), 180)
        self.assertGreater(widget.height(), 80)
        self.assertGreater(self.page.history_list.height(), 350)
        self.assertEqual(item.text(), '')
        self.assertIsNotNone(widget.findChild(QAbstractButton, 'replicaHistoryOpen'))
        self.assertIsNotNone(widget.findChild(QAbstractButton, 'replicaHistoryLog'))
        self.assertIn('历史视觉项目', widget.findChild(QLabel, 'replicaHistoryProjectTitle').text())
        self.assertNotIn('[Circular]', widget.accessibleDescription())
        self.assertTrue(self.page.history_title.isVisible())
        self.assertEqual(self.page.history_title.text(), '复刻任务历史')
        self.assertTrue(self.page.history_subtitle.isVisible())
        model = widget.findChild(QLabel, 'replicaHistoryModel')
        self.assertIsNotNone(model)
        self.assertEqual(model.text(), 'default_seedance')
        self.assertFalse(self.page.history_tabs.drawBase())
        visible_cards = [self.page.history_list.itemWidget(self.page.history_list.item(i))
                         for i in range(self.page.history_list.count())]
        self.assertGreaterEqual(sum(card.geometry().bottom() < self.page.history_list.height()
                                    for card in visible_cards), 2)

    def test_editor_surface_has_reference_header_and_processing_controls(self):
        project = self.repository.create(title='编辑视觉项目', language='zh-CN')
        self.page.open_project(project['id'])
        self.page.resize(1366, 900)
        self.page._reflow()
        flush_layout(self.app, self.page)

        visible_texts = {label.text() for label in self.page.editor_page.findChildren(QLabel)
                         if label.isVisible()}
        self.assertIn('编辑视觉项目', visible_texts)
        self.assertEqual(self.page.editor_title_label.text(), '编辑视觉项目')
        self.assertFalse(self.page.project_title_edit.isVisible())
        self.assertTrue(any('生成复刻视频' in text and '商品图片' in text
                            for text in visible_texts))
        self.assertTrue(self.page.active_projects_button.isVisible())
        self.assertEqual(self.page.active_projects_button.text(), '进行中的项目')
        self.assertTrue(self.page.history_button.isVisible())
        self.assertEqual(self.page.history_button.text(), '历史任务')
        self.assertFalse(self.page.back_button.isVisible())
        self.assertFalse(self.page.save_button.isVisible())
        self.assertFalse(self.page.version_label.isVisible())
        self.assertIn('模型版本', visible_texts)
        self.assertIn('成功率', ' '.join(visible_texts))
        self.assertIn('开始生成复刻', self.page.generate_button.text())
        self.assertNotIn('请先选择复刻模型', visible_texts)
        for combo, expected in ((self.page.ratio_combo, '16:9'),
                                (self.page.duration_combo, '5s'),
                                (self.page.resolution_combo, '720P')):
            # qfluentwidgets.ComboBox 的占位文本保存在 _placeholderText，currentText() 此时为空。
            text = (combo.currentText().strip()
                    or str(getattr(combo, '_placeholderText', '') or '').strip())
            self.assertEqual(text, expected)
            self.assertGreaterEqual(combo.width(),
                                    combo.fontMetrics().horizontalAdvance(text) + 22,
                                    f'{text} is clipped in {combo.width()}px')
        # 参数胶囊比带标题的字段矮，WrapLayout 会在同一行内垂直居中；
        # 因此比较垂直中心而不是顶部 y。
        parameter_centers = {widget.mapTo(self.page, QPoint(0, 0)).y() + widget.height() // 2 for widget in (
            self.page.generation_action, self.page.model_field, self.page.version_field,
            self.page.parameter_capsule)}
        self.assertLessEqual(max(parameter_centers) - min(parameter_centers), 2,
                             '生成、模型、版本和参数必须在同一行')

        self.page.resize(1720, 980)
        self.page._reflow()
        flush_layout(self.app, self.page)

        columns_width = self.page.left_column.width() + self.page.right_column.width()
        self.assertGreater(columns_width, 0)
        left_ratio = self.page.left_column.width() / columns_width
        self.assertGreater(left_ratio, 0.52)
        self.assertLess(left_ratio, 0.62)

        self.repository.update(project['id'], _internal=True, status='processing',
                               task_id='task-processing-visual', last_progress=10)
        self.page.open_project(project['id'])
        flush_layout(self.app, self.page)
        self.assertTrue(self.page.check_status_button.isVisible())
        self.assertTrue(self.page.cancel_job_button.isVisible())
        self.assertEqual(self.page.progress_bar.value(), 10)

    def test_title_is_plain_text_and_still_editable_on_demand(self):
        project = self.repository.create(title='可编辑标题', language='zh-CN')
        self.page.open_project(project['id'])
        self.assertTrue(self.page.editor_title_label.isVisible())
        self.assertFalse(self.page.project_title_edit.isVisible())
        self.page._begin_title_edit(None)
        self.assertTrue(self.page.project_title_edit.isVisible())
        self.page.project_title_edit.setText('已改标题')
        self.page._finish_title_edit()
        self.assertEqual(self.repository.get(project['id'])['title'], '已改标题')
        self.assertEqual(self.page.editor_title_label.text(), '已改标题')


if __name__ == '__main__':
    unittest.main()
