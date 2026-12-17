"""Real HTTP against a local fixture; never represents a paid provider run."""
import json
from contextlib import ExitStack
from io import BytesIO
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests
from urllib3.exceptions import MaxRetryError, NewConnectionError, ProtocolError

from core.api_client import ApiClient, GROK, V3_MODELS
from core.builtin_relay import BUILTIN_RELAY
from core.image_uploader import ImageUploader, upload_credentials, DEFAULT_UPLOAD_URL
from core.video_downloader import VideoDownloader
from core.http_client import RequestError, Cancelled, HttpClient


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, payload, status=200):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        self.server.calls.append((self.path, dict(self.headers), body))
        if self.path == '/upload':
            if b'bad-image' in body:
                self.respond({'error': 'broken upload'}, 500)
            else:
                self.respond({'data': {'files': [{'url': self.server.base + '/image.png'}]}})
        elif self.server.reject:
            self.respond({'error': 'invalid secret-test'}, 401)
        else:
            number = sum(1 for path, _, _ in self.server.calls if path != '/upload')
            self.respond({'id': 'wrong-priority', 'data': {'task_id': 'task-' + str(number)}})

    def do_GET(self):
        self.server.gets.append(self.path)
        if self.path == '/download' or self.path == '/truncated':
            data = b'local-video-fixture' * 10000
            self.send_response(200)
            self.send_header('Content-Length', str(len(data) + (50 if self.path == '/truncated' else 0)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == '/resume':
            data = b'R' * 300000
            start = 0
            range_header = self.headers.get('Range')
            if range_header:
                self.server.ranges.append(range_header)
                start = int(range_header.split('=', 1)[1].split('-', 1)[0])
            if start == 0:
                part = data[:65536]
                self.close_connection = True
                self.send_response(200)
                self.send_header('Content-Type', 'video/mp4')
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Accept-Ranges', 'bytes')
                self.send_header('Connection', 'close')
                self.end_headers()
                self.wfile.write(part)
                return
            rest = data[start:]
            self.send_response(206)
            self.send_header('Content-Type', 'video/mp4')
            self.send_header('Content-Range', f'bytes {start}-{len(data) - 1}/{len(data)}')
            self.send_header('Content-Length', str(len(rest)))
            self.end_headers()
            self.wfile.write(rest)
        elif self.path in ('/models', '/v1/models') or 'connection-check' in self.path:
            self.respond({'data': getattr(self.server, 'models', [])},
                         401 if self.server.reject else 200)
        else:
            task = self.path.split('/')[-1]
            n = self.server.polls.get(task, 0) + 1
            self.server.polls[task] = n
            if self.server.always_processing or n == 1:
                self.respond({'data': {'status': 'PROCESSING', 'progress': '45%'}})
            elif getattr(self.server, 'suppress_result_url', 0) > 0:
                self.server.suppress_result_url -= 1
                self.respond({'data': {'status': 'succeeded', 'progress': 100}})
            else:
                self.respond({'data': {'status': 'succeeded', 'progress': 100,
                                      'result_url': self.server.base + '/download',
                                      'video_url': 'wrong-priority'}})


class LocalServer:
    def __enter__(self):
        with ExitStack() as stack:
            self.server = ThreadingHTTPServer(('127.0.0.1', 0), FixtureHandler)
            stack.callback(self.server.server_close)
            self.server.calls = []; self.server.gets = []; self.server.polls = {}
            self.server.reject = False; self.server.always_processing = False
            self.server.ranges = []; self.server.suppress_result_url = 0
            self.server.base = f'http://127.0.0.1:{self.server.server_port}'
            upload_url = self.server.base + '/upload'
            stack.enter_context(patch.dict(BUILTIN_RELAY, base_url=self.server.base, upload_url=upload_url))
            stack.enter_context(patch('core.image_uploader.DEFAULT_UPLOAD_URL', upload_url))
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
            stack.callback(self.thread.join)
            stack.callback(self.server.shutdown)
            self._cleanup = stack.pop_all()
            return self.server

    def __exit__(self, exc_type=None, exc_value=None, traceback=None):
        return self._cleanup.__exit__(exc_type, exc_value, traceback)


class HttpTests(unittest.TestCase):
    def test_query_classifies_remote_reference_failure_without_changing_status_or_raw(self):
        error = dict(code='video_generation_failed', message='远程图片下载后校验失败')
        for raw in (dict(status='failed', error=error), dict(status='failed', **error),
                    dict(data=dict(status='error', error=error)), dict(task=dict(status='failed', error=error))):
            with self.subTest(raw=raw):
                session = MagicMock()
                response = session.request.return_value.__enter__.return_value
                response.json.return_value = raw
                session.request.return_value.status_code = 200
                client = ApiClient('http://localhost', 'fixture', session=session)
                self.addCleanup(client.close)
                result = client.query_task('paid-reference', 'MiniMax-H3')
                self.assertEqual(result['status'], 'failed')
                self.assertEqual(result['raw'], raw)
                self.assertEqual(result['failure']['category'], 'upstream_reference_fetch_failed')
                self.assertEqual(result['failure']['code'], error['code'])
                self.assertEqual(result['failure']['message'], error['message'])
                for text in ('服务商侧', '可直接重试', 'JPEG/PNG', '图床对模型侧可达'):
                    self.assertIn(text, result['failure']['guidance'])
                self.assertEqual(session.request.call_count, 1)

    def test_query_maps_submitted_and_not_start_statuses_to_queued(self):
        for status in ('SUBMITTED', 'NOT_START', 'NOT_STARTED'):
            with self.subTest(status=status):
                session = MagicMock()
                response = session.request.return_value.__enter__.return_value
                session.request.return_value.status_code = 200
                response.json.return_value = {'code': 'success', 'data': {'status': status}}
                client = ApiClient('http://localhost', 'fixture', session=session)
                self.addCleanup(client.close)
                result = client.query_task('queued-task', 'video-v2')
                self.assertEqual(result['status'], 'queued')

    def test_query_maps_failure_status_to_failed(self):
        session = MagicMock()
        response = session.request.return_value.__enter__.return_value
        session.request.return_value.status_code = 200
        response.json.return_value = dict(status='failure', progress=50)
        client = ApiClient('http://localhost', 'fixture', session=session)
        self.addCleanup(client.close)
        result = client.query_task('paid-failure', 'video-v2')
        self.assertEqual(result['status'], 'failed')

    def test_reference_classification_requires_failed_status_matching_code_and_message(self):
        for status, code, message in (
                ('processing', 'video_generation_failed', '远程图片下载后校验失败'),
                ('failed', 'invalid_image', '远程图片下载后校验失败'),
                ('failed', 'video_generation_failed', '本地图片损坏'),
                ('failed', 'video_generation_failed', None)):
            with self.subTest(status=status, code=code, message=message):
                session = MagicMock()
                session.request.return_value.status_code = 200
                response = session.request.return_value.__enter__.return_value
                response.json.return_value = dict(status=status, error=dict(code=code, message=message))
                client = ApiClient('http://localhost', 'fixture', session=session)
                self.addCleanup(client.close)
                result = client.query_task('paid-reference', 'video-v2')
                self.assertEqual(result['status'], status)
                self.assertNotIn('failure', result)

    def test_remote_reference_download_message_is_classified_without_validation_suffix(self):
        session = MagicMock()
        session.request.return_value.status_code = 200
        response = session.request.return_value.__enter__.return_value
        response.json.return_value = dict(status='failed', error=dict(
            code='video_generation_failed', message='远程图片下载超时'))
        client = ApiClient('http://localhost', 'fixture', session=session)
        self.addCleanup(client.close)
        result = client.query_task('paid-reference', 'video-v2')
        self.assertEqual(result['failure']['category'], 'upstream_reference_fetch_failed')

    def test_custom_image_host_does_not_receive_provider_key(self):
        self.assertEqual(upload_credentials(dict(api_key='provider-key')), (DEFAULT_UPLOAD_URL, ''))
        self.assertEqual(upload_credentials(dict(api_key='provider-key', upload_api_key='upload-token')),
                         (DEFAULT_UPLOAD_URL, 'upload-token'))
        self.assertEqual(upload_credentials(dict(api_key='provider-key', upload_url='https://custom.invalid/upload')),
                         (DEFAULT_UPLOAD_URL, ''))
        self.assertEqual(upload_credentials(dict(api_key='provider-key', upload_url='https://custom.invalid/upload', upload_api_key='image-key')),
                         (DEFAULT_UPLOAD_URL, 'image-key'))

    def test_default_upload_host_never_falls_back_to_generation_key(self):
        from core.http_client import RequestError
        session = Mock(); session.request.return_value.status_code = 401
        session.request.return_value._content = b'{"error":"upload token required"}'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'reference.mp4'
            path.write_bytes(b'media')
            manager = Mock()
            manager.config = {'api': {'api_key': 'generation-secret', 'upload_url': DEFAULT_UPLOAD_URL,
                                      'upload_api_key': ''}}
            uploader = ImageUploader.from_config(manager, session=session)
            with self.assertRaises(RequestError):
                uploader.upload_file(path, kind='videos')
            session.request.assert_not_called()
            uploader.close()

    def test_all_requests_use_connect_and_read_timeouts(self):
        session = Mock()
        session.request.return_value.status_code = 200
        client = HttpClient(' key-with-surrounding-spaces ', session=session)
        client.request('GET', 'http://localhost/example')
        self.assertEqual(session.request.call_args.kwargs['timeout'], (10, 30))
        self.assertEqual(session.request.call_args.kwargs['headers']['Authorization'], 'Bearer key-with-surrounding-spaces')

    def test_proxy_failure_retries_once_on_direct_session(self):
        session = Mock()
        session.request.side_effect = requests.exceptions.ProxyError('proxy refused')
        direct = Mock()
        direct.proxies = {}
        direct.request.return_value.status_code = 200
        logs = []
        client = HttpClient('fixture-key', session=session, direct_session=direct,
                            log=lambda message, level='info': logs.append((message, level)))
        files = [('image', ('fixture.png', b'fixture-image', 'image/png'))]
        response = client.request('POST', 'http://localhost/example', data={'model': 'fixture'}, files=files,
                                  timeout=(15, 300), stream=True, headers={'X-Fixture': 'same'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(session.request.call_count, 1)
        self.assertEqual(direct.request.call_count, 1)
        self.assertFalse(direct.trust_env)
        self.assertIsNone(direct.proxies.get('http'))
        self.assertIsNone(direct.proxies.get('https'))
        self.assertEqual(session.request.call_args, direct.request.call_args)
        self.assertNotIn('proxies', direct.request.call_args.kwargs)
        self.assertTrue(any('直连重试一次' in message for message, _ in logs))

    def test_connect_timeout_retries_once_with_lazy_direct_session(self):
        session = Mock()
        session.request.side_effect = requests.exceptions.ConnectTimeout('connect timeout')
        direct = Mock()
        direct.proxies = {}
        direct.request.return_value.status_code = 200
        with patch('core.http_client.requests.Session', return_value=direct) as factory:
            logs = []
            client = HttpClient(session=session, log=lambda message, level='info': logs.append((message, level)))
            response = client.request('GET', 'http://localhost/example')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(session.request.call_count, 1)
        self.assertEqual(direct.request.call_count, 1)
        factory.assert_called_once_with()
        self.assertFalse(direct.trust_env)
        self.assertTrue(any('直连重试一次' in message for message, _ in logs))

    def test_confirmed_connection_establishment_failure_retries_direct(self):
        refused = NewConnectionError(None, 'fixture connection refused')
        for reason in (refused, MaxRetryError(None, 'http://localhost/example', reason=refused)):
            with self.subTest(reason=type(reason).__name__):
                session, direct = Mock(), Mock()
                session.request.side_effect = requests.exceptions.ConnectionError(reason)
                direct.request.return_value.status_code = 200
                client = HttpClient(session=session, direct_session=direct, log=lambda *args: None)
                response = client.request('POST', 'http://localhost/example', json={'fixture': True})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(session.request.call_count, 1)
                self.assertEqual(direct.request.call_count, 1)

    def test_ambiguous_connection_error_does_not_replay_a_submitted_request(self):
        from http.client import RemoteDisconnected

        for reason in ('connection lost', ProtocolError(
                'Connection aborted', RemoteDisconnected('server accepted body then closed'))):
            with self.subTest(reason=type(reason).__name__):
                session, direct = Mock(), Mock()
                session.request.side_effect = requests.exceptions.ConnectionError(reason)
                client = HttpClient(session=session, direct_session=direct, log=lambda *args: None)
                with self.assertRaises(RequestError) as caught:
                    client.request('POST', 'http://localhost/example', json={'fixture': True})
                self.assertFalse(caught.exception.retry_safe)
                self.assertEqual(session.request.call_count, 1)
                direct.request.assert_not_called()

    def test_proxy_retry_rewinds_multipart_stream_to_original_position(self):
        stream = BytesIO(b'prefix:fixture-image')
        stream.seek(len(b'prefix:'))
        payloads = []

        def failed_request(*args, **kwargs):
            payloads.append(kwargs['files']['image'][1].read())
            raise requests.exceptions.ProxyError('proxy refused')

        def direct_request(*args, **kwargs):
            payloads.append(kwargs['files']['image'][1].read())
            response = Mock()
            response.status_code = 200
            return response

        session, direct = Mock(), Mock()
        session.request.side_effect = failed_request
        direct.request.side_effect = direct_request
        client = HttpClient(session=session, direct_session=direct, log=lambda *args: None)
        client.request('POST', 'http://localhost/upload', files={'image': ('fixture.png', stream)})
        self.assertEqual(payloads, [b'fixture-image', b'fixture-image'])
        self.assertEqual(session.request.call_count, 1)
        self.assertEqual(direct.request.call_count, 1)

    def test_non_rewindable_multipart_stream_does_not_retry_empty_payload(self):
        stream = Mock()
        stream.tell.side_effect = OSError('not seekable')
        session, direct = Mock(), Mock()
        session.request.side_effect = requests.exceptions.ProxyError('proxy refused')
        client = HttpClient(session=session, direct_session=direct, log=lambda *args: None)
        with self.assertRaises(RequestError):
            client.request('POST', 'http://localhost/upload', files={'image': ('fixture.png', stream)})
        direct.request.assert_not_called()

    def test_multipart_generator_is_preserved_for_primary_and_direct_request(self):
        session, direct = Mock(), Mock()
        session.request.side_effect = requests.exceptions.ProxyError('proxy refused')
        direct.request.return_value.status_code = 200
        files = [('image', ('fixture.png', b'fixture-image', 'image/png'))]
        client = HttpClient(session=session, direct_session=direct, log=lambda *args: None)
        client.request('POST', 'http://localhost/upload', files=iter(files))
        self.assertEqual(session.request.call_args.kwargs['files'], files)
        self.assertEqual(direct.request.call_args.kwargs['files'], files)

    def test_direct_failure_is_wrapped_after_one_retry(self):
        session = Mock()
        direct = Mock()
        session.request.side_effect = requests.exceptions.ProxyError('proxy refused')
        direct.request.side_effect = requests.exceptions.ProxyError('direct refused fixture-secret')
        client = HttpClient('fixture-secret', session=session, direct_session=direct, log=lambda *args: None)
        with self.assertRaises(RequestError) as caught:
            client.request('GET', 'http://localhost/example')
        self.assertEqual(session.request.call_count, 1)
        self.assertEqual(direct.request.call_count, 1)
        self.assertNotIn('fixture-secret', str(caught.exception))
        self.assertTrue(caught.exception.retry_safe)

    def test_http_error_does_not_retry_direct(self):
        for status in (400, 401):
            with self.subTest(status=status):
                session = Mock()
                response = session.request.return_value
                response.status_code = status
                response.text = 'invalid secret-test'
                direct = Mock()
                client = HttpClient('secret-test', session=session, direct_session=direct, log=lambda *args: None)
                with self.assertRaisesRegex(RequestError, f'HTTP {status}') as caught:
                    client.request('GET', 'http://localhost/example')
                self.assertEqual(direct.request.call_count, 0)
                self.assertNotIn('secret-test', str(caught.exception))

    def test_body_read_error_does_not_retry_direct(self):
        for error_type in (requests.exceptions.ChunkedEncodingError, requests.exceptions.ContentDecodingError,
                           requests.exceptions.ReadTimeout, requests.exceptions.SSLError):
            with self.subTest(error_type=error_type):
                session = Mock()
                session.request.side_effect = error_type('connection dropped while reading')
                direct = Mock()
                client = HttpClient(session=session, direct_session=direct, log=lambda *args: None)
                with self.assertRaises(RequestError) as caught:
                    client.request('GET', 'http://localhost/example')
                self.assertEqual(direct.request.call_count, 0)
                self.assertFalse(caught.exception.retry_safe)

    def test_error_with_received_response_does_not_retry_direct(self):
        session = Mock()
        received = requests.Response()
        received.status_code = 200
        session.request.side_effect = requests.exceptions.ConnectionError('response interrupted', response=received)
        direct = Mock()
        client = HttpClient(session=session, direct_session=direct, log=lambda *args: None)
        with self.assertRaises(RequestError):
            client.request('GET', 'http://localhost/example')
        self.assertEqual(direct.request.call_count, 0)

    def test_direct_session_is_cached_and_closed_with_primary(self):
        session = Mock()
        session.request.side_effect = requests.exceptions.ProxyError('proxy refused')
        direct = Mock()
        direct.request.return_value.status_code = 200
        with patch('core.http_client.requests.Session', return_value=direct) as factory:
            client = HttpClient(session=session, log=lambda *args: None)
            client.request('GET', 'http://localhost/first')
            client.request('GET', 'http://localhost/second')
            client.close()
        factory.assert_called_once_with()
        self.assertEqual(direct.request.call_count, 2)
        session.close.assert_called_once_with()
        direct.close.assert_called_once_with()

    def test_request_value_error_is_not_retried_or_wrapped(self):
        session = Mock()
        session.request.side_effect = ValueError('invalid multipart file')
        direct = Mock()
        client = HttpClient(session=session, direct_session=direct, log=lambda *args: None)
        with self.assertRaisesRegex(ValueError, 'invalid multipart file'):
            client.request('POST', 'http://localhost/example')
        self.assertEqual(direct.request.call_count, 0)

    def test_every_model_payload_and_query_auth(self):
        with LocalServer() as server, tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / '图片.png'; path.write_bytes(b'actual-image-bytes')
            client = ApiClient(' ' + server.base + '/ ', ' secret-test ', log=lambda *args: None)
            params = dict(duration=10, aspect_ratio='9:16', resolution='720p', generate_audio=False)
            v3_resolutions = {
                'video-v3-480p': '480p',
                'video-v3-flash-480p': '480p',
                'wan-3-480': '480p',
                'video-v3-480P（按条计费）': '480p',
                'video-v3-1080P（按条计费）': '1080p',
            }
            for model in ['video-v1', 'video-v2', 'video-v2-fast', *sorted(V3_MODELS), 'MiniMax-H3', GROK]:
                resolution = '4K' if model == 'MiniMax-H3' else v3_resolutions.get(model, '720p')
                values = dict(params, resolution=resolution)
                task = client.create_task(model, '@参考图1 汽车', [str(path)] if model == GROK else ['https://image'], values)
                self.assertTrue(task.startswith('task-'))
                endpoint, headers, body = server.calls[-1]
                self.assertEqual(headers['Authorization'], 'Bearer secret-test')
                self.assertEqual(headers['Accept'], 'application/json')
                self.assertEqual(endpoint, '/videos' if model in ('MiniMax-H3', GROK) else '/video/generations')
                if model == GROK:
                    self.assertIn('multipart/form-data', headers['Content-Type'])
                    self.assertIn(b'name="input_reference"', body)
                    self.assertIn(b'actual-image-bytes', body)
                else:
                    payload = json.loads(body)
                    self.assertEqual(payload['images'], ['https://image'])
                    self.assertEqual(payload['prompt'], '@Image1 汽车' if model in {'video-v2', 'video-v2-fast'} else '@参考图1 汽车')
                    if model in V3_MODELS:
                        self.assertEqual(payload['resolution'], resolution)
                        self.assertEqual(payload['ratio'], '9:16')
                        self.assertNotIn('aspect_ratio', payload)
                    elif model == 'MiniMax-H3':
                        self.assertEqual(payload['workflow_id'], 'cf-multi-reference')
                        self.assertEqual(payload['seconds'], 10)
                        self.assertEqual(payload['aspect_ratio'], '9:16')
                    else:
                        self.assertEqual(payload['duration'], 10)
                self.assertEqual(client.query_task(task, model)['progress'], 45)
                final = client.query_task(task, model)
                self.assertEqual(final['status'], 'completed')
                self.assertEqual(final['result_url'], server.base + '/download')
            client.create_task(GROK, 'text only', [], params)
            self.assertIn('multipart/form-data', server.calls[-1][1]['Content-Type'])
            client.create_task('MiniMax-H3', 'text', [], dict(params, resolution='768p'))
            self.assertEqual(json.loads(server.calls[-1][2])['workflow_id'], 'text-to-video')
            self.assertTrue(client.test_connection())
            server.reject = True
            self.assertFalse(client.test_connection())
            with self.assertRaisesRegex(RequestError, 'HTTP 401') as caught:
                client.create_task('video-v1', 'text', [], params)
            self.assertNotIn('secret-test', str(caught.exception))
            client.close()

    def test_happywan_uses_videos_endpoint_and_docs_limits(self):
        from tests.test_replica_capabilities import happywan_catalog
        catalog = happywan_catalog()
        with LocalServer() as server:
            client = ApiClient(' ' + server.base + '/ ', ' secret-test ', log=lambda *args: None)
            params = dict(duration=8, aspect_ratio='9:16', resolution='720p')
            task = client.create_task('happywan-s-720', '@参考图1 商品', ['https://image'], params, catalog)
            self.assertTrue(task.startswith('task-'))
            endpoint, headers, body = server.calls[-1]
            self.assertEqual(headers['Authorization'], 'Bearer secret-test')
            self.assertEqual(endpoint, '/videos')
            payload = json.loads(body)
            self.assertEqual(payload['ratio'], '9:16')
            self.assertEqual(payload['duration'], 8)
            self.assertEqual(payload['resolution'], '720p')
            self.assertEqual(payload['images'], ['https://image'])
            self.assertNotIn('bypass_face_check', payload)
            self.assertNotIn('generate_audio', payload)
            self.assertEqual(client.query_task(task, 'happywan-s-720', catalog)['progress'], 45)
            self.assertEqual(server.gets[-1], '/videos/' + task)
            client.close()


    def test_docs_json_family_uses_videos_endpoint_without_name_rule(self):
        from tests.test_replica_capabilities import docs_json_catalog
        catalog = docs_json_catalog()
        with LocalServer() as server:
            client = ApiClient(' ' + server.base + '/ ', ' secret-test ', log=lambda *args: None)
            params = dict(duration=8, aspect_ratio='9:16', resolution='720p')
            task = client.create_task('PixVerse-V7', '@参考图1 商品', ['https://image'], params, catalog)
            self.assertTrue(task.startswith('task-'))
            endpoint, headers, body = server.calls[-1]
            self.assertEqual(endpoint, '/videos')
            payload = json.loads(body)
            self.assertEqual(payload['ratio'], '9:16')
            self.assertEqual(payload['duration'], 8)
            self.assertEqual(payload['resolution'], '720p')
            self.assertNotIn('bypass_face_check', payload)
            self.assertNotIn('generate_audio', payload)
            self.assertEqual(client.query_task(task, 'PixVerse-V7', catalog)['progress'], 45)
            self.assertEqual(server.gets[-1], '/videos/' + task)
            client.close()

    def test_kling_docs_models_use_video_generations_endpoint_without_v3_fields(self):
        from tests.test_replica_capabilities import kling_docs_catalog
        catalog = kling_docs_catalog()
        with LocalServer() as server:
            client = ApiClient(' ' + server.base + '/ ', ' secret-test ', log=lambda *args: None)
            params = dict(duration=10, aspect_ratio='21:9', resolution='1080p')
            task = client.create_task('kling4.5-1080', '@参考图1 商品', ['https://image'], params, catalog)
            self.assertTrue(task.startswith('task-'))
            endpoint, headers, body = server.calls[-1]
            self.assertEqual(endpoint, '/video/generations')
            self.assertEqual(headers['Authorization'], 'Bearer secret-test')
            payload = json.loads(body)
            self.assertEqual(payload['model'], 'kling4.5-1080')
            self.assertEqual(payload['duration'], 10)
            self.assertEqual(payload['ratio'], '21:9')
            self.assertEqual(payload['resolution'], '1080p')
            self.assertEqual(payload['images'], ['https://image'])
            for field in ('bypass_face_check', 'generate_audio', 'seed'):
                self.assertNotIn(field, payload)
            self.assertEqual(client.query_task(task, 'kling4.5-1080', catalog)['progress'], 45)
            self.assertEqual(server.gets[-1], '/video/generations/' + task)
            client.close()

    def test_upload_order_download_skip_truncation_and_cancel(self):
        with LocalServer() as server, tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            good = root / '好.png'; good.write_bytes(b'good-image')
            bad = root / '坏.png'; bad.write_bytes(b'bad-image')
            uploader = ImageUploader(server.base + '/upload', 'fixture-upload-token', log=lambda *args: None)
            urls = uploader.upload_images([good, bad, good])
            self.assertEqual(urls, [server.base + '/image.png', None, server.base + '/image.png'])
            self.assertIn(b'name="files"', server.calls[0][2])
            downloader = VideoDownloader(log=lambda *args: None)
            target = Path(downloader.download_video(server.base + '/download', root, '003_汽车.mp4'))
            self.assertEqual(target.read_bytes(), b'local-video-fixture' * 10000)
            gets = len(server.gets)
            downloader.download_video(server.base + '/download', root, target.name)
            self.assertEqual(len(server.gets), gets)
            downloader.overwrite_existing = True
            with self.assertRaises(Exception):
                downloader.download_video(server.base + '/truncated', root, target.name)
            self.assertEqual(target.stat().st_size, 190000)
            count = [0]
            def cancel():
                count[0] += 1
                if count[0] > 1:
                    raise Cancelled()
            downloader.check_cancel = cancel
            with self.assertRaises(Cancelled):
                downloader.download_video(server.base + '/download', root, 'cancelled.mp4')
            self.assertFalse((root / 'cancelled.mp4').exists())
            self.assertFalse(list(root.glob('*.part')))
            downloader.check_cancel = lambda: None
            resumed = Path(downloader.download_video(server.base + '/resume', root, '断点.mp4'))
            self.assertEqual(resumed.read_bytes(), b'R' * 300000)
            self.assertTrue(server.ranges)
            self.assertTrue(server.ranges[0].startswith('bytes='))
            uploader.close(); downloader.close()


if __name__ == '__main__':
    unittest.main()
