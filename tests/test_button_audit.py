"""Click business buttons with isolated config and blocked external boundaries."""
import os
import tempfile
import unittest
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtCore import QPoint, Qt, QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QAbstractButton, QLabel
from qfluentwidgets import LineEdit

from core.builtin_relay import BUILTIN_RELAY
from core.config_manager import ConfigManager
from core.line_routing import resolve_line
from ui.main_window import MainWindow
from ui.pages.workspace_page import WorkspacePage
try:
    from .test_task_manager import wait_until
except ImportError:
    from test_task_manager import wait_until


class ButtonAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patches = ExitStack()
        self.network = self.patches.enter_context(patch('requests.sessions.Session.request',
            side_effect=AssertionError('button audit must not access the network')))
        self.history_handlers = {name: self.patches.enter_context(patch.object(WorkspacePage, name, autospec=True))
                                 for name in ('redownload', 'resolve_submission', 'regenerate')}
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.config.config['api'].update(base_url='https://buttons.invalid/v1', api_key='fixture-only',
                                         upload_api_key='fixture-upload')
        self.config.config['stations'] = [dict(id='alpha', name='Alpha', base_url='https://alpha.invalid/v1',
            api_key='fixture-alpha', upload_url='', upload_api_key='', capabilities=['video'])]
        self.config.config['stations_active'] = ''
        self.config.config['updates']['check_on_start'] = False
        self.config.save_config()
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.show()
        self.settings = self.window.settings_page
        QTest.qWait(60)

    def tearDown(self):
        try:
            self.window.close()
            wait_until(lambda: not self.window._background_busy())
            self.window.deleteLater()
            QTest.qWait(50)
            self.network.assert_not_called()
        finally:
            self.patches.close()
            self.temp.cleanup()

    def button(self, widget, text=None, tooltip=None):
        buttons = [button for button in widget.findChildren(QAbstractButton)
                   if (text is None or button.text() == text)
                   and (tooltip is None or button.toolTip() == tooltip)]
        self.assertEqual(len(buttons), 1, [(b.text(), b.toolTip()) for b in buttons])
        return buttons[0]

    def test_all_settings_navigation_and_builtin_connection_fields(self):
        for key, button in list(self.settings._page_buttons.items()):
            button.click()
            self.assertEqual(self.settings._current_page_key(), key)
        self.settings._page_buttons['api'].click()
        content = self.settings._pages['api'][1]
        self.assertEqual(content.findChildren(LineEdit), [self.settings.api_key])
        labels = ' '.join(label.text() for label in content.findChildren(QLabel))
        self.assertIn('内置中转站 · aigcjiance', labels)
        self.assertIn('已内置', labels)
        self.assertNotIn('https://', labels)
        self.assertNotIn('station-new', self.settings._pages)
        self.assertFalse(any(key.startswith('station:') for key in self.settings._pages))
        buttons = [button.text() for button in self.settings.findChildren(QAbstractButton)]
        for text in ('新增中转站', '删除该中转站', '设为当前', '官方 DeepSeek'):
            self.assertFalse(any(text in label for label in buttons), text)

    def test_api_key_save_preserves_builtin_routes_and_hidden_station_data(self):
        settings = self.settings
        legacy = deepcopy(next(row for row in self.config.config['stations'] if row['id'] == 'alpha'))
        settings.api_key.setText('fixture-new')
        self.button(settings.api_key.parentWidget(), text='保存').click()
        config = self.config.config
        builtin = next(row for row in config['stations'] if row['id'] == config['stations_active'])
        self.assertEqual(config['api']['api_key'], 'fixture-new')
        self.assertEqual(builtin['api_key'], 'fixture-new')
        self.assertEqual(builtin['name'], BUILTIN_RELAY['name'])
        self.assertEqual(builtin['capabilities'], BUILTIN_RELAY['capabilities'])
        self.assertTrue(builtin['enabled'])
        self.assertEqual(config['api']['upload_api_key'], 'fixture-upload')
        self.assertEqual(builtin['upload_api_key'], 'fixture-upload')
        self.assertEqual(next(row for row in config['stations'] if row['id'] == 'alpha'), legacy)
        for kind in ('video', 'chat', 'image'):
            line = resolve_line(config, kind)
            self.assertEqual(line['base_url'], BUILTIN_RELAY['base_url'])
            self.assertEqual(line['upload_url'], BUILTIN_RELAY['upload_url'])
            self.assertEqual(line['api_key'], 'fixture-new')
            self.assertEqual(line['upload_api_key'], 'fixture-upload')
        self.assertEqual(self.window.model_catalog.catalog.api_key, 'fixture-new')
        restored = ConfigManager(self.config.path).load_config()
        self.assertEqual(restored['stations'], config['stations'])
        self.assertEqual(restored['api'], config['api'])
        self.assertEqual(restored['line_routing'], config['line_routing'])

    def test_secret_reveal_and_model_add_remove(self):
        field = self.settings.api_key
        button = self.button(field.parentWidget(), tooltip='显示或隐藏密钥')
        self.assertEqual(field.echoMode(), LineEdit.Password)
        button.click()
        self.assertEqual(field.echoMode(), LineEdit.Normal)
        button.click()
        self.assertEqual(field.echoMode(), LineEdit.Password)
        for attribute in ('base_url', 'upload_url', 'upload_key'):
            self.assertFalse(hasattr(self.settings, attribute), attribute)
        before = len(self.settings.model_rows)
        self.settings.add_model.click()
        self.assertEqual(len(self.settings.model_rows), before + 1)
        row = self.settings.model_rows[-1][0]
        self.button(row, tooltip='删除模型').click()
        self.assertEqual(len(self.settings.model_rows), before)
        self.assertEqual(len(self.config.config['model_pool']['models']), before)

    def test_connection_button_runs_check_and_restores_itself(self):
        line_result = dict(ok=True, level='success', message='local-fixture',
                           counts={'video': 1, 'chat': 1, 'image': 1}, model='fixture-model')
        with patch('ui.pages.settings_page.probe_line', return_value=line_result) as check, \
                patch('ui.pages.settings_page.probe_upload') as upload, \
                patch.object(self.settings, '_notice') as notice:
            self.settings.test_button.click()
            wait_until(lambda: not self.settings.jobs.busy)
            self.assertEqual([entry.args[2] for entry in check.call_args_list], ['video', 'chat', 'image'])
            for entry in check.call_args_list:
                self.assertEqual(entry.args[:2], (BUILTIN_RELAY['base_url'], 'fixture-only'))
            upload.assert_not_called()
            notice.assert_called_once_with('API Key 已生效', True)
        self.assertEqual(self.settings.last_connection_result,
                         {kind: line_result for kind in ('video', 'chat', 'image')})
        self.assertTrue(self.settings.test_button.isEnabled())
        self.assertEqual(self.settings.test_button.text(), '测试连接')

    def test_sync_model_button_is_connected_across_main_window(self):
        with patch('core.api_client.ApiClient.fetch_models', return_value=[{'id': 'MiniMax-H3'}]) as fetch:
            self.settings.sync_models_button.click()
            wait_until(lambda: not self.window.model_catalog.jobs.busy)
            fetch.assert_called_once()
        self.assertEqual(self.window.model_catalog.catalog.source, 'upstream')
        self.assertIn('MiniMax-H3', self.window.model_catalog.snapshot())

    def test_git_sync_button_calls_guarded_workflow_without_running_git(self):
        root = str(Path(__file__).resolve().parent.parent)
        with patch('ui.pages.settings_page.validate_repository_root',
                   return_value=dict(root=root, valid=True, errors=[])) as validate, \
                patch('ui.pages.settings_page.RepositorySync') as service:
            service.return_value.sync.return_value = {'commit': 'fixture-commit'}
            self.settings.sync_button.click()
            wait_until(lambda: not self.settings.jobs.busy)
            validate.assert_called_once()
            service.return_value.sync.assert_called_once()
            self.assertEqual(service.call_args.kwargs['root'], root)
        self.assertTrue(self.settings.sync_button.isEnabled())
        self.assertEqual(self.settings.sync_button.text(), '同步到GitHub')
        self.assertTrue(self.settings.repo_root_edit.isReadOnly())
        self.assertTrue(self.settings.repo_select_button.isEnabled())
        self.assertIn('目录已就绪', self.settings.repo_status_label.text())

    def test_license_button_opens_dialog_and_cancel_preserves_configuration(self):
        before = dict(self.config.config['license'])
        with patch('qfluentwidgets.Dialog.exec', return_value=0) as dialog:
            self.button(self.settings._pages['license'][1], text='激活').click()
            dialog.assert_called_once()
        self.assertEqual(self.config.config['license'], before)

    def test_license_dialog_accepts_fixture_key_and_persists(self):
        from core.licensing import make_key, license_status
        key = make_key('Button audit fixture')
        seen = []
        def accept():
            dialog = self.app.activeModalWidget()
            seen.append(dialog)
            if dialog is not None:
                dialog.findChild(LineEdit).setText(key)
                dialog.yesButton.click()
        QTimer.singleShot(100, accept)
        # A guard closes unexpected modal layouts instead of hanging the suite.
        guard = QTimer(self.window)
        guard.setSingleShot(True)
        guard.timeout.connect(lambda: self.app.activeModalWidget().reject()
                              if self.app.activeModalWidget() else None)
        guard.start(1500)
        try:
            self.button(self.settings._pages['license'][1], text='激活').click()
        finally:
            guard.stop()
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])
        self.assertEqual(self.config.config['license']['key'], key)
        restored = ConfigManager(self.config.path).load_config()
        self.assertEqual(license_status(restored)['state'], 'active')

    def test_history_actions_reach_correct_business_handler_and_os_boundary(self):
        history = self.window.history_page
        task = dict(local_id='history-one', prompt_name='one', model='MiniMax-H3', status='completed',
                    task_id='remote-one', result_path=str(Path(self.temp.name) / 'one.mp4'),
                    output_dir=self.temp.name)
        history.update_history([task])
        row = history.table.cellWidget(0, 10)
        with patch('ui.pages.history_page.open_local') as open_local:
            self.button(row, tooltip='打开文件').click()
            open_local.assert_called_once_with(task['result_path'], history.log_callback)
            open_local.reset_mock()
            history.table.selectRow(0)
            history.open_button.click()
            open_local.assert_called_once_with(task['output_dir'], history.log_callback, folder=True)
        self.button(row, tooltip='重新查询并下载（不创建新任务）').click()
        self.history_handlers['redownload'].assert_called_once_with(self.window.workspace_page, task)
        self.button(row, tooltip='重新生成（需确认，会创建新任务）').click()
        self.history_handlers['regenerate'].assert_called_once_with(self.window.workspace_page, task)
        unknown = dict(task, status='submission_unknown', task_id='', result_path='')
        history.update_history([unknown])
        row = history.table.cellWidget(0, 10)
        self.assertFalse(self.button(row, tooltip='打开文件（暂无本地文件，任务完成下载后可打开）').isEnabled())
        self.assertFalse(self.button(row, tooltip='当前没有可查询的远端 task_id').isEnabled())
        self.button(row, tooltip='处理待确认提交').click()
        self.history_handlers['resolve_submission'].assert_called_once_with(self.window.workspace_page, unknown)
        history.update_history([])
        self.window.switchTo(history)
        history.empty_action.click()
        self.assertIs(self.window.stackedWidget.currentWidget(), self.window.workspace_page)

    def test_main_navigation_and_maximize_buttons(self):
        sidebar = self.window._shell_sidebar
        for page in (self.window.settings_page, self.window.history_page, self.window.workspace_page):
            item = next(it for it in sidebar._items if it._key == page.objectName())
            item.click()
            self.assertIs(self.window.stackedWidget.currentWidget(), page)

        def wait_nav_expanded(expected, timeout_ms=2000, step_ms=25):
            # 有上限的条件轮询：等导航动画结束并把 nav_expanded 写回配置
            import time
            deadline = time.monotonic() + timeout_ms / 1000
            while time.monotonic() < deadline:
                if self.config.config['appearance'].get('nav_expanded') is expected:
                    return
                QTest.qWait(step_ms)

        self.window._toggle_shell_sidebar()
        wait_nav_expanded(True)
        self.assertTrue(sidebar.is_expanded())
        self.assertTrue(self.config.config['appearance']['nav_expanded'])
        self.window._toggle_shell_sidebar()
        wait_nav_expanded(False)
        self.assertFalse(sidebar.is_expanded())
        self.assertFalse(self.config.config['appearance']['nav_expanded'])
        with patch.object(self.window, '_release_titlebar_mouse'):
            self.window.titleBar.maxBtn.click()
            QTest.qWait(180)
            self.assertTrue(self.window.isFullScreen())
            self.window.titleBar.maxBtn.click()
            QTest.qWait(200)
            self.assertFalse(self.window.isFullScreen())
            self.assertFalse(self.window.isMaximized())

    def test_brand_avatar_minimize_and_close_buttons(self):
        self.window.switchTo(self.window.settings_page)
        QTest.mouseClick(self.window.brand_logo, Qt.LeftButton, pos=QPoint(25, 20))
        self.assertIs(self.window.stackedWidget.currentWidget(), self.window.workspace_page)
        about_badges = []
        def inspect_about(dialog):
            self.assertIn('LIN AIGC 自动化客户端', dialog.titleLabel.text())
            self.assertNotIn('言林智创矩阵', dialog.titleLabel.text())
            self.assertFalse(dialog.windowIcon().isNull())
            about_badges.append(dialog.textLayout.itemAt(0).widget())
            return 0
        with patch('qfluentwidgets.Dialog.exec_', new=inspect_about):
            QTest.mouseClick(self.window.user_avatar, Qt.LeftButton, pos=QPoint(25, 20))
        self.assertEqual(len(about_badges), 1)
        badge = about_badges[0]
        self.assertIsInstance(badge, QLabel)
        self.assertIsNotNone(badge.pixmap())
        self.assertFalse(badge.pixmap().isNull())
        self.assertEqual(badge.pixmap().width() / badge.pixmap().devicePixelRatioF(), 56)
        from ui.components.brand_widgets import logo_pixmap
        self.assertEqual(badge.pixmap().toImage(), logo_pixmap(56).toImage())
        self.window.titleBar.minBtn.click()
        self.assertTrue(self.window.isMinimized())
        self.window.showNormal()
        self.window.titleBar.closeBtn.click()
        wait_until(lambda: not self.window.isVisible())
        self.assertFalse(self.window.isVisible())


if __name__ == '__main__':
    unittest.main()
