"""v3.8.7 卡顿消除：去抖次数与点击可交互时间的回归断言。"""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtWidgets import QApplication  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from core.config_manager import ConfigManager  # noqa: E402
from ui import materials  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402


class V387ClickLatencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = ConfigManager(Path(self.temp.name) / 'config.json')
        self.window = MainWindow(self.config, network_time=False, model_sync=False)
        self.window.resize(1400, 900)
        self.window.show()
        self.app.processEvents()
        QTest.qWait(250)
        self.window.switchTo(self.window.settings_page)
        self.app.processEvents()
        QTest.qWait(100)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        QTest.qWait(30)
        self.temp.cleanup()

    def _click_ms(self, widget):
        start = time.perf_counter()
        widget.click()
        self.app.processEvents()
        return (time.perf_counter() - start) * 1000

    def test_k1_five_appearance_toggles_recompute_once_and_click_stays_fast(self):
        settings = self.window.settings_page
        settings._switch_page('appearance', persist=False)
        self.app.processEvents()
        QTest.qWait(60)
        indicator = settings.blur.switchButton.indicator
        # 预热一次，再计时：启动期的懒页构建不得算进点击耗时。
        self._click_ms(indicator)
        QTest.qWait(300)
        before = materials.glass_enabled()
        elapsed = self._click_ms(indicator)
        self.assertLess(elapsed, 200.0, '外观开关点击必须立即释放主线程')
        self.assertNotEqual(materials.glass_enabled(), before,
                            '玻璃材质标记须在点击当帧本地反馈')
        with patch.object(self.window, 'apply_appearance',
                          wraps=self.window.apply_appearance) as spy:
            for _ in range(4):
                indicator.click()
                self.app.processEvents()
            self.assertEqual(spy.call_count, 0, '去抖期内不得触发全量重算')
            QTest.qWait(280)
            self.app.processEvents()
            self.assertEqual(spy.call_count, 1, '连续 5 次点击只重算一次')
            self.assertTrue(spy.call_args.kwargs.get('skip_interface_scale'),
                            '开关链不得触发全站缩放重排')

    def test_k2_five_concurrency_steps_apply_once_and_step_stays_fast(self):
        settings = self.window.settings_page
        settings._switch_page('task', persist=False)
        self.app.processEvents()
        QTest.qWait(60)
        spin = settings.max_concurrency
        spin.setValue(1)
        QTest.qWait(350)  # 先让这次初始赋值落盘，避免污染计数
        self.app.processEvents()

        elapsed = self._click_ms(spin.upButton)
        self.assertLess(elapsed, 400.0, '并发步进必须立即释放主线程')
        with patch.object(settings.config_manager, 'update',
                          wraps=settings.config_manager.update) as spy:
            for _ in range(4):
                spin.upButton.click()
                self.app.processEvents()
            self.assertEqual(spin.value(), 5)
            self.assertEqual(
                [c for c in spy.call_args_list
                 if c.args and c.args[0] == ('task_strategy', 'max_concurrency')], [],
                '去抖期内不得写并发配置')
            # 去抖窗口 300ms，固定 qWait(380) 只有 1.2x 余量，满载时会晚到。
            # 轮询到真正写入为止（上限 1500ms），仍断言恰好一次。
            deadline = 1500
            waited = 0
            while waited < deadline:
                self.app.processEvents()
                writes = [c for c in spy.call_args_list
                          if c.args and c.args[0] == ('task_strategy', 'max_concurrency')]
                if writes:
                    break
                QTest.qWait(20)
                waited += 20
            self.app.processEvents()
            writes = [c for c in spy.call_args_list
                      if c.args and c.args[0] == ('task_strategy', 'max_concurrency')]
            self.assertEqual(len(writes), 1, '连续 5 次步进只应用一次')
            self.assertEqual(writes[0].args[1], 5, '最终值必须写进 config')

    def test_constructor_and_theme_change_keep_immediate_appearance(self):
        """去抖不得劫持构造期 / 主题下拉的即时链路。"""
        self.assertIsNotNone(self.window._interface_factors)
        settings = self.window.settings_page
        settings.theme.setCurrentIndex(settings.theme.findData('light'))
        self.app.processEvents()
        self.assertEqual(materials.THEME_ID, 'light',
                         '主题下拉仍须即时重算，不受开关去抖影响')


if __name__ == '__main__':
    unittest.main()
