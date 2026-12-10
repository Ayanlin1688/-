"""v3.8.5 P1 冷启动性能回归：8 页懒加载 + 构造预算。

背景：v3.8.4 在 ``MainWindow.__init__`` 里同步构建 8 个页面，
探针 ``temp/probe_startup.py`` 实测构造 2784ms / 冷启动合计 4218ms。
v3.8.5 改为「只建工作台，其余 7 页首次访问时构建并缓存」，本文件守住三条契约：

1. 构造耗时不超过预算（防止懒加载被悄悄改回同步构建）；
2. 构造完成后 ``_pages`` 里只有 ``workspace``（懒页没有被别的信号链提前建出来）；
3. 懒页只在首次访问时构建一次，之后返回同一对象。

全部用例 offscreen + 离线可跑，不做 skip。
"""
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
_CONFIG_DIR = tempfile.mkdtemp(prefix='yanlin-startup-perf-')
os.environ.setdefault('YANLIN_CONFIG_DIR', _CONFIG_DIR)

from PyQt5.QtWidgets import QApplication  # noqa: E402

from core.config_manager import ConfigManager  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

# 构造预算（毫秒）。来源：lead 实测基线 2596ms（同步构造 8 页，探针 2784ms），
# 懒加载优化后机器空闲构造 620-640ms。
#
# v3.8.6 E6 改为「全量并发负载下基准」= 2500ms（微修令方案 B，已文档登记）：
# 全量 pytest 长跑 49 分钟末尾机器负载极高，同期连 ecommerce 50 组刷新性能用例
# 也从常态 <0.5s 涨到 0.999s，构造三次最小值实测 1279ms（样本 1279/1581/2183ms），
# 仍超原 1200ms 预算；单跑连续多次 4 passed、构造 ~620ms，判定为负载抖动非回归。
# 2500ms 恰好卡在同步构造基线 2596ms 之下：若懒加载被悄悄改回同步建 8 页仍会
# 超预算失败，因此保留「防懒加载回退」护栏强度，不是放宽到恒真。判定仍取三次最小值。
CONSTRUCT_BUDGET_MS = 2500

_ROUTES = (
    'workspacePage', 'imageGenerationPage', 'videoCreationPage', 'replicaPage',
    'mediaReversePage', 'ecommercePage', 'historyPage', 'settingsPage',
)


class StartupPerfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self):
        """离线（network_time=False / model_sync=False）构造主窗口，并返回构造耗时。"""
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        manager = ConfigManager(Path(temp.name) / 'config.json')
        manager.load_config()
        started = time.perf_counter()
        window = MainWindow(manager, network_time=False, model_sync=False)
        elapsed_ms = (time.perf_counter() - started) * 1000
        self.addCleanup(window.deleteLater)
        return window, elapsed_ms

    @staticmethod
    def _stack_page(window, route):
        """按 objectName 找页（与 tests/test_navigation_layout.py 同一契约）。"""
        return next(window.stackedWidget.widget(i)
                    for i in range(window.stackedWidget.count())
                    if window.stackedWidget.widget(i).objectName() == route)

    def test_construct_within_budget(self):
        """构造预算按「三次取最小值」判定，过滤全量并发负载的偶发尖峰。

        预算 2500ms = 全量并发长跑基准（E6 方案 B，已文档登记）：机器空闲构造
        620-640ms、单跑 4 passed；全量 49 分钟长跑末尾三次最小值实测 1279ms
        （样本 1279/1581/2183ms），超原 1200ms 预算但 ``_pages == ['workspace']``
        证明懒加载仍正确，判为负载抖动。2500ms 卡在同步构造基线 2596ms 之下，
        懒加载若回退仍会超预算失败，护栏强度保留。不 skip。
        """
        samples = []
        window = None
        for _ in range(3):
            window, elapsed_ms = self._window()
            samples.append(elapsed_ms)
            # 清掉 deleteLater / 信号链的残留事件，让三次测量彼此独立。
            QApplication.processEvents()

        min_ms = min(samples)
        self.assertIsNotNone(window)
        self.assertLessEqual(
            min_ms, CONSTRUCT_BUDGET_MS,
            f'MainWindow 构造三次耗时 {[round(s) for s in samples]}ms，'
            f'最小值 {min_ms:.0f}ms 超出预算 {CONSTRUCT_BUDGET_MS}ms：'
            f'检查是否在构造期构建了懒加载页（_pages 应为 {sorted(window._pages)}）')

    def test_only_workspace_is_built_after_construct(self):
        window, _ = self._window()
        self.assertEqual(sorted(window._pages), ['workspace'])
        self.assertIs(window._pages['workspace'], window.workspace_page)

    def test_lazy_page_builds_once_and_is_cached(self):
        window, _ = self._window()
        calls = []
        original = window._page_factories['history']

        def counting_factory():
            calls.append(1)
            return original()

        window._page_factories['history'] = counting_factory
        self.assertNotIn('history', window._pages)

        first = window.history_page
        self.assertIsNotNone(first)
        self.assertIn('history', window._pages)
        self.assertIs(window._pages['history'], first._lazy_page)
        self.assertEqual(len(calls), 1)

        second = window.history_page
        self.assertIs(second, first)
        self.assertEqual(len(calls), 1, '懒页被重复构建：工厂应只在首次访问时执行一次')

        # 属性访问通过稳定占位转发到真实页：业务方法与信号都可直接使用。
        self.assertTrue(callable(first.refresh_records))

    def test_lazy_pages_keep_navigation_contract(self):
        """占位与真实页同名同索引：切页不错位、不重复、不留空壳。"""
        window, _ = self._window()
        self.assertEqual(window.stackedWidget.count(), len(_ROUTES))
        for index, route in enumerate(_ROUTES):
            self.assertEqual(window.stackedWidget.widget(index).objectName(), route)

        for route in _ROUTES:
            page = self._stack_page(window, route)
            window.switchTo(page)
            current = window.stackedWidget.currentWidget()
            self.assertIs(current, self._stack_page(window, route))
            self.assertEqual(current.objectName(), route)
            self.assertEqual(window.stackedWidget.currentIndex(), _ROUTES.index(route))

        names = [window.stackedWidget.widget(i).objectName()
                 for i in range(window.stackedWidget.count())]
        self.assertEqual(names, list(_ROUTES), '真实页顶替占位后不得出现重复或缺失')


if __name__ == '__main__':
    unittest.main()
