"""Settings route and upload-field probes stay offline and capability-aware."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QAbstractButton, QCheckBox

from core.config_manager import ConfigManager
from core.i18n import current_language, set_language, tr
from core.line_routing import resolve_line
from ui.main_window import MainWindow
from ui.pages.settings_page import SettingsPage
from test_task_manager import wait_until


class ProbeFormattingTests(unittest.TestCase):
    def test_multiline_details_stay_on_one_capability_line_in_both_languages(self):
        original_language = current_language()
        self.addCleanup(set_language, original_language)
        formatter = SimpleNamespace(
            _friendly_probe_detail=lambda result: result['message'],
            _dedupe_probe_lines=SettingsPage._dedupe_probe_lines,
        )
        for language in ('zh-CN', 'en-US'):
            with self.subTest(language=language):
                set_language(language)
                title = tr('视频 API')
                result = dict(ok=True, message='fixture first\nfixture first\nfixture second')
                line = SettingsPage._format_probe_line(formatter, title, result, 'video')
                self.assertEqual(line, f"{title}：{tr('成功')} · fixture first；fixture second")

    def test_duplicate_raw_details_and_capability_lines_are_deduplicated_in_both_languages(self):
        original_language = current_language()
        self.addCleanup(set_language, original_language)
        raw = 'HTTPSConnectionPool(host=probe.invalid): SSLError: handshake failed'
        for language in ('zh-CN', 'en-US'):
            with self.subTest(language=language):
                set_language(language)
                header = f"{tr('视频 API')}：{tr('失败')} · {raw}"
                self.assertEqual(SettingsPage._dedupe_probe_lines(
                    '\n'.join((header, raw, header, raw))), header)


class LineProbeSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.network = patch('requests.sessions.Session.request',
                             side_effect=AssertionError('settings probe test must remain offline'))
        self.network.start()
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.config.config['api'].update(base_url='https://active.invalid/v1', api_key='fixture-active')
        self.config.config['stations'] = [dict(
            id='station-a', name='Station A', enabled=True, base_url='https://station.invalid/v1',
            api_key='fixture-station', upload_url='', upload_api_key='', capabilities=['video', 'llm'])]
        self.config.config['line_routing'].update(video='station-a', chat='active', image='station-a')
        self.config.save_config()
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.settings = self.window.settings_page

    def tearDown(self):
        self.window.close()
        wait_until(lambda: not self.window._background_busy())
        self.window.deleteLater()
        QTest.qWait(30)
        self.network.stop()
        self.temp.cleanup()

    def test_successful_http_status_is_not_formatted_as_an_error(self):
        self.assertEqual(self.settings._friendly_probe_detail(dict(
            ok=True, status_code=200, message='文本调用成功')), '文本调用成功')

    def test_legacy_timeout_errors_are_shown_as_chinese(self):
        for raw in ('ReadTimeout: timed out', 'ConnectTimeout: connection timed out'):
            with self.subTest(raw=raw):
                self.assertEqual(self.settings._friendly_probe_detail(dict(ok=False, message=raw)),
                                 '连接中转站超时，请检查网络或代理后重试')

    def test_connection_checks_all_builtin_routes_and_reports_success(self):
        from core.builtin_relay import BUILTIN_RELAY
        with patch('ui.pages.settings_page.probe_line', return_value=dict(ok=True)) as probe, \
                patch('ui.pages.settings_page.probe_upload') as upload, \
                patch.object(self.settings, '_notice') as notice:
            self.settings.test_connection()
            wait_until(lambda: not self.settings.jobs.busy)
        self.assertEqual([call.args[2] for call in probe.call_args_list], ['video', 'chat', 'image'])
        for call in probe.call_args_list:
            self.assertEqual(call.args[:2], (BUILTIN_RELAY['base_url'], 'fixture-active'))
        upload.assert_not_called()
        notice.assert_called_once_with('API Key 已生效', True)

    def test_connection_failure_is_chinese_and_never_shows_endpoint_or_key(self):
        sensitive = 'fixture-active https://private.invalid/ SSLError'
        results = [dict(ok=True), dict(ok=False, status_code=401, message=sensitive), dict(ok=True)]
        with patch('ui.pages.settings_page.probe_line', side_effect=results), \
                patch.object(self.settings, '_notice') as notice:
            self.settings.test_connection()
            wait_until(lambda: not self.settings.jobs.busy)
        notice.assert_called_once()
        message = notice.call_args.args[0]
        self.assertIn('鉴权失败', message)
        self.assertNotIn('fixture-active', message)
        self.assertNotIn('https://', message)
        self.assertNotIn('SSLError', message)
        self.assertFalse(notice.call_args.args[1])
        self.assertTrue(self.settings.test_button.isEnabled())

    def test_connection_classifies_failure_and_restores_button(self):
        for failure, expected in (
                (dict(ok=False, status_code=403, message='raw fixture'), '鉴权失败'),
                (dict(ok=False, status_code=429, message='raw fixture'), '请求受限'),
                (dict(ok=False, status_code=503, message='raw fixture'), '服务暂时不可用'),
                (dict(ok=False, message='SSLError: https://private.invalid'), '连接失败')):
            with self.subTest(failure=failure), \
                    patch('ui.pages.settings_page.probe_line', side_effect=[failure, dict(ok=True), dict(ok=True)]), \
                    patch.object(self.settings, '_notice') as notice:
                self.settings.test_connection()
                wait_until(lambda: not self.settings.jobs.busy)
                message = notice.call_args.args[0]
                self.assertIn(expected, message)
                self.assertNotIn('raw fixture', message)
                self.assertNotIn('https://', message)
                self.assertNotIn('SSLError', message)
                self.assertTrue(self.settings.test_button.isEnabled())

    def test_probe_exception_does_not_expose_exception_or_stop_other_capabilities(self):
        with patch('ui.pages.settings_page.probe_line', side_effect=[
                RuntimeError('fixture-active https://private.invalid'), dict(ok=True), dict(ok=True)]) as probe, \
                patch.object(self.settings, '_notice') as notice:
            self.settings.test_connection()
            wait_until(lambda: not self.settings.jobs.busy)
        self.assertEqual(probe.call_count, 3)
        self.assertIn('连接失败', notice.call_args.args[0])
        self.assertNotIn('fixture-active', notice.call_args.args[0])
        self.assertNotIn('https://', notice.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
