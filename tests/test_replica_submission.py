from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

from core.api_client import SubmissionUncertain
from core.http_client import Cancelled, RequestError
from core.image_uploader import connection_probe_png
from core.model_catalog import _record_from_upstream
from core.replica_repository import ReplicaRepository
from core.replica_submission import ReplicaApiClient, ReplicaError, ReplicaService


_VIDEO = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00fixture-video'


class _Handler(BaseHTTPRequestHandler):
    requests_seen = []
    response_status = 200
    response_payload = {'id': 'fixture-task'}
    task_status = 'completed'

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.requests_seen.append((self.command, self.path, body))
        self._json(self.response_status, self.response_payload)

    def do_GET(self):
        self.requests_seen.append((self.command, self.path, {}))
        if self.path == '/result.mp4':
            self.send_response(200)
            self.send_header('Content-Type', 'video/mp4')
            self.send_header('Content-Length', str(len(_VIDEO)))
            self.end_headers()
            self.wfile.write(_VIDEO)
        else:
            self._json(200, {'status': self.task_status, 'progress': '67%', 'result_url':
                            f'http://127.0.0.1:{self.server.server_port}/result.mp4'})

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
    fail = False

    def __init__(self, **kwargs):
        self.credentials.append(kwargs['api_key'])

    def upload_file(self, path, kind=None):
        self.seen.append((kind, Path(path).name))
        if self.fail:
            raise RequestError('fixture failure', status_code=401)
        return 'https://reference.invalid/video'

    def upload_image(self, path):
        self.seen.append(('image', Path(path).name))
        return 'https://reference.invalid/' + Path(path).stem

    def close(self):
        pass


class ReplicaSubmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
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
        _Handler.requests_seen = []
        _Handler.response_status = 200
        _Handler.response_payload = {'id': 'fixture-task'}
        _Handler.task_status = 'completed'
        _Uploader.seen, _Uploader.credentials, _Uploader.fail = [], [], False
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

    def project(self, model='video-v3', **fields):
        values = dict(title='测试复刻', model=model, prompt='保留镜头节奏并替换商品', ratio='16:9',
                      duration=5, resolution='768p' if model == 'MiniMax-H3' else '720p',
                      reference_video_path=str(self.video), product_images=[str(path) for path in self.images])
        values.update(fields)
        return self.repository.create(**values)

    def test_h3_v2_v3_final_http_payloads_and_auto_save(self):
        for model in ('MiniMax-H3', 'video-v2', 'video-v3'):
            with self.subTest(model=model):
                _Handler.requests_seen = []
                project = self.project(model)
                record = self.service.submit(project['id'])
                self.assertEqual(record['status'], 'queued')
                method, endpoint, payload = _Handler.requests_seen[0]
                expected = '/v1/videos' if model == 'MiniMax-H3' else '/v1/video/generations'
                self.assertEqual((method, endpoint), ('POST', expected))
                self.assertEqual(payload['model'], model)
                self.assertIn('@图片1', payload['prompt'])
                self.assertIn('@视频1', payload['prompt'])
                self.assertEqual(len(payload['images']), 2)
                self.assertTrue(payload['images'][0].endswith(Path(record['product_images'][0]).stem))
                self.assertTrue(payload['images'][1].endswith(Path(record['product_images'][1]).stem))
                if model == 'MiniMax-H3':
                    self.assertEqual(payload['workflow_id'], 'multi-reference')
                    self.assertEqual(payload['seconds'], 5)
                    self.assertEqual(payload['size'], '1376x768')
                    self.assertEqual(payload['reference_videos'], ['https://reference.invalid/video'])
                    self.assertEqual(set(payload), {'model', 'prompt', 'images', 'seconds', 'size',
                                                    'workflow_id', 'reference_videos'})
                else:
                    self.assertEqual(payload['ratio'], '16:9')
                    self.assertEqual(payload['duration'], 5)
                    self.assertEqual(payload['resolution'], '720p')
                    self.assertEqual(payload['videos'], ['https://reference.invalid/video'])
                    self.assertNotIn('workflow_id', payload)
                    self.assertNotIn('aspect_ratio', payload)
                completed = self.service.poll(project['id'])
                self.assertEqual(completed['status'], 'succeeded')
                self.assertEqual(Path(completed['result_path']).read_bytes(), _VIDEO)
                self.assertTrue(any(row[:2] == ('GET', expected + '/fixture-task') for row in _Handler.requests_seen))
                self.service.submit(project['id'])
                self.assertEqual(sum(row[0] == 'POST' for row in _Handler.requests_seen), 1)

    def test_h3_high_resolution_uses_cf_multi_reference(self):
        project = self.project('MiniMax-H3', resolution='2K')
        self.service.submit(project['id'])
        payload = _Handler.requests_seen[0][2]
        self.assertEqual(payload['workflow_id'], 'cf-multi-reference')
        self.assertEqual(payload['size'], '2K')
        self.assertEqual(payload['aspect_ratio'], '16:9')

    def test_wan_480_and_v3_flash_final_http_payloads_and_auto_save(self):
        cases = (
            ('wan-3-480', 5, '480p'),
            ('wan-3-480', 30, '480p'),
            ('video-v3-flash-480p', 4, '480p'),
            ('video-v3-flash-720p', 30, '720p'),
        )
        for model, duration, resolution in cases:
            with self.subTest(model=model, duration=duration):
                _Handler.requests_seen = []
                self.service.catalog = {model: _record_from_upstream({'id': model})}
                project = self.project(model, duration=duration, resolution=resolution)
                record = self.service.submit(project['id'])
                self.assertEqual(record['status'], 'queued')
                method, endpoint, payload = _Handler.requests_seen[0]
                self.assertEqual((method, endpoint), ('POST', '/v1/video/generations'))
                self.assertEqual(payload['model'], model)
                self.assertEqual(payload['duration'], duration)
                self.assertEqual(payload['resolution'], resolution)
                self.assertEqual(payload['ratio'], '16:9')
                self.assertEqual(payload['videos'], ['https://reference.invalid/video'])
                self.assertEqual(payload['audios'], [])
                self.assertEqual(len(payload['images']), 2)
                for index, image in enumerate(record['product_images']):
                    self.assertTrue(payload['images'][index].endswith(Path(image).stem))
                    self.assertIn(f'@图片{index + 1}', payload['prompt'])
                self.assertIn('@视频1', payload['prompt'])
                self.assertNotIn('workflow_id', payload)
                self.assertNotIn('reference_videos', payload)
                self.assertNotIn('seconds', payload)
                self.assertNotIn('size', payload)
                self.assertNotIn('aspect_ratio', payload)
                if model == 'wan-3-480':
                    self.assertEqual(set(payload), {'model', 'prompt', 'images', 'videos', 'audios',
                                                    'ratio', 'duration', 'resolution'})
                self.assertEqual(self.service.poll(project['id'])['status'], 'succeeded')
                self.assertIn(('GET', '/v1/video/generations/fixture-task', {}), _Handler.requests_seen)
                self.service.submit(project['id'])
                self.assertEqual(sum(row[0] == 'POST' for row in _Handler.requests_seen), 1)

    def test_single_submit_skill_text_overflow_rejected_before_upload(self):
        project = self.project(prompt='字' * 19750)
        record = self.service.submit(project['id'], skill_text='技' * 400)
        self.assertEqual(record['status'], 'failed')
        self.assertIn('技能指令', record['error'])
        self.assertIn('20000', record['error'])
        self.assertEqual(_Uploader.seen, [])
        self.assertEqual(_Handler.requests_seen, [])

    def test_wan_480_invalid_parameters_are_rejected_before_upload(self):
        self.service.catalog = {'wan-3-480': _record_from_upstream({'id': 'wan-3-480'})}
        for changes, message in (
            ({'duration': 4}, '时长'), ({'duration': 31}, '时长'),
            ({'resolution': '720p'}, '分辨率'), ({'ratio': 'auto'}, '比例'),
            ({'ratio': '21:9'}, '比例'),
        ):
            with self.subTest(changes=changes):
                parameters = dict(duration=15, resolution='480p', ratio='9:16')
                parameters.update(changes)
                project = self.project('wan-3-480', **parameters)
                with self.assertRaisesRegex(ReplicaError, message):
                    self.service.submit(project['id'])
        self.assertEqual(_Uploader.seen, [])
        self.assertEqual(_Handler.requests_seen, [])

    def test_wan_480_uses_v3_create_and_query_when_cached_family_is_h3(self):
        model = 'wan-3-480'
        record = _record_from_upstream({'id': model})
        record['family'] = 'MiniMax-H3'
        self.service.catalog = {model: record}
        project = self.project(model, duration=15, resolution='480p', ratio='9:16')
        self.assertEqual(self.service.submit(project['id'])['status'], 'queued')
        method, endpoint, payload = _Handler.requests_seen[0]
        self.assertEqual((method, endpoint), ('POST', '/v1/video/generations'))
        self.assertEqual(payload['model'], model)
        self.assertEqual(payload['duration'], 15)
        self.assertEqual(payload['resolution'], '480p')
        self.assertEqual(payload['ratio'], '9:16')
        self.assertEqual(set(payload), {'model', 'prompt', 'images', 'videos', 'audios',
                                        'ratio', 'duration', 'resolution'})
        completed = self.service.poll(project['id'])
        self.assertEqual(completed['status'], 'succeeded')
        self.assertEqual(Path(completed['result_path']).read_bytes(), _VIDEO)
        self.assertIn(('GET', '/v1/video/generations/fixture-task', {}), _Handler.requests_seen)
        self.assertFalse(any('/v1/videos' in request[1] for request in _Handler.requests_seen))

    def test_removed_wan_and_muse_never_upload_or_create(self):
        for model in ('wan-3.0', 'muse', 'muse（按秒计费）'):
            with self.subTest(model=model):
                self.service.catalog = {model: _record_from_upstream({'id': model})}
                project = self.project(model, duration=10)
                with self.assertRaises(ReplicaError):
                    self.service.submit(project['id'])
        self.assertEqual(_Uploader.seen, [])
        self.assertEqual(_Uploader.credentials, [])
        self.assertEqual(_Handler.requests_seen, [])

    def test_removed_wan_project_rejects_submission_even_with_confirmed_capabilities(self):
        model = 'wan-3.0'
        self.service.catalog = {model: _record_from_upstream(dict(id=model, capabilities=dict(
            durations=[5, 10], resolutions=['720p'], ratios=['16:9', '9:16'],
            max_images=10, max_videos=5, max_audios=5,
        )))}
        project = self.project(model, duration=10, resolution='720p')
        with mock.patch.object(ReplicaApiClient, 'create_replica') as create:
            with self.assertRaisesRegex(ReplicaError, '^该模型已不再支持，请重新选择模型$'):
                self.service.submit(project['id'])
            create.assert_not_called()
        self.assertEqual(_Uploader.seen, [])
        self.assertEqual(_Uploader.credentials, [])
        self.assertEqual(_Handler.requests_seen, [])
        retained = self.repository.get(project['id'])
        for key in ('model', 'prompt', 'reference_video_path', 'product_images'):
            self.assertEqual(retained[key], project[key])

    def test_conditional_confirmed_capabilities_reach_final_http_request(self):
        model = 'seedance-2.5'
        row = dict(id=model, capabilities=dict(
            durations=[5, 10], resolutions=['720p'], ratios=['16:9', '9:16'],
            max_images=9, max_videos=3, max_audios=3,
        ))
        self.service.catalog = {model: _record_from_upstream(row)}
        project = self.project(model, duration=10, resolution='720p')
        self.assertEqual(self.service.submit(project['id'])['status'], 'queued')
        method, endpoint, payload = _Handler.requests_seen[0]
        self.assertEqual((method, endpoint), ('POST', '/v1/video/generations'))
        self.assertEqual(payload['model'], model)
        self.assertEqual(payload['duration'], 10)
        self.assertEqual(payload['resolution'], '720p')
        self.assertEqual(payload['ratio'], '16:9')
        self.assertEqual(payload['videos'], ['https://reference.invalid/video'])
        self.assertNotIn('workflow_id', payload)
        self.assertNotIn('generate_audio', payload)
        self.assertNotIn('seed', payload)

    def test_missing_inputs_and_unsupported_models_never_upload_or_create(self):
        for changes in ({'product_images': []}, {'reference_video_path': ''}, {'prompt': ''},
                        {'model': 'unknown-video'}):
            with self.subTest(changes=changes):
                project = self.project(**changes)
                with self.assertRaises(ReplicaError):
                    self.service.submit(project['id'])
        self.assertEqual(_Uploader.seen, [])
        self.assertEqual(_Handler.requests_seen, [])

    def test_upload_failure_does_not_create_and_uses_hidden_credential(self):
        _Uploader.fail = True
        project = self.project()
        failed = self.service.submit(project['id'])
        self.assertEqual(failed['status'], 'failed')
        self.assertIn('上传鉴权失败', failed['error'])
        self.assertEqual(_Uploader.credentials, ['fixture-upload'])
        self.assertEqual(_Handler.requests_seen, [])

    def test_missing_upload_credential_never_uses_generation_key(self):
        self.config.config['api']['upload_api_key'] = ''
        with self.assertRaisesRegex(ReplicaError, '内置上传凭据缺失'):
            self.service.submit(self.project()['id'])
        self.assertEqual(_Uploader.credentials, [])
        self.assertEqual(_Handler.requests_seen, [])

    def test_timeout_and_unknown_creation_are_never_repeated(self):
        for model, mode in (
            ('video-v3', 'timeout'), ('video-v3', 'unknown_response'),
            ('wan-3-480', 'timeout'), ('wan-3-480', 'unknown_response'),
        ):
            with self.subTest(model=model, mode=mode):
                self.service.catalog = {model: _record_from_upstream({'id': model})}
                resolution = '480p' if model == 'wan-3-480' else '720p'
                project = self.project(model, resolution=resolution)
                if mode == 'timeout':
                    replacement = mock.patch.object(ReplicaApiClient, 'create_replica', side_effect=SubmissionUncertain('fixture'))
                else:
                    _Handler.response_payload = {'message': 'accepted without identifier'}
                    replacement = mock.patch.object(ReplicaApiClient, 'create_replica', wraps=self.api_client().create_replica)
                with replacement as create:
                    record = self.service.submit(project['id'])
                    self.assertEqual(record['status'], 'uncertain')
                    self.service.recover()
                    self.service.submit(project['id'])
                    self.service.poll(project['id'])
                    self.assertEqual(create.call_count, 1)
                    self.assertIn('待确认', record['error'])

    def test_unknown_query_status_retains_task_for_query_only_recovery(self):
        for model in ('video-v3', 'wan-3-480'):
            with self.subTest(model=model):
                _Handler.requests_seen = []
                self.service.catalog = {model: _record_from_upstream({'id': model})}
                resolution = '480p' if model == 'wan-3-480' else '720p'
                project = self.project(model, resolution=resolution)
                self.service.submit(project['id'])
                _Handler.task_status = 'provider-new-state'
                record = self.service.poll(project['id'])
                self.assertEqual(record['task_id'], 'fixture-task')
                self.assertEqual(record['status'], 'queued')
                self.assertIn('任务状态暂未确认', record['error'])
                self.service.recover()
                self.service.submit(project['id'])
                self.assertEqual(sum(row[0] == 'POST' for row in _Handler.requests_seen), 1)
                self.assertIn(('GET', '/v1/video/generations/fixture-task', {}), _Handler.requests_seen)

    def test_error_envelope_ids_are_not_mistaken_for_remote_tasks(self):
        for status in (200, 400, 401, 500):
            with self.subTest(status=status):
                _Handler.response_status = status
                _Handler.response_payload = {'id': 'error-tracking-id', 'error': {'message': 'fixture provider error'}}
                project = self.project()
                record = self.service.submit(project['id'])
                self.assertEqual(record['status'], 'uncertain')
                self.assertEqual(record['task_id'], '')
                self.service.submit(project['id'])
        self.assertEqual(sum(row[0] == 'POST' for row in _Handler.requests_seen), 4)

    def test_explicit_task_id_on_non_success_response_is_preserved_for_query(self):
        _Handler.response_status = 503
        _Handler.response_payload = {'task_id': 'accepted-before-upstream-error', 'error': {'message': 'fixture'}}
        record = self.service.submit(self.project()['id'])
        self.assertEqual(record['status'], 'queued')
        self.assertEqual(record['task_id'], 'accepted-before-upstream-error')

    def test_post_claim_validation_uses_latest_project_snapshot(self):
        project = self.project()
        claim = self.repository.claim_submission

        def save_then_claim(project_id):
            self.repository.update(project_id, prompt='使用刚保存的复刻指令', model='MiniMax-H3', resolution='768p')
            return claim(project_id)

        with mock.patch.object(self.repository, 'claim_submission', side_effect=save_then_claim):
            self.service.submit(project['id'])
        payload = _Handler.requests_seen[0][2]
        self.assertEqual(payload['model'], 'MiniMax-H3')
        self.assertTrue(payload['prompt'].startswith('使用刚保存的复刻指令'))

    def test_post_claim_invalid_edit_releases_claim_without_upload(self):
        project = self.project()
        claim = self.repository.claim_submission

        def save_then_claim(project_id):
            self.repository.update(project_id, prompt='')
            return claim(project_id)

        with mock.patch.object(self.repository, 'claim_submission', side_effect=save_then_claim):
            record = self.service.submit(project['id'])
        self.assertEqual(record['status'], 'failed')
        self.assertEqual(record['task_id'], '')
        self.assertEqual(_Uploader.seen, [])
        self.assertEqual(_Handler.requests_seen, [])

    def test_definitive_rejection_is_chinese_and_safe_to_explicitly_retry(self):
        _Handler.response_status = 401
        _Handler.response_payload = {'error': {'message': 'invalid_api_key fixture-generation https://invalid.example'}}
        project = self.project()
        failed = self.service.submit(project['id'])
        self.assertEqual(failed['status'], 'failed')
        self.assertIn('密钥无效', failed['error'])
        self.assertNotIn('fixture-generation', failed['error'])
        self.assertNotIn('https://', failed['error'])
        _Handler.response_status = 200
        _Handler.response_payload = {'id': 'fixture-retried'}
        self.assertEqual(self.service.submit(project['id'])['task_id'], 'fixture-retried')

    def test_large_reference_uses_existing_transcode_and_cleans_temporary_output(self):
        with self.video.open('r+b') as stream:
            stream.truncate(49 * 1024 * 1024)
        compressed = self.root / 'compressed.mp4'
        compressed.write_bytes(_VIDEO)
        with mock.patch('core.replica_submission.compress_reference_video', return_value=(str(compressed), 49 * 1024 * 1024, len(_VIDEO))) as transcode:
            with mock.patch('core.replica_submission.cleanup_transcoded_video') as cleanup:
                record = self.service.submit(self.project()['id'])
        self.assertEqual(record['status'], 'queued')
        transcode.assert_called_once()
        cleanup.assert_called_once_with(str(compressed))
        self.assertEqual(_Uploader.seen[0], ('videos', 'compressed.mp4'))

    def test_save_failure_retries_without_recreating(self):
        project = self.project()
        self.service.submit(project['id'])
        with mock.patch('core.video_downloader.VideoDownloader.download_video', side_effect=OSError('fixture')):
            record = self.service.poll(project['id'])
        self.assertEqual(record['status'], 'saving')
        self.assertIn('自动保存失败', record['error'])
        recovered = ReplicaService(self.config, ReplicaRepository(self.repository.path), api_client_factory=self.api_client,
                                   uploader_factory=_Uploader)
        recovered.recover()
        self.assertEqual(recovered.poll(project['id'])['status'], 'succeeded')
        self.assertEqual(sum(row[0] == 'POST' for row in _Handler.requests_seen), 1)

    def test_duration_rule_probe_failure_blocks_submission_before_upload(self):
        from tests.test_replica_capabilities import happywan_catalog
        self.service.catalog = happywan_catalog()
        project = self.project(model='happywan-s-720', ratio='9:16', resolution='720p', duration=5)
        with mock.patch('core.replica_director.probe_duration', return_value=0.0):
            with self.assertRaises(ReplicaError) as context:
                self.service.submit(project['id'])
        self.assertIn('无法读取参考视频时长，未能校验时长限制', str(context.exception))
        self.assertEqual(_Uploader.seen, [])
        self.assertEqual(_Handler.requests_seen, [])

    def test_duration_rule_reprobes_final_temporary_video_and_fails_closed(self):
        from tests.test_replica_capabilities import happywan_catalog
        self.service.catalog = happywan_catalog()
        project = self.project(model='happywan-s-720', ratio='9:16', resolution='720p', duration=10)
        with mock.patch('core.replica_director.probe_duration', return_value=10.0), \
                mock.patch('core.replica_submission.probe_duration', side_effect=[10.0, 0.0]):
            record = self.service.submit(project['id'])
        self.assertEqual(record['status'], 'failed')
        self.assertIn('无法读取参考视频时长，未能校验时长限制', record['error'])
        self.assertEqual(_Uploader.seen, [])
        self.assertEqual(_Handler.requests_seen, [])

    def test_duration_probe_failure_error_is_localized_in_english_and_chinese(self):
        from core.i18n import set_language
        from tests.test_replica_capabilities import happywan_catalog
        self.service.catalog = happywan_catalog()
        project = self.project(model='happywan-s-720', ratio='9:16', resolution='720p', duration=5)
        try:
            set_language('en-US')
            with mock.patch('core.replica_director.probe_duration', return_value=0.0):
                with self.assertRaises(ReplicaError) as english:
                    self.service.submit(project['id'])
            self.assertIn('Unable to read the reference video duration', str(english.exception))
            self.assertNotIn('无法读取', str(english.exception))
        finally:
            set_language('zh-CN')
        with mock.patch('core.replica_director.probe_duration', return_value=0.0):
            with self.assertRaises(ReplicaError) as chinese:
                self.service.submit(project['id'])
        self.assertIn('无法读取参考视频时长，未能校验时长限制', str(chinese.exception))

    def test_cancel_before_upload_is_retryable_and_never_posts(self):
        project = self.project()
        def cancel():
            raise Cancelled()
        record = self.service.submit(project['id'], check_cancel=cancel)
        self.assertEqual(record['status'], 'draft')
        self.assertEqual(_Handler.requests_seen, [])


if __name__ == '__main__':
    unittest.main()
