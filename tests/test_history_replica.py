"""History adapter coverage for native replica projects."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtWidgets import QApplication
from qfluentwidgets import TransparentToolButton

from core.config_manager import ConfigManager
from core.i18n import set_language, tr
from core.replica_repository import ReplicaRepository
from ui.pages.history_page import HistoryPage


class ReplicaHistoryPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('zh-CN')
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.config = ConfigManager(self.root / 'config.json')
        self.config.config['paths']['output'] = str(self.root / 'output')
        self.config.history_records = lambda limit=None: []
        self.repository = ReplicaRepository(
            self.root / 'replica_projects.sqlite3', self.root / 'replica_projects')
        self.config._replica_repository = self.repository
        self.page = HistoryPage(Mock(), self.config)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self.page.deleteLater()
        self.repository.close()
        self.temporary.cleanup()

    def _create_project(self, *, status='succeeded', task_id='remote-replica-1'):
        project = self.repository.create(
            title='夏日新品复刻', prompt='保持镜头节奏并替换商品', model='video-v3',
            ratio='9:16', duration=15, resolution='720p')
        result = self.root / 'output' / 'replica-result.mp4'
        result.parent.mkdir(parents=True, exist_ok=True)
        result.write_bytes(b'replica-result')
        self.repository.update(
            project['id'], _internal=True, status=status, task_id=task_id,
            result_path=str(result), last_progress=100 if status == 'succeeded' else 0)
        return project

    def _replica_records(self):
        return [record for record in self.page.records if record.get('kind') == 'replica']

    def test_replica_project_maps_to_one_history_record(self):
        project = self._create_project()
        self.page.refresh_records()

        records = self._replica_records()
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record['local_id'], 'replica:' + project['id'])
        self.assertEqual(record['project_id'], project['id'])
        self.assertEqual(record['job_id'], 'remote-replica-1')
        self.assertEqual(record['task_id'], 'remote-replica-1')
        self.assertEqual(record['product'], '夏日新品复刻')
        self.assertEqual(record['prompt_name'], '保持镜头节奏并替换商品')
        self.assertEqual(record['model'], 'video-v3')
        self.assertEqual(record['status'], 'completed')
        self.assertEqual(record['result_path'], str(self.root / 'output' / 'replica-result.mp4'))
        self.assertEqual(record['size_bytes'], (self.root / 'output' / 'replica-result.mp4').stat().st_size)
        self.assertEqual(record['storage_bytes'], record['size_bytes'])
        self.assertEqual(self.page._type_text(record), tr('爆款复刻'))
        self.assertIn('画幅：9:16', self.page._cell_tooltip(record, 5))
        self.assertIn('时长：15秒', self.page._cell_tooltip(record, 5))
        self.assertIn('分辨率：720p', self.page._cell_tooltip(record, 5))

    def test_empty_prompt_falls_back_to_project_title_for_task_name(self):
        project = self.repository.create(title='未命名复刻项目', prompt='')
        self.page.refresh_records()

        record = next(item for item in self._replica_records()
                      if item['project_id'] == project['id'])
        self.assertEqual(record['prompt_name'], '未命名复刻项目')

    def test_refresh_is_idempotent_for_a_replica_project(self):
        self._create_project()
        self.page.refresh_records()
        self.page.refresh_records()
        self.assertEqual(len(self._replica_records()), 1)
        self.assertEqual(sum(record.get('kind') == 'replica' for record in self.page._all_records), 1)

    def test_replica_storage_total_includes_owned_media_copies(self):
        project = self._create_project()
        project_dir = self.repository.project_dir(project['id'])
        inputs = project_dir / 'inputs'
        inputs.mkdir(parents=True)
        (inputs / 'reference-video.mp4').write_bytes(b'reference-video')
        (inputs / 'product-image.png').write_bytes(b'product-image')
        self.page.refresh_records()

        record = self._replica_records()[0]
        expected = sum(path.stat().st_size for path in project_dir.rglob('*') if path.is_file())
        self.assertEqual(record['size_bytes'], (self.root / 'output' / 'replica-result.mp4').stat().st_size)
        self.assertEqual(record['storage_bytes'], expected)
        self.assertGreater(record['storage_bytes'], record['size_bytes'])

    def test_hidden_replica_history_still_counts_project_storage(self):
        project = self._create_project()
        project_dir = self.repository.project_dir(project['id'])
        project_dir.mkdir(parents=True, exist_ok=True)
        owned_media = project_dir / 'reference-video.mp4'
        owned_media.write_bytes(b'owned-reference-video')
        self.page.refresh_records()
        visible_record = self._replica_records()[0]
        before_hide = self.page._history_storage_bytes(self.page._all_records)

        self.assertTrue(self.page._hide_replica_history([visible_record]))
        self.page.refresh_records()

        self.assertEqual(self._replica_records(), [])
        self.assertEqual(self.page._history_storage_bytes(self.page._all_records), before_hide)
        self.assertGreater(self.page._history_storage_bytes(self.page._all_records), 0)
        self.assertTrue(owned_media.is_file())

    def test_replica_storage_total_includes_external_result_and_project_media(self):
        project = self._create_project()
        project_dir = self.repository.project_dir(project['id'])
        project_dir.mkdir(parents=True, exist_ok=True)
        owned_media = project_dir / 'reference-video.mp4'
        owned_media.write_bytes(b'owned-reference-video')
        result_path = self.root / 'output' / 'replica-result.mp4'
        self.page.refresh_records()

        expected = owned_media.stat().st_size + result_path.stat().st_size
        self.assertEqual(self.page._history_storage_bytes(self.page._all_records), expected)

    def test_replica_storage_total_counts_project_result_only_once(self):
        project = self._create_project()
        project_dir = self.repository.project_dir(project['id'])
        project_dir.mkdir(parents=True, exist_ok=True)
        result_path = project_dir / 'result.mp4'
        result_path.write_bytes(b'project-result')
        self.repository.update(project['id'], _internal=True, result_path=str(result_path))
        self.page.refresh_records()

        self.assertEqual(self.page._history_storage_bytes(self.page._all_records), result_path.stat().st_size)

    def test_replica_type_filter_only_shows_replica_rows(self):
        self._create_project()
        self.page.refresh_records()
        self.page.type_filter_box.setCurrentText(tr('爆款复刻'))

        visible = [self.page.records[row] for row in range(self.page.table.rowCount())
                   if not self.page.table.isRowHidden(row)]
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0]['kind'], 'replica')
        self.assertEqual(self.page.type_filter_box.currentText(), tr('爆款复刻'))

    def test_project_without_task_id_keeps_project_status(self):
        project = self.repository.create(
            title='尚未提交', prompt='等待素材', model='video-v3', status='draft')
        self.page.refresh_records()

        record = next(item for item in self._replica_records()
                      if item['project_id'] == project['id'])
        self.assertEqual(record['status'], 'waiting')
        self.assertEqual(record['task_id'], '')
        self.assertEqual(record['job_id'], '')
        self.assertNotEqual(record['status'], 'completed')
        self.assertEqual(record['finished_at'], '')

    def test_cancelled_project_keeps_terminal_status_and_finish_time(self):
        project = self.repository.create(title='已取消项目', prompt='停止制作', model='video-v3')
        project.update(status='cancelled', updated_at='2026-11-25T10:30:00+00:00')
        with patch.object(self.repository, 'list_projects', return_value=[project]):
            record = self.page._replica_records()[0]

        self.assertEqual(record['status'], 'cancelled')
        self.assertEqual(record['finished_at'], '2026-11-25T10:30:00+00:00')

    def test_uncertain_replica_does_not_enable_standard_submission_recovery(self):
        project = self.repository.create(
            title='提交待核对', prompt='保留当前状态', model='video-v3', status='uncertain')
        self.page.refresh_records()

        record = next(item for item in self._replica_records()
                      if item['project_id'] == project['id'])
        emitted = []
        self.page.batch_resolve_requested.connect(emitted.append)

        self.assertEqual(record['status'], 'submission_unknown')
        self.assertFalse(self.page.batch_resolve_button.isEnabled())
        self.page._request_batch_resolve()
        self.assertEqual(emitted, [])

    def test_status_filter_and_type_option_include_replica(self):
        completed = self._create_project(status='succeeded', task_id='remote-done')
        failed = self._create_project(status='failed', task_id='remote-failed')
        self.page.refresh_records()

        labels = [self.page.type_filter_box.itemText(index)
                  for index in range(self.page.type_filter_box.count())]
        self.assertEqual(labels[-1], tr('爆款复刻'))
        self.page.type_filter_box.setCurrentText(tr('爆款复刻'))
        self.page.filter_box.setCurrentText(tr('失败'))
        visible = [self.page.records[row] for row in range(self.page.table.rowCount())
                   if not self.page.table.isRowHidden(row)]
        self.assertEqual([record['project_id'] for record in visible], [failed['id']])
        self.assertNotIn(completed['id'], [record['project_id'] for record in visible])

    def test_replica_row_actions_open_paths_and_history_delete_preserves_project(self):
        project = self._create_project()
        self.page.refresh_records()
        record = next(item for item in self._replica_records()
                      if item['project_id'] == project['id'])
        row = next(index for index, item in enumerate(self.page.records)
                   if item['local_id'] == record['local_id'])
        actions = self.page.table.cellWidget(row, 10)
        open_file = actions.findChild(TransparentToolButton, 'replicaOpenFile')
        open_folder = actions.findChild(TransparentToolButton, 'replicaOpenFolder')
        view_project = actions.findChild(TransparentToolButton, 'replicaViewProject')
        delete = actions.findChild(TransparentToolButton, 'replicaHistoryDelete')

        self.assertTrue(open_file.isEnabled())
        self.assertTrue(open_folder.isEnabled())
        self.assertTrue(view_project.isEnabled())
        with patch('ui.pages.history_page.open_local') as open_local:
            open_file.click()
            open_local.assert_called_with(record['result_path'], self.page.log_callback)
            open_folder.click()
            open_local.assert_called_with(record['output_dir'], self.page.log_callback, folder=True)

        viewed = []
        self.page.view_replica_project.connect(viewed.append)
        view_project.click()
        self.assertEqual(viewed, [project['id']])

        self.assertTrue(delete.isEnabled())
        self.assertTrue(self.page._hide_replica_history([record]))
        self.page.refresh_records()
        self.assertIsNotNone(self.repository.get(project['id']))
        self.assertTrue(Path(record['result_path']).is_file())
        self.assertFalse(any(item['project_id'] == project['id'] for item in self._replica_records()))

    def test_deleting_replica_project_removes_history_record(self):
        project = self._create_project()
        self.page.refresh_records()
        self.assertEqual(len(self._replica_records()), 1)

        self.repository.delete(project['id'])
        self.page.refresh_records()
        self.assertEqual(self._replica_records(), [])


if __name__ == '__main__':
    unittest.main()
