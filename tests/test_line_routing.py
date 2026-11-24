import copy
import unittest

from core.config_manager import DEFAULT_CONFIG
from core.line_routing import CAPABILITIES, distinct_lines, normalize_base_url, resolve_line
from core.task_state import task_signature


class BaseUrlTests(unittest.TestCase):
    def test_normalizes_host_roots_and_preserves_custom_paths(self):
        cases = (
            ('https://api.kkone.vip/', 'https://api.kkone.vip/v1'),
            ('https://api.kkone.vip/v1', 'https://api.kkone.vip/v1'),
            ('https://api.deepseek.com', 'https://api.deepseek.com/v1'),
            ('https://api.deepseek.com/', 'https://api.deepseek.com/v1'),
            ('https://host/custom', 'https://host/custom'),
            ('', ''),
            ('  HTTPS://API.KKONE.VIP/  ', 'https://API.KKONE.VIP/v1'),
            ('https://HOST/custom///', 'https://HOST/custom'),
        )
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(normalize_base_url(value), expected)

    def test_default_video_signature_is_unchanged(self):
        from core.line_routing import resolve_line

        config = copy.deepcopy(DEFAULT_CONFIG)
        old_base_url = config['api']['base_url']
        video_line = resolve_line(config, 'video')
        task = dict(prompt_path='prompt.txt', images=[], _original_prompt='固定提示词')
        params = dict(duration=8, aspect_ratio='16:9', resolution='720p', generate_audio=True)
        self.assertEqual(video_line['base_url'], old_base_url)
        self.assertEqual(
            task_signature(task, 'video-v3', params, video_line['base_url']),
            '637c44fe160c763e0b3524031d3b7d29c7e4bfd485694fc5bc953a4dc2d8f50f')


class LineResolutionTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            'api': {'base_url': 'https://active.example/', 'api_key': 'active-secret'},
            'line_routing': {'video': 'active', 'chat': 'text', 'image': 'image'},
            'stations': [
                {'id': 'text', 'enabled': True, 'base_url': 'https://text.example', 'api_key': 'text-secret'},
                {'id': 'image', 'enabled': True, 'base_url': 'https://image.example/v1/',
                 'api_key': 'image-secret', 'upload_url': 'https://uploads.example'},
                {'id': 'disabled', 'enabled': False, 'base_url': 'https://disabled.example',
                 'api_key': 'disabled-secret'},
            ],
        }

    def test_every_capability_uses_builtin_with_current_credentials(self):
        from core.builtin_relay import BUILTIN_RELAY
        for capability in CAPABILITIES:
            with self.subTest(capability=capability):
                line = resolve_line(self.config, capability)
                self.assertEqual(line['source'], 'active')
                self.assertEqual(line['base_url'], BUILTIN_RELAY['base_url'])
                self.assertEqual(line['upload_url'], BUILTIN_RELAY['upload_url'])
                self.assertEqual(line['api_key'], 'active-secret')
                self.assertEqual(line['upload_api_key'], '')

    def test_distinct_lines_ignores_other_station_routes(self):
        lines = distinct_lines(self.config)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]['source'], 'active')
        self.assertEqual(CAPABILITIES, ('video', 'chat', 'image'))

    def test_resolver_does_not_put_secrets_in_failure_text(self):
        secret = self.config['api']['api_key']
        self.config['line_routing'] = {'video': object()}
        try:
            resolve_line(self.config, 'video')
        except Exception as error:
            self.assertNotIn(secret, str(error))
        else:
            self.assertEqual(resolve_line(self.config, 'video')['api_key'], secret)


if __name__ == '__main__':
    unittest.main()
