"""Offline UI coverage for native replica project operations."""
import os
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QCoreApplication, QEvent, QSize
from PyQt5.QtGui import QImage
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QAbstractButton, QLineEdit, QMessageBox

from core.config_manager import ConfigManager
from core.i18n import set_language
from core.model_catalog import _record_from_upstream
from core.replica_repository import ReplicaRepository
from core.replica_submission import ReplicaService
from core.skill_registry import Skill
from core.version import APP_VERSION
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui.pages.replica_page import ReplicaPage
from ui.pages import replica_page
from ui.scaling import apply_interface_scale
from ui.tokens import px


def replica_catalog():
    names = ('MiniMax-H3', 'video-v2', 'video-v2-480P（按秒计费）',
             'video-v3', 'video-v3-480p', 'video-v3-flash-480p',
             'video-v3-flash-720p', 'muse', 'muse（按秒计费）',
             'wan-3-480', 'wan-3.0', 'seedance-2.5',
             'video-v3-特价版', 'video-v1', 'grok-imagine-1.5-video')
    return {name: _record_from_upstream(dict(id=name, supported_endpoint_types=['openai-video']))
            for name in names}


class ReplicaPageTests(unittest.TestCase):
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
        controller.snapshot_for.return_value = replica_catalog()
        self.config.model_catalog_controller = controller
        self.repository = ReplicaRepository(self.root / 'replica.sqlite3')
        self.service = Mock()
        self.service.recover.return_value = []
        self.media_patch = patch('ui.pages.replica_page.QMediaPlayer', None)
        self.media_patch.start()
        self.page = ReplicaPage(self.config, repository=self.repository, service=self.service)
        self.page.resize(1366, 768)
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

    def _new(self):
        self.page.new_project()
        self.page.model_combo.setCurrentText('video-v3')
        flush_layout(self.app, self.page)
        return self.page.current_project_id

    def _materials(self):
        video = self.root / 'reference.mp4'
        video.write_bytes(b'local video fixture')
        image_paths = []
        for index in range(3):
            path = self.root / f'product-{index}.png'
            image = QImage(80, 60, QImage.Format_RGB32)
            image.fill(0xFFF0F0F0 + index)
            self.assertTrue(image.save(str(path)))
            image_paths.append(str(path))
        self.page._accept_video([str(video)])
        self.page.add_product_images(image_paths)
        return video, image_paths

    def _wait_worker(self):
        deadline = time.monotonic() + 4
        while self.page.has_active_tasks() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertFalse(self.page.has_active_tasks())

    def test_new_save_continue_search_and_state_filter(self):
        identity = self._new()
        self.page.project_title_edit.setText('橙色水杯')
        self.page.prompt_edit.setPlainText('保留参考视频的节奏')
        self.page.notes_edit.setPlainText('商品颜色与原图一致')
        self.page.save_project()
        self.page.show_projects()
        self.page.search_edit.setText('水杯')
        self.assertEqual(len(self.page._card_widgets), 1)
        self.page.search_edit.setText('不存在')
        self.assertEqual(len(self.page._card_widgets), 0)
        self.page.search_edit.clear()
        self.page.status_filter.setCurrentIndex(self.page.status_filter.findData('succeeded'))
        self.assertEqual(len(self.page._card_widgets), 0)
        self.page.status_filter.setCurrentIndex(0)
        self.page.open_project(identity)
        self.assertEqual(self.page.project_title_edit.text(), '橙色水杯')
        self.assertEqual(self.page.prompt_edit.toPlainText(), '保留参考视频的节奏')
        self.assertEqual(self.page.notes_edit.toPlainText(), '商品颜色与原图一致')
        self.assertEqual(self.repository.get(identity)['language'], 'zh-CN')

    def test_model_filter_and_dynamic_parameter_choices(self):
        self._new()
        models = {self.page.model_combo.itemData(i) for i in range(self.page.model_combo.count())}
        # 首位是「请选择模型」占位项（userData=''），不替用户默认选中模型。
        self.assertIn('', models)
        self.assertEqual(models - {''}, {'MiniMax-H3', 'video-v2', 'video-v2-480P（按秒计费）',
                                         'video-v3', 'video-v3-480p', 'video-v3-flash-480p',
                                         'video-v3-flash-720p', 'wan-3-480', 'video-v3-特价版', 'seedance-2.5'})
        self.assertEqual(self.page.model_combo.findData('wan-3.0'), -1)
        self.page.model_combo.setCurrentText('seedance-2.5')
        self.assertIn('协议待确认', self.page.model_hint.text())
        self.assertFalse(self.page.generate_button.isEnabled())
        self.page.model_combo.setCurrentText('wan-3-480')
        self.assertEqual([self.page.duration_combo.itemData(i) for i in range(self.page.duration_combo.count())], list(range(5, 31)))
        self.assertEqual(self.page.duration_combo.currentData(), 5)
        self.assertEqual(self.page.resolution_combo.currentData(), '480p')
        self.page.model_combo.setCurrentText('MiniMax-H3')
        self.assertIn('7000', self.page.prompt_count_label.text())
        self.page.model_combo.setCurrentText('video-v3')
        self.assertIn('20000', self.page.prompt_count_label.text())

    def test_wan480_catalog_entry_is_selectable_with_exact_v3_parameter_choices(self):
        identity = self._new()
        wan_index = self.page.model_combo.findData('wan-3-480')
        self.assertGreaterEqual(wan_index, 0)
        self.assertTrue(self.page.model_combo.items[wan_index].isEnabled)
        self.page.model_combo.setCurrentIndex(wan_index)
        flush_layout(self.app, self.page)

        self.assertEqual(self.page.model_combo.currentText(), 'wan-3-480')
        self.assertNotIn('协议待确认', self.page.model_combo.itemText(wan_index))
        self.assertNotIn('协议待确认', self.page.model_hint.text())
        self.assertFalse(self.page.generate_button.isEnabled())
        self._materials()
        self.page.prompt_edit.setPlainText('按照参考视频复刻商品展示')
        self.assertTrue(self.page.generate_button.isEnabled())
        self.assertEqual(
            [self.page.duration_combo.itemData(i) for i in range(self.page.duration_combo.count())],
            list(range(5, 31)),
        )
        self.assertEqual(
            [self.page.resolution_combo.itemData(i) for i in range(self.page.resolution_combo.count())],
            ['480p'],
        )
        self.assertEqual(
            [self.page.ratio_combo.itemData(i) for i in range(self.page.ratio_combo.count())],
            ['16:9', '9:16', '1:1'],
        )
        for duration in (5, 30):
            with self.subTest(duration=duration):
                self.page.duration_combo.setCurrentIndex(self.page.duration_combo.findData(duration))
                self.page.save_project()
                self.page.open_project(identity)
                self.assertEqual(self.page.duration_combo.currentData(), duration)
                self.assertEqual(self.page.resolution_combo.currentData(), '480p')
                self.assertEqual(self.repository.get(identity)['model'], 'wan-3-480')
                self.assertEqual(self.repository.get(identity)['duration'], duration)

        self.assertEqual(self.page.model_combo.findData('wan-3.0'), -1)
        self.service.submit.assert_not_called()

    def test_generation_readiness_explains_missing_inputs_and_keeps_version_read_only(self):
        self._new()
        self.assertEqual(self.page.version_label.text(), f'v{APP_VERSION}')
        self.assertFalse(self.page.generate_button.isEnabled())
        self.assertIn('商品图', self.page.generate_hint.text())
        self.assertEqual(self.page.generate_button.toolTip(), self.page.generate_hint.text())
        self._materials()
        self.assertFalse(self.page.generate_button.isEnabled())
        self.assertIn('复刻要求', self.page.generate_hint.text())
        self.page.prompt_edit.setPlainText('复刻镜头节奏和商品展示动作')
        self.assertTrue(self.page.generate_button.isEnabled())
        self.assertFalse(self.page.generate_hint.isVisible())
        self.page.reference_video_path = ''
        self.page._update_editable()
        self.assertFalse(self.page.generate_button.isEnabled())
        self.assertIn('参考视频', self.page.generate_hint.text())
        self.service.submit.assert_not_called()

    def test_history_entry_saves_current_project_before_navigation(self):
        identity = self._new()
        self.page.prompt_edit.setPlainText('从编辑器进入统一任务历史')
        navigated = Mock()
        self.page.navigate_history.connect(navigated)
        self.page.history_button.click()
        navigated.assert_called_once_with()
        self.assertEqual(self.repository.get(identity)['prompt'], '从编辑器进入统一任务历史')
        self.assertEqual(self.page.current_project_id, identity)

    def test_model_labels_and_tooltips_are_exact_ids_after_catalog_refresh(self):
        self._new()
        snapshot = replica_catalog()
        snapshot['video-v3']['pricing_text'] = '测试计费信息'
        snapshot['video-v3']['display_name'] = '用于测试的显示名称'
        self.page.set_catalog(snapshot)
        placeholder_index = self.page.model_combo.findData('')
        self.assertGreaterEqual(placeholder_index, 0)
        self.assertEqual(self.page.model_combo.itemText(placeholder_index), '请选择模型')
        for index in range(self.page.model_combo.count()):
            with self.subTest(model=self.page.model_combo.itemData(index)):
                model = self.page.model_combo.itemData(index)
                if model == '':
                    continue
                self.assertEqual(self.page.model_combo.itemText(index), model)
                self.assertNotIn(' · ', self.page.model_combo.itemText(index))
                self.assertNotIn('计费未提供', self.page.model_combo.itemText(index))
                self.assertNotIn('协议待确认', self.page.model_combo.itemText(index))
                self.page.model_combo.setCurrentIndex(index)
                self.assertEqual(self.page.model_combo.toolTip(), model)
        self.page.model_combo.setCurrentText('video-v3-flash-720p')
        self.page.retranslate_ui()
        self.assertEqual(self.page.model_combo.currentText(), 'video-v3-flash-720p')
        self.assertEqual(self.page.model_combo.itemText(
            self.page.model_combo.currentIndex()), 'video-v3-flash-720p')
        self.assertEqual(self.page.resolution_combo.currentData(), '720p')

    def test_removed_wan_project_keeps_materials_and_requires_explicit_model_reselection(self):
        identity = self._new()
        self._materials()
        self.page.prompt_edit.setPlainText('保留镜头节奏与商品纹理')
        self.page.notes_edit.setPlainText('保留原项目备注')
        self.page.save_project()
        self.page.show_projects()
        self.repository.update(identity, model='wan-3.0', ratio='1:1', duration=20,
                               resolution='720p')
        before = self.repository.get(identity)
        self.page.open_project(identity)
        self.assertEqual(self.page.model_combo.findData('wan-3.0'), -1)
        self.assertEqual(self.page.model_combo.currentIndex(), -1)
        self.assertEqual(self.page.model_hint.text(), '该模型已不再支持，请重新选择模型')
        self.assertFalse(self.page.generate_button.isEnabled())
        self.assertEqual(self.page.product_images, before['product_images'])
        self.assertEqual(self.page.reference_video_path, before['reference_video_path'])
        self.assertEqual(self.page.prompt_edit.toPlainText(), before['prompt'])
        self.assertEqual(self.page.notes_edit.toPlainText(), before['notes'])
        self.page.save_project()
        self.page.set_catalog(replica_catalog())
        self.assertEqual(self.page.model_combo.currentIndex(), -1)
        self.assertEqual(self.page.model_combo.findData('wan-3.0'), -1)
        self.page.retranslate_ui()
        self.assertEqual(self.page.model_combo.currentIndex(), -1)
        self.assertEqual(self.page.model_combo.findData('wan-3.0'), -1)
        self.assertEqual(self.page.model_hint.text(), '该模型已不再支持，请重新选择模型')
        self.page.submit_generation()
        self.service.submit.assert_not_called()
        self.assertEqual(self.page.message_label.text(), '该模型已不再支持，请重新选择模型')
        for key in ('model', 'ratio', 'duration', 'resolution', 'product_images',
                    'reference_video_path', 'prompt', 'notes'):
            self.assertEqual(self.repository.get(identity)[key], before[key])
        self.page.model_combo.setCurrentText('wan-3-480')
        self.assertTrue(self.page.generate_button.isEnabled())
        self.assertEqual(self.page.resolution_combo.currentData(), '480p')
        self.page.save_project()
        self.assertEqual(self.repository.get(identity)['model'], 'wan-3-480')
        self.assertEqual(self.repository.get(identity)['product_images'], before['product_images'])

    def test_project_card_model_field_uses_original_id(self):
        model = 'video-v2-480P（按秒计费）'
        self.repository.create(title='模型名称展示', model=model)
        self.page.refresh_projects()
        labels = self.page._card_widgets[0].findChildren(replica_page.QLabel)
        matching = [label for label in labels if label.text() == model]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].toolTip(), model)

    def test_submitted_removed_wan_project_keeps_snapshot_without_dropdown_entry(self):
        project = self.repository.create(title='旧版已提交项目', model='wan-3.0',
                                         prompt='已提交的复刻要求', ratio='1:1',
                                         duration=20, resolution='720p')
        self.repository.update(project['id'], _internal=True, status='processing',
                               task_id='historical-wan-task')
        self.page.open_project(project['id'])
        self.page.set_catalog(replica_catalog())
        self.page.retranslate_ui()
        self.assertEqual(self.page.model_combo.findData('wan-3.0'), -1)
        self.assertEqual(self.page.model_combo.currentIndex(), -1)
        self.assertEqual(self.page.model_hint.text(), '该模型已不再支持，请重新选择模型')
        self.assertFalse(self.page.model_combo.isEnabled())
        self.assertFalse(self.page.generate_button.isEnabled())
        self.assertEqual(self.page.duration_combo.currentData(), 20)
        self.assertEqual(self.page.ratio_combo.currentData(), '1:1')
        self.assertEqual(self.page.resolution_combo.currentData(), '720p')
        self.assertIn('historical-wan-task', self.page.task_id_label.text())
        self.page.submit_generation()
        self.service.submit.assert_not_called()
        self.assertEqual(self.repository.get(project['id'])['model'], 'wan-3.0')

    def test_prompt_unicode_count_overflow_preserves_text_and_prevents_submission(self):
        self._new()
        self._materials()
        self.page.model_combo.setCurrentText('MiniMax-H3')
        self.page.prompt_edit.setPlainText('中文🙂\n')
        self.assertIn('4 / 7000', self.page.prompt_count_label.text())
        text = '中' * 7001
        self.page.prompt_edit.setPlainText(text)
        self.assertEqual(self.page.prompt_edit.toPlainText(), text)
        self.assertIn('已超过', self.page.prompt_limit_hint.text())
        self.assertFalse(self.page.generate_button.isEnabled())
        self.assertIn('7000', self.page.generate_hint.text())
        self.page.submit_generation()
        self.assertIn('7000', self.page.message_label.text())
        self.service.submit.assert_not_called()

    def test_material_copy_order_removal_and_video_metadata(self):
        identity = self._new()
        video, sources = self._materials()
        paths = list(self.page.product_images)
        self.assertTrue(all(Path(path).is_file() for path in paths))
        self.assertNotEqual(paths, sources)
        self.page.move_product_image(0, 1)
        self.assertEqual(self.page.product_images, [paths[1], paths[0], paths[2]])
        self.page.remove_product_image(1)
        self.assertEqual(self.repository.get(identity)['product_images'], [paths[1], paths[2]])
        self.page.reference_preview._resolution = QSize(1920, 1080)
        self.page.reference_preview._duration_changed(45000)
        self.assertIn('00:45', self.page.reference_preview.metadata.text())
        self.assertIn('1920 × 1080', self.page.reference_preview.metadata.text())
        self.assertTrue(video.is_file())
        self.assertTrue(all(Path(path).is_file() for path in sources))

    def test_dynamic_materials_and_project_cards_keep_single_scale_after_rebuild(self):
        identity = self._new()
        apply_interface_scale(self.app, self.app.primaryScreen(), extra_scale=0.75)
        self._materials()
        paths = list(self.page.product_images)

        def assert_material_sizes():
            flush_layout(self.app, self.page)
            for frame in self.page._image_widgets:
                preview = frame.layout().itemAt(0).widget()
                self.assertEqual(preview.minimumHeight(), px(105))
                self.assertEqual(preview.maximumHeight(), px(105))
                self.assertEqual(preview.iconSize(), QSize(px(70), px(70)))
                arrows = [button for button in frame.findChildren(QAbstractButton)
                          if button.text() in ('←', '→')]
                self.assertEqual(len(arrows), 2)
                for button in arrows:
                    self.assertEqual(button.minimumWidth(), px(34))
                    self.assertEqual(button.maximumWidth(), px(34))

        assert_material_sizes()
        self.page.move_product_image(0, 1)
        self.assertEqual(self.page.product_images, [paths[1], paths[0], paths[2]])
        assert_material_sizes()

        for scale in (1.25, 0.75):
            with self.subTest(scale=scale):
                apply_interface_scale(self.app, self.app.primaryScreen(), extra_scale=scale)
                self.page.open_project(identity)
                assert_material_sizes()
                self.page.show_projects()
                flush_layout(self.app, self.page)
                card = self.page._card_widgets[0]
                self.assertEqual(card.minimumHeight(), px(210))
                self.assertEqual(card.maximumHeight(), px(240))
                self.assertEqual(card.prompt_summary.maximumHeight(), px(42))
                self.assertFalse(self.page.empty_label.isVisible())
        self.assertEqual(self.repository.get(identity)['product_images'],
                         [paths[1], paths[0], paths[2]])
        self.service.submit.assert_not_called()

    def test_missing_materials_and_upload_preparation_failure_do_not_submit(self):
        self._new()
        self.page.prompt_edit.setPlainText('复刻镜头节奏')
        self.page.submit_generation()
        self.assertIn('商品图', self.page.message_label.text())
        self.service.submit.assert_not_called()
        with patch.object(self.repository, 'copy_media', side_effect=OSError('file failed')):
            path = self.root / 'video.mp4'
            path.write_bytes(b'video fixture')
            self.page._accept_video([str(path)])
        self.assertIn('操作失败', self.page.message_label.text())
        self.assertEqual(self.page.reference_video_path, '')

    def test_submit_once_then_resume_only_polls_and_displays_task_id(self):
        identity = self._new()
        self._materials()
        self.page.prompt_edit.setPlainText('让画面里的商品替换成参考图片中的水杯')
        def submit(project_id, check_cancel=None, on_progress=None):
            project = self.repository.update(project_id, _internal=True, status='queued', task_id='replica-fixture-task')
            on_progress(project)
            return project
        self.service.submit.side_effect = submit
        self.page.submit_generation()
        self._wait_worker()
        self.assertEqual(self.service.submit.call_count, 1)
        self.assertFalse(self.page.generate_button.isEnabled())
        self.assertIn('replica-fixture-task', self.page.task_id_label.text())
        self.page.submit_generation()
        self.assertEqual(self.service.submit.call_count, 1)
        self.service.poll.return_value = self.repository.get(identity)
        self.page._poll_projects()
        self._wait_worker()
        self.service.poll.assert_called_once()
        self.assertEqual(self.service.submit.call_count, 1)

    def test_uncertain_without_task_id_is_preserved_and_not_submitted(self):
        identity = self._new()
        self.repository.update(identity, _internal=True, status='uncertain', error='创建结果待确认')
        self.page.open_project(identity)
        self.assertFalse(self.page.generate_button.isEnabled())
        self.page.submit_generation()
        self.page._poll_projects()
        self.service.submit.assert_not_called()
        self.service.poll.assert_not_called()
        self.assertIn('待确认', self.page.error_label.text())

    def test_delete_requires_confirmation_and_preserves_external_material(self):
        identity = self._new()
        video, images = self._materials()
        self.page.show_projects()
        with patch('ui.pages.replica_page.QMessageBox.question', return_value=QMessageBox.No):
            self.page.delete_project(identity)
        self.assertIsNotNone(self.repository.get(identity))
        with patch('ui.pages.replica_page.QMessageBox.question', return_value=QMessageBox.Yes):
            self.page.delete_project(identity)
        self.assertIsNone(self.repository.get(identity))
        self.assertTrue(video.is_file())
        self.assertTrue(all(Path(path).is_file() for path in images))

    def test_result_open_and_copy_link_without_download_control(self):
        identity = self._new()
        output = self.repository.project_dir(identity) / 'result.mp4'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b'local saved result')
        self.repository.update(identity, _internal=True, status='succeeded', task_id='saved-task',
                               result_path=str(output), result_url='https://result.invalid/video.mp4', last_progress=100)
        self.page.open_project(identity)
        self.assertTrue(self.page.open_file_button.isEnabled())
        self.assertEqual(self.page.progress_bar.value(), 100)
        self.page.copy_result_link()
        self.assertEqual(self.app.clipboard().text(), 'https://result.invalid/video.mp4')
        with patch('ui.pages.replica_page.QDesktopServices.openUrl', return_value=True) as open_url:
            self.page.open_result()
        self.assertEqual(Path(open_url.call_args.args[0].toLocalFile()), output)
        self.assertFalse(any('下载' in item.text() for item in self.page.findChildren(QAbstractButton)))

    def test_no_model_injection_and_no_credentials_or_url_inputs(self):
        self.page.set_catalog({})
        self.assertEqual(self.page.model_combo.count(), 0)
        self.assertIn('同步模型目录', self.page.model_hint.text())
        edits = self.page.findChildren(QLineEdit)
        self.assertFalse(any(edit.echoMode() == QLineEdit.Password for edit in edits))
        # Media URL fields are supported; credential fields are not.
        url_edits = [edit for edit in edits if 'URL' in edit.placeholderText()]
        self.assertGreaterEqual(len(url_edits), 2)
        self.assertFalse(any('Token' in edit.placeholderText() for edit in edits))

    def test_visual_replication_guide_and_reference_result_previews_match(self):
        self.page.set_catalog({})
        self.assertEqual(self.page.model_combo.count(), 0)
        self.assertIn('同步模型目录', self.page.model_hint.text())

        self.page.new_project()
        flush_layout(self.app, self.page)

        self.assertEqual(self.page.replica_goal_title.text(), '一比一复刻目标')
        guide = self.page.replica_goal_hint.text()
        for phrase in ('商品外观参考商品图', '镜头、动作与节奏参考视频', '一致性',
                       '一致程度以实际预览为准', '无参考素材时显示占位画面',
                       '仍需参考视频与至少1张商品图'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, guide)

        self.assertEqual(self.page.reference_preview.objectName(), 'replicaPreview')
        self.assertEqual(self.page.result_preview.objectName(), 'replicaPreview')
        for width in (320, 480, 720, 960):
            with self.subTest(width=width):
                self.assertEqual(
                    self.page.reference_preview.heightForWidth(width),
                    self.page.result_preview.heightForWidth(width),
                )


    def test_empty_catalog_draft_can_save_without_zero_duration(self):
        self.page.set_catalog({})
        self.page.new_project()
        self.page.prompt_edit.setPlainText('稍后同步模型后继续')
        self.page.save_project()
        project = self.repository.get(self.page.current_project_id)
        self.assertEqual(project['prompt'], '稍后同步模型后继续')
        self.assertEqual(project['duration'], 5)
        self.assertFalse(self.page.generate_button.isEnabled())

    def test_catalog_refresh_preserves_unsaved_prompt_and_parameter_choices(self):
        self._new()
        self.page.model_combo.setCurrentText('wan-3-480')
        self.page.ratio_combo.setCurrentIndex(self.page.ratio_combo.findData('1:1'))
        self.page.prompt_edit.setPlainText('尚未触发延时保存的修改🙂')
        self.page.set_catalog(replica_catalog())
        self.assertEqual(self.page.model_combo.currentText(), 'wan-3-480')
        self.assertEqual(self.page.ratio_combo.currentData(), '1:1')
        self.assertEqual(self.page.duration_combo.currentData(), 5)
        self.assertEqual(self.page.prompt_edit.toPlainText(), '尚未触发延时保存的修改🙂')

    def test_submitted_project_preserves_snapshot_after_catalog_disappears(self):
        identity = self._new()
        self.page.duration_combo.setCurrentIndex(self.page.duration_combo.findData(30))
        self.page.save_project()
        self.repository.update(identity, _internal=True, status='processing', task_id='snapshot-fixture')
        self.page.open_project(identity)
        self.page.set_catalog({})
        self.assertEqual(self.page.model_combo.currentText(), 'video-v3')
        self.assertEqual(self.page.duration_combo.currentData(), 30)
        self.assertEqual(self.page.resolution_combo.currentData(), '720p')
        self.assertFalse(self.page.model_combo.isEnabled())
        self.assertEqual(self.repository.get(identity)['duration'], 30)

    def test_poll_repository_failure_is_chinese_and_keeps_future_polling_available(self):
        with patch.object(self.repository, 'recoverable', side_effect=OSError('sqlite failed')):
            self.page._poll_projects()
        self.assertIn('项目恢复失败', self.page.message_label.text())
        self.assertFalse(self.page._closing)
        self.service.submit.assert_not_called()

    def test_startup_recovery_refreshes_card_status_before_first_poll(self):
        project = self.repository.create(title='上次中断的项目')
        self.repository.update(project['id'], _internal=True, status='uploading')
        service = Mock()
        service.recover.side_effect = lambda: self.repository.update(
            project['id'], _internal=True, status='draft')
        page = ReplicaPage(self.config, repository=self.repository, service=service)
        try:
            labels = [label.text() for label in page._card_widgets[0].findChildren(replica_page.QLabel)]
            self.assertTrue(any('草稿' in text for text in labels))
            self.assertFalse(any('上传素材中' in text for text in labels))
        finally:
            page.shutdown_workers()
            page.deleteLater()
            self.app.processEvents()

    def test_slow_worker_is_retained_until_cancelled_service_returns(self):
        identity = self._new()
        started = threading.Event()
        finish = threading.Event()

        def slow_submit(project_id, check_cancel=None, on_progress=None):
            started.set()
            finish.wait(3)
            check_cancel()

        self.service.submit.side_effect = slow_submit
        self.page._start_worker(identity, 'submit')
        self.assertTrue(started.wait(2))
        try:
            self.assertFalse(self.page.shutdown_workers(wait_ms=1))
            self.assertTrue(self.page.has_active_tasks())
            self.assertEqual(len(replica_page._ORPHAN_WORKERS), 1)
        finally:
            finish.set()
            self._wait_worker()
            self.app.processEvents()
        self.assertFalse(replica_page._ORPHAN_WORKERS)


    def test_default_skill_auto_applies_replica_hypit_instructions(self):
        self.assertIsNone(self.page.selected_skill_id)
        self.assertIsNone(self.page.skill_combo.currentData())
        self.assertEqual(self.page.skill_combo.currentText(), '默认 replica-hypit')
        self._new()
        self._materials()
        self.page.prompt_edit.setPlainText('复刻镜头节奏')
        self.page.service = Mock(spec=ReplicaService)
        with patch.object(self.page, '_start_worker') as start:
            self.page.submit_generation()
        self.assertEqual(start.call_count, 1)
        self.assertEqual(start.call_args.args[1], 'submit_shots')
        skill = self.page.skill_registry.get('replica-hypit')
        self.assertIsNotNone(skill)
        self.assertTrue(skill.enabled)
        self.assertEqual(start.call_args.kwargs.get('skill_text'), skill.instructions)

    def test_explicit_no_skill_does_not_inject_instructions(self):
        self._new()
        self._materials()
        self.page.prompt_edit.setPlainText('复刻镜头节奏')
        index = self.page.skill_combo.findData('')
        self.assertGreaterEqual(index, 0)
        self.page.skill_combo.setCurrentIndex(index)
        self.assertEqual(self.page.selected_skill_id, '')
        self.page.service = Mock(spec=ReplicaService)
        with patch.object(self.page, '_start_worker') as start:
            self.page.submit_generation()
        self.assertEqual(start.call_count, 1)
        self.assertEqual(start.call_args.args[1], 'submit_shots')
        self.assertNotIn('skill_text', start.call_args.kwargs)

    def test_explicit_skill_only_injects_that_skill_and_stale_selection_normalizes(self):
        self.page.skill_registry.add(Skill(
            id='custom-skill', name='自定义技能', instructions='只使用自定义技能指令', enabled=True))
        self.page._refresh_skill_combo()
        index = self.page.skill_combo.findData('custom-skill')
        self.assertGreaterEqual(index, 0)
        self.page.skill_combo.setCurrentIndex(index)
        self.assertEqual(self.page.selected_skill_id, 'custom-skill')
        self._new()
        self._materials()
        self.page.prompt_edit.setPlainText('复刻镜头节奏')
        self.page.service = Mock(spec=ReplicaService)
        with patch.object(self.page, '_start_worker') as start:
            self.page.submit_generation()
        self.assertEqual(start.call_args.kwargs.get('skill_text'), '只使用自定义技能指令')

        # 显式选中的技能被停用后不得回退到默认技能。
        self.page.skill_registry.set_enabled('custom-skill', False)
        with patch.object(self.page, '_start_worker') as start:
            self.page.submit_generation()
        self.assertNotIn('skill_text', start.call_args.kwargs)

        # QA 复现路径：停用后切换语言并 retranslate_ui → 归一为「不使用技能」，
        # 不回退默认技能，提交仍不注入 skill_text。
        set_language('en-US')
        self.page.retranslate_ui()
        self.assertEqual(self.page.selected_skill_id, '')
        self.assertEqual(self.page.skill_combo.currentData(), '')
        self.assertEqual(self.page.skill_combo.currentText(), 'No skill')
        with patch.object(self.page, '_start_worker') as start:
            self.page.submit_generation()
        self.assertNotIn('skill_text', start.call_args.kwargs)

    def test_missing_default_skill_omits_default_choice_and_normalizes_selection(self):
        self.page.skill_registry.set_enabled('replica-hypit', False)
        self.page._refresh_skill_combo()
        self.assertEqual(self.page.selected_skill_id, '')
        self.assertEqual(self.page.skill_combo.currentData(), '')
        self.assertEqual(self.page.skill_combo.currentText(), '暂无技能')
        self.assertFalse(self.page.skill_combo.isEnabled())
        data = [self.page.skill_combo.itemData(i) for i in range(self.page.skill_combo.count())]
        self.assertEqual(data, [''])
        self.assertEqual(self.page.skill_combo.count(), 1)

        set_language('en-US')
        try:
            self.page.retranslate_ui()
            self.assertEqual(self.page.skill_combo.currentText(), 'No skills available')
            self.assertFalse(self.page.skill_combo.isEnabled())
            self.assertEqual(self.page.skill_combo.currentData(), '')
            self.assertEqual(self.page.selected_skill_id, '')
        finally:
            set_language('zh-CN')
        self.page.retranslate_ui()
        self.assertEqual(self.page.skill_combo.currentText(), '暂无技能')

        # 恢复启用后下拉重新可用；此前已归一为 ''（不使用技能），保持该状态。
        self.page.skill_registry.set_enabled('replica-hypit', True)
        self.page._refresh_skill_combo()
        self.assertTrue(self.page.skill_combo.isEnabled())
        self.assertEqual(self.page.skill_combo.currentData(), '')
        self.assertEqual(self.page.skill_combo.currentText(), '不使用技能')
        self.assertEqual(self.page.skill_combo.findData(None), 0)

    def test_new_project_requires_explicit_model_selection(self):
        # 初始页面与新建项目都停在占位项，不替用户默认挑第一个模型。
        self.assertEqual(self.page.model_combo.currentData(), '')
        self.assertEqual(self.page.model_combo.itemText(self.page.model_combo.currentIndex()), '请选择模型')
        self.page.new_project()
        flush_layout(self.app, self.page)
        self.assertEqual(self.page.model_combo.currentData(), '')
        self.assertEqual(self.page.model_combo.currentText(), '')
        self.assertEqual(self.page.model_combo.itemText(self.page.model_combo.currentIndex()), '请选择模型')
        self.assertEqual(self.page.model_hint.text(), '请先选择复刻模型')
        self.assertEqual(self.page._editor_values()['model'], '')
        self.assertEqual(self.page.version_value.toolTip(), '—')
        self.assertEqual(self.page.version_value.text(), '—')
        self.assertEqual(self.page.workflow_model_badge.toolTip(), '尚未选择模型')
        self.assertEqual(self.page.workflow_model_badge.text(), '尚未选择模型')
        self.assertFalse(self.page.generate_button.isEnabled())

        self._materials()
        self.page.prompt_edit.setPlainText('复刻镜头节奏')
        self.page.service = Mock(spec=ReplicaService)
        with patch.object(self.page, '_start_worker') as start:
            self.page.submit_generation()
        start.assert_not_called()
        self.assertEqual(self.page.message_label.text(), '请先选择复刻模型')

        # 改模型仍会触发自动保存（仅由 _model_changed → _prompt_changed 一条链路驱动）。
        with patch.object(self.page, '_schedule_save') as schedule:
            self.page.model_combo.setCurrentText('video-v3')
        self.assertGreaterEqual(schedule.call_count, 1)
        flush_layout(self.app, self.page)
        self.assertEqual(self.page.model_combo.currentData(), 'video-v3')
        self.assertEqual(self.page._editor_values()['model'], 'video-v3')
        self.assertEqual(self.page.version_value.toolTip(), 'video-v3')
        self.assertEqual(self.page.version_value.text(), 'video-v3')
        self.assertEqual(self.page.workflow_model_badge.toolTip(), 'video-v3')
        self.assertEqual(self.page.workflow_model_badge.text(), 'video-v3')
        self.assertIn('20000', self.page.prompt_count_label.text())
        self.assertTrue(self.page.generate_button.isEnabled())

    def test_model_placeholder_translates_and_saved_project_model_stays_selected(self):
        identity = self._new()
        self.page.save_project()
        self.assertEqual(self.repository.get(identity)['model'], 'video-v3')
        self.page.show_projects()
        self.page.new_project()
        self.assertEqual(self.page.model_combo.currentData(), '')
        set_language('en-US')
        self.page.retranslate_ui()
        self.assertEqual(self.page.model_combo.currentData(), '')
        self.assertEqual(self.page.model_combo.itemText(self.page.model_combo.currentIndex()),
                         'Choose a model')
        self.assertEqual(self.page.model_hint.text(), 'Select a replica model first')
        self.page.open_project(identity)
        self.assertEqual(self.page.model_combo.currentData(), 'video-v3')
        self.assertEqual(self.page._editor_values()['model'], 'video-v3')

    def test_model_required_hint_is_not_duplicated_in_generate_hint(self):
        self.page.new_project()
        flush_layout(self.app, self.page)
        self.assertEqual(self.page.model_hint.text(), '请先选择复刻模型')
        self.assertEqual(self.page.generate_hint.text(), '请先选择复刻模型')
        self.assertFalse(self.page.generate_hint.isVisible())
        self.assertEqual(self.page.generate_button.toolTip(), '请先选择复刻模型')
        self.assertFalse(self.page.generate_button.isEnabled())

        # 选模型后，缺素材/缺提示词的 generate_hint 照常显示。
        self.page.model_combo.setCurrentText('video-v3')
        flush_layout(self.app, self.page)
        self.assertTrue(self.page.generate_hint.isVisible())
        self.assertIn('商品图', self.page.generate_hint.text())
        self.assertNotEqual(self.page.generate_hint.text(), self.page.model_hint.text())

        # 切英文后未选模型同样不重复显示。
        self.page.model_combo.setCurrentIndex(self.page.model_combo.findData(''))
        set_language('en-US')
        self.page.retranslate_ui()
        flush_layout(self.app, self.page)
        self.assertEqual(self.page.model_hint.text(), 'Select a replica model first')
        self.assertFalse(self.page.generate_hint.isVisible())
        self.assertEqual(self.page.generate_button.toolTip(), 'Select a replica model first')
        self.page.model_combo.setCurrentText('video-v3')
        flush_layout(self.app, self.page)
        self.assertTrue(self.page.generate_hint.isVisible())

    def test_parameter_combos_show_placeholder_until_model_selected(self):
        def placeholder(combo):
            getter = getattr(combo, 'placeholderText', None)
            if callable(getter):
                return getter()
            return getattr(combo, '_placeholderText', '')

        self.page.new_project()
        flush_layout(self.app, self.page)
        combos = (self.page.ratio_combo, self.page.duration_combo, self.page.resolution_combo)
        for combo in combos:
            self.assertEqual(combo.count(), 0)
            self.assertIsNone(combo.currentData())
            self.assertEqual(placeholder(combo), '选择模型后可选')
            self.assertEqual(combo.text(), '选择模型后可选')
        set_language('en-US')
        self.page.retranslate_ui()
        for combo in combos:
            self.assertEqual(combo.count(), 0)
            self.assertEqual(placeholder(combo), 'Select a model first')
        self.page.model_combo.setCurrentText('video-v3')
        flush_layout(self.app, self.page)
        for combo in combos:
            self.assertGreater(combo.count(), 0)
            self.assertEqual(placeholder(combo), '')
            self.assertIsNotNone(combo.currentData())
            self.assertEqual(combo.text(), combo.itemText(combo.currentIndex()))

    def test_skill_combo_lists_replica_hypit_once_as_default(self):
        self.page.skill_registry.add(Skill(
            id='custom-skill', name='自定义技能', instructions='只使用自定义技能指令', enabled=True))
        self.page._refresh_skill_combo()
        data = [self.page.skill_combo.itemData(i) for i in range(self.page.skill_combo.count())]
        texts = [self.page.skill_combo.itemText(i) for i in range(self.page.skill_combo.count())]
        self.assertEqual(data.count('replica-hypit'), 0)
        self.assertEqual(texts.count('默认 replica-hypit'), 1)
        self.assertEqual(data, [None, '', 'custom-skill'])
        # 旧值 'replica-hypit' 映射到默认项，维持三态（None=默认）。
        self.page.selected_skill_id = 'replica-hypit'
        self.page._refresh_skill_combo()
        self.assertIsNone(self.page.selected_skill_id)
        self.assertIsNone(self.page.skill_combo.currentData())

        self._new()
        self._materials()
        self.page.prompt_edit.setPlainText('复刻镜头节奏')
        self.page.service = Mock(spec=ReplicaService)
        with patch.object(self.page, '_start_worker') as start:
            self.page.submit_generation()
        self.assertEqual(start.call_args.kwargs.get('skill_text'),
                         self.page.skill_registry.get('replica-hypit').instructions)
        self.page.skill_combo.setCurrentIndex(self.page.skill_combo.findData(''))
        with patch.object(self.page, '_start_worker') as start:
            self.page.submit_generation()
        self.assertNotIn('skill_text', start.call_args.kwargs)
        self.page.skill_combo.setCurrentIndex(self.page.skill_combo.findData('custom-skill'))
        with patch.object(self.page, '_start_worker') as start:
            self.page.submit_generation()
        self.assertEqual(start.call_args.kwargs.get('skill_text'), '只使用自定义技能指令')

    def test_placeholder_selection_clears_persisted_model_and_removed_model_keeps_snapshot(self):
        self.page.new_project()
        self.page.save_project()
        identity = self.page.current_project_id
        self.assertEqual(self.repository.get(identity)['model'], '')

        self.page.model_combo.setCurrentText('video-v3')
        self.page.save_project()
        self.assertEqual(self.repository.get(identity)['model'], 'video-v3')
        placeholder_index = self.page.model_combo.findData('')
        self.assertEqual(placeholder_index, 0)
        self.page.model_combo.setCurrentIndex(placeholder_index)
        self.page.save_project()
        self.assertEqual(self.repository.get(identity)['model'], '')
        self.assertEqual(self.page._editor_values()['model'], '')

        self.page.show_projects()
        self.page.open_project(identity)
        flush_layout(self.app, self.page)
        self.assertEqual(self.page.model_combo.currentIndex(), 0)
        self.assertEqual(self.page.model_combo.currentData(), '')
        self.assertEqual(self.page._editor_values()['model'], '')
        self.assertFalse(self.page.generate_button.isEnabled())
        self.assertEqual(self.page.model_hint.text(), '请先选择复刻模型')
        self.assertFalse(self.page.generate_hint.isVisible())

        wan = self.repository.create(title='旧版项目', model='wan-3.0', ratio='1:1',
                                     duration=20, resolution='720p')
        self.page.open_project(wan['id'])
        self.page.save_project()
        self.assertEqual(self.repository.get(wan['id'])['model'], 'wan-3.0')
        self.assertEqual(self.page.model_hint.text(), '该模型已不再支持，请重新选择模型')

    def test_reference_billing_hint_follows_documented_model_rule(self):
        from tests.test_replica_capabilities import docs_json_catalog, happywan_catalog
        snapshot = {}
        snapshot.update(docs_json_catalog())
        snapshot.update(happywan_catalog())
        self.config.model_catalog_controller.snapshot_for.return_value = snapshot
        self.page.refresh_catalog()
        self.page.new_project()
        self.page.model_combo.setCurrentText('PixVerse-V7')
        flush_layout(self.app, self.page)
        self.assertTrue(self.page.reference_billing_hint.isVisible())
        self.assertIn('参考视频时长按秒额外计费', self.page.reference_billing_hint.text())
        self.page.model_combo.setCurrentText('happywan-1080（按条计费）')
        flush_layout(self.app, self.page)
        self.assertFalse(self.page.reference_billing_hint.isVisible())
        self.page.model_combo.setCurrentText('happywan-s-720')
        flush_layout(self.app, self.page)
        self.assertTrue(self.page.reference_billing_hint.isVisible())

    def test_reference_video_longer_than_output_blocks_submit_with_hint(self):
        from tests.test_replica_capabilities import happywan_catalog
        snapshot = happywan_catalog()
        self.config.model_catalog_controller.snapshot_for.return_value = snapshot
        self.page.refresh_catalog()
        self.page.new_project()
        self.page.model_combo.setCurrentText('happywan-s-720')
        flush_layout(self.app, self.page)
        with patch('ui.pages.replica_page.probe_duration', return_value=10.0):
            self._materials()
            self.page.prompt_edit.setPlainText('复刻商品镜头')
            self.page.duration_combo.setCurrentIndex(self.page.duration_combo.findData(5))
            self.page._update_editable()
            self.assertFalse(self.page.generate_button.isEnabled())
            self.assertIn('每段参考视频时长不能超过本次输出时长', self.page.generate_hint.text())
            self.page.duration_combo.setCurrentIndex(self.page.duration_combo.findData(10))
            flush_layout(self.app, self.page)
            self.assertTrue(self.page.generate_button.isEnabled(), self.page.generate_hint.text())
            self.assertNotIn('每段参考视频时长', self.page.generate_hint.text())

    def test_reference_video_probe_failure_blocks_submit_with_hint(self):
        from tests.test_replica_capabilities import happywan_catalog
        snapshot = happywan_catalog()
        self.config.model_catalog_controller.snapshot_for.return_value = snapshot
        self.page.refresh_catalog()
        self.page.new_project()
        self.page.model_combo.setCurrentText('happywan-s-720')
        flush_layout(self.app, self.page)
        with patch('ui.pages.replica_page.probe_duration', return_value=0.0):
            self._materials()
            self.page.prompt_edit.setPlainText('复刻商品镜头')
            self.page.duration_combo.setCurrentIndex(self.page.duration_combo.findData(5))
            self.page._update_editable()
            self.assertFalse(self.page.generate_button.isEnabled())
            self.assertIn('无法读取参考视频时长，未能校验时长限制', self.page.generate_hint.text())

    def test_reference_video_probe_component_missing_blocks_with_install_guidance(self):
        from tests.test_replica_capabilities import happywan_catalog
        snapshot = happywan_catalog()
        self.config.model_catalog_controller.snapshot_for.return_value = snapshot
        self.page.refresh_catalog()
        self.page.new_project()
        self.page.model_combo.setCurrentText('happywan-s-720')
        flush_layout(self.app, self.page)
        with patch('ui.pages.replica_page.probe_duration', return_value=0.0), \
                patch('core.replica_director._ffprobe_binary', return_value=None), \
                patch('core.replica_director._ffmpeg_binary', return_value=None):
            self._materials()
            self.page.prompt_edit.setPlainText('复刻商品镜头')
            self.page.duration_combo.setCurrentIndex(self.page.duration_combo.findData(5))
            self.page._update_editable()
            self.assertFalse(self.page.generate_button.isEnabled())
            hint = self.page.generate_hint.text()
            self.assertIn('缺少视频时长检测组件', hint)
            self.assertIn('ffmpeg/ffprobe', hint)
            self.assertIn('安装', hint)
            self.assertEqual(self.page.generate_button.toolTip(), hint)

    def test_duration_error_display_translates_in_english_and_chinese(self):
        from core.i18n import set_language
        from ui.pages.replica_page import _safe_error
        source = ('DURATION_UNREADABLE: 无法读取参考视频时长，未能校验时长限制，'
                  '请更换参考视频后重试')
        try:
            set_language('en-US')
            english = _safe_error(source)
            self.assertIn('Unable to read the reference video duration', english)
            self.assertNotIn('无法读取', english)
        finally:
            set_language('zh-CN')
        self.assertIn('无法读取参考视频时长，未能校验时长限制', _safe_error(source))

    def test_duration_template_errors_stay_english_and_chinese_templates_translate(self):
        from core.i18n import set_language
        from ui.pages.replica_page import _safe_error
        english_errors = (
            'Total reference video duration must not exceed 30s (currently 60s).',
            'happywan-s-720: each reference video must not exceed the output duration (5s); '
            'current reference is 10s.',
        )
        try:
            set_language('en-US')
            for english in english_errors:
                displayed = _safe_error(english)
                self.assertEqual(displayed, english)
                self.assertIsNone(re.search(r'[\u4e00-\u9fff]', displayed))
            self.assertEqual(
                _safe_error('参考视频合计时长不能超过 30 秒（当前 45 秒）'),
                'Total reference video duration must not exceed 30s (currently 45s).')
            self.assertEqual(
                _safe_error('happywan-s-720 每段参考视频时长不能超过本次输出时长（5 秒），'
                            '当前参考视频为 10 秒'),
                'happywan-s-720: each reference video must not exceed the output duration (5s); '
                'current reference is 10s.')
            set_language('zh-CN')
            self.assertEqual(
                _safe_error('Total reference video duration must not exceed 30s (currently 45s).'),
                '参考视频合计时长不能超过 30 秒（当前 45 秒）')
        finally:
            set_language('zh-CN')

    def test_reference_total_duration_limit_blocks_submit_with_hint(self):
        from tests.test_replica_capabilities import docs_json_catalog
        snapshot = docs_json_catalog()
        self.config.model_catalog_controller.snapshot_for.return_value = snapshot
        self.page.refresh_catalog()
        self.page.new_project()
        self.page.model_combo.setCurrentText('PixVerse-V7')
        flush_layout(self.app, self.page)
        with patch('ui.pages.replica_page.probe_duration', return_value=45.0):
            self._materials()
            self.page.prompt_edit.setPlainText('复刻商品镜头')
            self.page.duration_combo.setCurrentIndex(self.page.duration_combo.findData(60))
            self.page._update_editable()
            self.assertFalse(self.page.generate_button.isEnabled())
            self.assertIn('参考视频合计时长不能超过 30 秒（当前 45 秒）', self.page.generate_hint.text())


class ReplicaNativeMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_native_media_resources_are_lazy_and_release_with_loaded_material(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'local-preview.gif'
            path.write_bytes(bytes.fromhex(
                '47494638396101000100800000000000ffffff21f9040100000000'
                '2c00000000010001000002024401003b'))
            for _ in range(3):
                preview = replica_page._AspectPreview('选择或拖入一个参考视频')
                self.assertIsNone(preview.player)
                preview.show()
                preview.set_path(path)
                if replica_page.QMediaPlayer is not None:
                    self.assertIsNotNone(preview.player)
                QTest.qWait(30)
                preview._playback_error()
                self.assertIn('暂不可用', preview.metadata.text())
                preview.shutdown()
                preview.close()
                preview.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
