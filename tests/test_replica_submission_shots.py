from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

from core.image_uploader import connection_probe_png
from core.replica_repository import ReplicaRepository
from core.replica_submission import ReplicaApiClient, ReplicaError, ReplicaService


_VIDEO = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00fixture-video'


class _ShotHandler(BaseHTTPRequestHandler):
    requests_seen = []
    responses = [(200, {'id': 'fixture-task'})]
    get_payload = {'status': 'queued', 'progress': 0}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        idempotency_key = self.headers.get('Idempotency-Key')
        index = len(self.requests_seen)
        self.requests_seen.append((self.path, idempotency_key, body))
        status, payload = self.responses[index] if index < len(self.responses) else self.responses[-1]
        self._json(status, payload)

    def do_GET(self):
        self._json(200, self.get_payload)

    def _json(self, status, payload):
        encoded = json.dumps(payload).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *_args):
        pass


class _Uploader:
    seen = []
    credentials = []

    def __init__(self, **kwargs):
        self.credentials.append(kwargs['api_key'])

    def upload_file(self, path, kind=None):
        self.seen.append((kind, Path(path).name))
        return 'https://reference.invalid/video'

    def upload_image(self, path):
        self.seen.append(('image', Path(path).name))
        return 'https://reference.invalid/' + Path(path).stem

    def close(self):
        pass


class ReplicaSubmissionShotsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), _ShotHandler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join(timeout=3)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repository = ReplicaRepository(self.root / 'replica.sqlite3')
        self.config = SimpleNamespace(path=self.root / 'config.json', config={
            'api': {'api_key': 'fixture-generation', 'upload_api_key': 'fixture-upload'},
        })
        self.video = self.root / 'reference.mp4'
        self.video.write_bytes(_VIDEO)
        self.images = [self.root / 'first.png', self.root / 'second.png']
        for path in self.images:
            path.write_bytes(connection_probe_png())
        _ShotHandler.requests_seen = []
        _ShotHandler.responses = [(200, {'id': 'fixture-task'})]
        _ShotHandler.get_payload = {'status': 'queued', 'progress': 0}
        _Uploader.seen, _Uploader.credentials = [], []
        self.base_url = f'http://127.0.0.1:{self.server.server_port}/v1'
        self.service = ReplicaService(self.config, self.repository,
                                      api_client_factory=self.api_client, uploader_factory=_Uploader)

    def api_client(self, **kwargs):
        kwargs['base_url'] = self.base_url
        return ReplicaApiClient(**kwargs)

    def tearDown(self):
        self.service.close()
        self.repository.close()
        self.temporary.cleanup()

    def project(self, **fields):
        values = dict(title='测试分段复刻', model='video-v3', prompt='保留镜头节奏并替换商品', ratio='16:9',
                      duration=5, resolution='720p',
                      reference_video_path=str(self.video), product_images=[str(path) for path in self.images])
        values.update(fields)
        return self.repository.create(**values)

    def test_two_shots_submit_succeed_with_unique_idempotency_and_single_upload(self):
        _ShotHandler.responses = [(200, {'id': 'task-shot-1'}), (200, {'id': 'task-shot-2'})]
        project = self.project()
        with mock.patch('core.replica_submission.probe_duration', return_value=8.0):
            record = self.service.submit_shots(project['id'])
        self.assertEqual(len(record['shots']), 2)
        self.assertEqual(record['shots'][0]['shot_index'], 1)
        self.assertEqual(record['shots'][0]['status'], 'queued')
        self.assertEqual(record['shots'][0]['task_id'], 'task-shot-1')
        self.assertEqual(record['shots'][1]['shot_index'], 2)
        self.assertEqual(record['shots'][1]['status'], 'queued')
        self.assertEqual(record['shots'][1]['task_id'], 'task-shot-2')
        self.assertEqual(len(_ShotHandler.requests_seen), 2)
        keys = [row[1] for row in _ShotHandler.requests_seen]
        self.assertNotEqual(keys[0], keys[1])
        self.assertTrue(all(keys))
        video_uploads = [item for item in _Uploader.seen if item[0] == 'videos']
        image_uploads = [item for item in _Uploader.seen if item[0] == 'image']
        self.assertEqual(len(video_uploads), 1)
        self.assertEqual(len(image_uploads), 2)
        persisted = self.repository.list_shots(project['id'])
        self.assertEqual(len(persisted), 2)
        self.assertEqual(persisted[0]['start'], 0.0)
        self.assertEqual(persisted[0]['duration'], 4.0)
        self.assertEqual(persisted[1]['start'], 4.0)
        self.assertEqual(persisted[1]['duration'], 4.0)
        first_prompt = _ShotHandler.requests_seen[0][2]['prompt']
        second_prompt = _ShotHandler.requests_seen[1][2]['prompt']
        self.assertIn('1/2', first_prompt)
        self.assertIn('2/2', second_prompt)

    def test_one_shot_rejected_marks_failed_without_affecting_other_shot(self):
        _ShotHandler.responses = [(200, {'id': 'task-ok'}), (422, {'error': 'rejected'})]
        project = self.project()
        with mock.patch('core.replica_submission.probe_duration', return_value=8.0):
            record = self.service.submit_shots(project['id'])
        self.assertEqual(len(record['shots']), 2)
        self.assertEqual(record['shots'][0]['status'], 'queued')
        self.assertEqual(record['shots'][0]['task_id'], 'task-ok')
        self.assertEqual(record['shots'][0]['error'], '')
        self.assertEqual(record['shots'][1]['status'], 'failed')
        self.assertEqual(record['shots'][1]['task_id'], '')
        self.assertNotEqual(record['shots'][1]['error'], '')
        self.assertEqual(len(_ShotHandler.requests_seen), 2)
        video_uploads = [item for item in _Uploader.seen if item[0] == 'videos']
        image_uploads = [item for item in _Uploader.seen if item[0] == 'image']
        self.assertEqual(len(video_uploads), 1)
        self.assertEqual(len(image_uploads), 2)


    def _queued_shots(self):
        project = self.project()
        self.repository.replace_shots(project['id'], [
            dict(index=1, start=0, duration=2), dict(index=2, start=2, duration=2)])
        for index, task in ((1, 'task-1'), (2, 'task-2')):
            self.repository.update_shot(project['id'], index, status='queued', task_id=task)
        self.repository.update(project['id'], _internal=True, status='queued')
        return project

    def test_refresh_completes_all_shots_and_merges(self):
        project = self._queued_shots()
        client = mock.Mock()
        client.query_replica.return_value = {'status': 'completed', 'result_url': 'https://cdn.invalid/shot.mp4'}
        downloader = mock.Mock()

        def download(_url, folder, name, **_kwargs):
            path = Path(folder) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'fixture')
            return str(path)

        downloader.download_video.side_effect = download
        self.service.downloader_factory = lambda **_kwargs: downloader
        with mock.patch.object(self.service, '_client', return_value=client), \
                mock.patch.object(self.service, '_merge_shots', return_value='final.mp4'):
            record = self.service.refresh_shot_progress(project['id'])
        self.assertEqual(record['status'], 'succeeded')
        self.assertEqual(record['result_path'], 'final.mp4')
        self.assertEqual([shot['status'] for shot in self.repository.list_shots(project['id'])],
                         ['succeeded', 'succeeded'])
        client.close.assert_called_once()

    def test_refresh_failed_shot_preserves_segments_without_merge(self):
        project = self._queued_shots()
        client = mock.Mock()
        client.query_replica.return_value = {'status': 'failed', 'error': '上游拒绝'}
        self.service.downloader_factory = lambda **_kwargs: mock.Mock()
        with mock.patch.object(self.service, '_client', return_value=client), \
                mock.patch.object(self.service, '_merge_shots') as merge:
            record = self.service.refresh_shot_progress(project['id'])
        self.assertEqual(record['status'], 'failed')
        merge.assert_not_called()
        self.assertTrue(all(shot['status'] == 'failed' for shot in self.repository.list_shots(project['id'])))

    def test_submit_shots_zero_duration_raises_reference_unresolved(self):
        project = self.project()
        with mock.patch('core.replica_submission.validate_project'), \
                mock.patch('core.replica_submission.probe_duration', return_value=0.0):
            with mock.patch.dict(project, {'duration': 0}):
                with mock.patch.object(self.repository, 'get', return_value=project):
                    with self.assertRaises(Exception) as context:
                        self.service.submit_shots(project['id'])
                    self.assertIn('REFERENCE_UNRESOLVED', str(context.exception))

    def test_skill_text_within_limit_is_appended_to_each_shot_prompt(self):
        _ShotHandler.responses = [(200, {'id': 'task-skill-1'}), (200, {'id': 'task-skill-2'})]
        project = self.project()
        with mock.patch('core.replica_submission.probe_duration', return_value=8.0):
            self.service.submit_shots(project['id'], skill_text='技能指令内容')
        self.assertEqual(len(_ShotHandler.requests_seen), 2)
        self.assertTrue(all('技能指令内容' in row[2]['prompt'] for row in _ShotHandler.requests_seen))

    def test_skill_text_overflow_rejected_before_upload(self):
        project = self.project(prompt='字' * 19750)
        with mock.patch('core.replica_submission.probe_duration', return_value=5.0):
            with self.assertRaises(ReplicaError) as context:
                self.service.submit_shots(project['id'], skill_text='技' * 400)
        self.assertIn('技能指令', str(context.exception))
        self.assertIn('20000', str(context.exception))
        self.assertEqual(_Uploader.seen, [])
        self.assertEqual(_ShotHandler.requests_seen, [])

    def test_submit_forwards_skill_text_when_delegating_to_shots(self):
        with mock.patch.object(self.service, 'submit_shots', return_value={'id': 'delegated'}) as shots:
            result = self.service.submit('project-1', shot_index=1, skill_text='技能转发内容')
        self.assertEqual(result, {'id': 'delegated'})
        shots.assert_called_once()
        self.assertEqual(shots.call_args.kwargs.get('skill_text'), '技能转发内容')

    def test_query_replica_maps_failure_status_to_failed(self):
        _ShotHandler.get_payload = {'status': 'failure', 'progress': 0, 'error': 'upstream failed'}
        client = self.api_client(base_url=self.base_url, api_key='fixture-generation')
        try:
            result = client.query_replica('task-failure', 'video-v3')
        finally:
            client.close()
        self.assertEqual(result['status'], 'failed')

    def test_query_replica_maps_submitted_and_not_start_to_queued(self):
        for status in ('SUBMITTED', 'NOT_START', 'NOT_STARTED'):
            with self.subTest(status=status):
                _ShotHandler.get_payload = {'code': 'success', 'data': {'status': status}}
                client = self.api_client(base_url=self.base_url, api_key='fixture-generation')
                try:
                    result = client.query_replica('task-queued', 'video-v3')
                finally:
                    client.close()
                self.assertEqual(result['status'], 'queued')

    def test_submit_shots_empty_task_id_marks_submission_uncertain(self):
        _ShotHandler.responses = [(200, {'id': ''})]
        project = self.project()
        with mock.patch('core.replica_submission.probe_duration', return_value=5.0):
            record = self.service.submit_shots(project['id'])
        self.assertTrue(any(shot.get('status') == 'uncertain' for shot in record.get('shots', [])))
        self.assertTrue(any('SUBMISSION_UNKNOWN' in shot.get('error', '') for shot in record.get('shots', [])))


if __name__ == '__main__':
    unittest.main()
