from pathlib import Path
import tempfile
import threading
import unittest

from core.replica_repository import ReplicaRepository


class ReplicaRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repository = ReplicaRepository(self.root / 'projects.sqlite3')

    def tearDown(self):
        self.repository.close()
        self.temporary.cleanup()

    def test_crud_search_filter_and_reopen(self):
        project = self.repository.create(title='商品复刻', prompt='保持镜头节奏', language='zh-CN', notes='包装细节')
        changed = self.repository.update(project['id'], title='夏日新品', product_images=['first.png', 'second.png'])
        self.assertEqual(changed['product_images'], ['first.png', 'second.png'])
        self.assertEqual(self.repository.list_projects(search='新品')[0]['id'], project['id'])
        self.assertEqual(self.repository.list_projects(search='节奏')[0]['id'], project['id'])
        self.assertEqual(self.repository.list_projects(status='failed'), [])
        reopened = ReplicaRepository(self.repository.path)
        record = reopened.get(project['id'])
        self.assertEqual(record['notes'], '包装细节')
        self.assertEqual(record['language'], 'zh-CN')
        self.assertEqual(record['status'], 'draft')
        self.assertTrue(self.repository.delete(project['id']))
        self.assertIsNone(reopened.get(project['id']))

    def test_delete_removes_owned_copies_and_preserves_originals(self):
        original = self.root / 'outside.png'
        original.write_bytes(b'original')
        project = self.repository.create()
        copied = self.repository.copy_media(project['id'], original)
        self.repository.update(project['id'], product_images=[copied])
        self.assertNotEqual(Path(copied), original)
        self.assertEqual(Path(copied).read_bytes(), b'original')
        self.repository.delete(project['id'])
        self.assertTrue(original.is_file())
        self.assertFalse(Path(copied).exists())

    def test_concurrent_submission_claims_once_across_connections(self):
        project = self.repository.create()
        other = ReplicaRepository(self.repository.path)
        barrier = threading.Barrier(2)
        claims = []

        def claim(repository):
            barrier.wait(timeout=2)
            claims.append(repository.claim_submission(project['id']))

        workers = [threading.Thread(target=claim, args=(repository,)) for repository in (self.repository, other)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=3)
        self.assertEqual(sum(value is not None for value in claims), 1)
        self.assertEqual(self.repository.get(project['id'])['status'], 'uploading')

    def test_recovery_revokes_upload_claim_and_preserves_uncertain_creation(self):
        upload = self.repository.create(title='上传中')
        upload_token = self.repository.claim_submission(upload['id'])
        submitting = self.repository.create(title='创建中')
        token = self.repository.claim_submission(submitting['id'])
        self.assertTrue(self.repository.begin_creation(submitting['id'], token))
        self.repository.recover_interrupted()
        self.assertEqual(self.repository.get(upload['id'])['status'], 'draft')
        self.assertFalse(self.repository.begin_creation(upload['id'], upload_token))
        self.assertEqual(self.repository.get(submitting['id'])['status'], 'uncertain')
        self.assertIsNone(self.repository.claim_submission(submitting['id']))
        # A late response from the single original POST can still recover its task ID.
        recovered = self.repository.record_task(submitting['id'], token, 'fixture-task')
        self.assertEqual(recovered['task_id'], 'fixture-task')
        self.assertEqual(recovered['status'], 'queued')
        self.assertEqual(recovered['task_history'][0]['task_id'], 'fixture-task')

    def test_old_upload_worker_cannot_change_new_claim(self):
        project = self.repository.create()
        old_token = self.repository.claim_submission(project['id'])
        self.repository.recover_interrupted()
        new_token = self.repository.claim_submission(project['id'])
        self.repository.update(project['id'], _internal=True, _claim_token=old_token, status='failed')
        self.assertEqual(self.repository.get(project['id'])['status'], 'uploading')
        self.assertTrue(self.repository.begin_creation(project['id'], new_token))

    def test_active_project_edit_and_delete_are_rejected(self):
        project = self.repository.create()
        self.repository.claim_submission(project['id'])
        with self.assertRaisesRegex(ValueError, '已提交'):
            self.repository.update(project['id'], prompt='changed')
        with self.assertRaisesRegex(ValueError, '正在处理'):
            self.repository.delete(project['id'])
        with self.assertRaisesRegex(ValueError, '编号无效'):
            self.repository.project_dir('../outside')

    def test_failed_project_with_remote_task_id_keeps_submission_snapshot(self):
        project = self.repository.create(model='video-v3', prompt='原始复刻要求')
        token = self.repository.claim_submission(project['id'])
        self.repository.begin_creation(project['id'], token)
        self.repository.record_task(project['id'], token, 'fixture-failed-task')
        self.repository.update(project['id'], _internal=True, status='failed')
        with self.assertRaisesRegex(ValueError, '已提交'):
            self.repository.update(project['id'], model='MiniMax-H3', prompt='修改后的要求')
        record = self.repository.get(project['id'])
        self.assertEqual(record['model'], 'video-v3')
        self.assertEqual(record['prompt'], '原始复刻要求')
        self.assertEqual(record['task_id'], 'fixture-failed-task')
        self.assertIsNone(self.repository.claim_submission(project['id']))


if __name__ == '__main__':
    unittest.main()
