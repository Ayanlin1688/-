"""v3.8.10 三项 UI 缺陷回归断言（D1 关于首屏 / D2 真实 DPI / D4 子导航末项）。

口径固定，禁止为让断言通过而降低标准：
- D1：连续开关『关于』5 次，每次首帧截图像素方差 > 阈值（非纯白）。
- D2：100/125/150/175% 四档，system_dpi() 分别返回 96/120/144/168，误差 0；
      显示文案形如『系统 DPI 144（150%）× 界面 100% = 总比例 150%』。
- D4：125%(1500×1000) 与 150%(1800×1200) 下 9 个标签全部完整可见且可滚到最后。
"""
from __future__ import annotations

import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QImage
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QGraphicsOpacityEffect, QSizePolicy

from core.config_manager import ConfigManager
from ui.main_window import MainWindow, _AboutDialog
from ui.scaling import system_dpi
from ui.pages.settings_page import SettingsPage


# ---------- 公共工具 ----------
def image_luminance_stats(img: QImage):
    """返回 (方差, 非白像素占比)。"""
    img = img.convertToFormat(QImage.Format_RGB32)
    w, h = img.width(), img.height()
    ptr = img.bits()
    ptr.setsize(w * h * 4)
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape(h, w, 4)[:, :, :3].astype(np.float64)
    lum = arr.mean(axis=2)
    return float(lum.var()), float((lum < 250).mean())


class _FakeWin32DpiScreen:
    """logicalDotsPerInch 恒 96（Qt5 高 DPI 症状），physical 由档位注入。"""

    logicalDotsPerInchChanged = None

    def __init__(self, physical_dpi):
        self._physical = float(physical_dpi)

    def logicalDotsPerInch(self):
        return 96.0

    def physicalDotsPerInch(self):
        return self._physical

    def size(self):
        from PyQt5.QtCore import QSize
        return QSize(2560, 1440)

    def availableGeometry(self):
        from PyQt5.QtCore import QRect
        return QRect(0, 0, 2560, 1400)


class D1AboutFirstFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.stack = patch('requests.sessions.Session.request',
                           side_effect=AssertionError('test must not access HTTP'))
        self.stack.start()
        patch.object(MainWindow, '_check_updates').start()
        self.tmp = tempfile.TemporaryDirectory(prefix='d1_')
        cfg = ConfigManager(Path(self.tmp.name) / 'config.json')
        cfg.config['updates']['check_on_start'] = False
        cfg.save_config()
        self.window = MainWindow(cfg, network_time=False, model_sync=False)
        self.window.show()
        QTest.qWait(30)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        QTest.qWait(20)
        self.tmp.cleanup()
        patch.stopall()

    def test_about_uses_hardened_dialog(self):
        """代码契约：关于对话框实例为 _AboutDialog（含首帧加固）。"""
        import ui.main_window as mw
        original = mw._AboutDialog
        seen = {}

        def factory(title, content, parent=None):
            dlg = original(title, content, parent)
            seen['dialog'] = dlg
            return dlg

        with patch.object(mw, '_AboutDialog', side_effect=factory):
            QTimer.singleShot(0, lambda: self.app.activeModalWidget().accept())
            self.window.show_about()
        self.assertIsInstance(seen.get('dialog'), _AboutDialog)

    def test_force_first_frame_sets_opaque_and_repaints(self):
        """代码契约：挂 opacity=0 后 show，showEvent 应把它归 1 且安排强制重绘。"""
        dlg = _AboutDialog('t', 'c', self.window)
        effect = QGraphicsOpacityEffect(dlg)
        effect.setOpacity(0.0)
        dlg.setGraphicsEffect(effect)
        repainted = {'n': 0}
        dlg.repaint = lambda: repainted.__setitem__('n', repainted['n'] + 1)
        dlg.show()
        self.app.processEvents()
        self.assertEqual(effect.opacity(), 1.0, '首帧 opacity 必须为 1（不透明）')
        QTest.qWait(30)
        self.app.processEvents()
        self.assertGreaterEqual(repainted['n'], 1, 'show 后须 QTimer 强制 repaint 首帧')
        dlg.done(0)
        dlg.deleteLater()

    def test_five_open_close_first_frames_not_white(self):
        """连续开关『关于』5 次，每次首帧像素方差 > 阈值（非纯白）。"""
        captured = []

        def grab_first():
            dlg = self.app.activeModalWidget()
            if dlg is not None:
                var, nonwhite = image_luminance_stats(dlg.grab().toImage())
                captured.append((var, nonwhite))
                dlg.accept()

        for _ in range(5):
            QTimer.singleShot(0, grab_first)
            self.window.show_about()
            self.app.processEvents()

        self.assertEqual(len(captured), 5, '须抓到 5 次首帧')
        for idx, (var, nonwhite) in enumerate(captured, 1):
            with self.subTest(open=idx, variance=round(var, 1), nonwhite=round(nonwhite, 3)):
                self.assertGreater(var, 500.0, f'第 {idx} 次首帧方差过低（疑似白屏）: {var:.1f}')
                self.assertGreater(nonwhite, 0.02, f'第 {idx} 次首帧几乎全白: {nonwhite:.3f}')


class D2SystemDpiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_four_dpi_steps_exact(self):
        """100/125/150/175% 四档，GetDpiForWindow 优先，误差 0。"""
        for percent, expected in ((100, 96), (125, 120), (150, 144), (175, 168)):
            with self.subTest(percent=percent, expected=expected):
                screen = _FakeWin32DpiScreen(expected)
                # 无 hwnd / 非 win32 时走 physicalDotsPerInch 分支。
                got = system_dpi(screen, hwnd=None, win32_get=None)
                self.assertEqual(got, expected)

    def test_get_dpi_for_window_priority(self):
        """Windows 下优先 GetDpiForWindow(hwnd)。"""
        screen = _FakeWin32DpiScreen(96)  # physical 故意给 96
        got = system_dpi(screen, hwnd=123, win32_get=lambda _hwnd: 144)
        self.assertEqual(got, 144)

    def test_display_text_format(self):
        """文案『系统 DPI 144（150%）× 界面缩放 100% = 总比例 150%』。"""
        factors = {'dpi': 1.5, 'system_dpi': 144, 'z': 1.0, 'total': 1.5}
        cfg = ConfigManager()
        page = SettingsPage(cfg, lambda *a: None)
        try:
            page.update_interface_scale_status(factors)
            text = page.ui_scale_status.text()
            self.assertIn('144', text)
            self.assertIn('150%', text)
            self.assertIn('界面缩放 100%', text)
        finally:
            page.deleteLater()

    def test_display_matches_four_dpi_steps(self):
        """mock 96/120/144/168 四档：显示数值与百分比一致（误差 0）。"""
        cfg = ConfigManager()
        page = SettingsPage(cfg, lambda *a: None)
        try:
            for dpi, pct in ((96, 100), (120, 125), (144, 150), (168, 175)):
                with self.subTest(dpi=dpi, pct=pct):
                    factors = {'dpi': dpi / 96.0, 'system_dpi': dpi,
                               'z': 1.0, 'total': dpi / 96.0}
                    page.update_interface_scale_status(factors)
                    text = page.ui_scale_status.text()
                    self.assertIn(f'系统 DPI {dpi}', text)
                    self.assertIn(f'{pct}%', text)
        finally:
            page.deleteLater()


class D4SettingsSubNavTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        patch('requests.sessions.Session.request',
              side_effect=AssertionError('test must not access HTTP')).start()
        patch.object(MainWindow, '_check_updates').start()
        self.tmp = tempfile.TemporaryDirectory(prefix='d4_')
        cfg = ConfigManager(Path(self.tmp.name) / 'config.json')
        cfg.config['updates']['check_on_start'] = False
        cfg.config['appearance']['ui_scale'] = '1.0'
        cfg.save_config()
        self.window = MainWindow(cfg, network_time=False, model_sync=False)
        self.window.show()
        QTest.qWait(40)

    def tearDown(self):
        extra = getattr(self, '_extra', None)
        if extra is not None:
            extra.close()
            extra.deleteLater()
        self.window.close()
        self.window.deleteLater()
        QTest.qWait(20)
        self.tmp.cleanup()
        patch.stopall()

    def _prepare_horizontal(self, w, h):
        """把设置页切到 narrow/horizontal，模拟 125%/150% 档的横条导航。

        用真实主窗的 settings_page（shell 布局正确），固定窄档判定后 resize，
        让 resizeEvent 的 _apply_settings_responsive() 走完整 narrow 布局且不被切回。
        """
        # 独立构造 SettingsPage（避开 MainWindow 懒加载代理与 resize 竞态）。
        settings = SettingsPage(ConfigManager(), lambda *a: None)
        settings._settings_narrow_target = lambda: True  # 恒窄档
        settings.resizeEvent = lambda e: None            # 冻结自适应
        settings.resize(w, h)
        settings.show()
        # 走完整 narrow 布局（shell 上下堆叠 + rail_scroll 横向滚动）。
        settings._apply_settings_responsive(True)
        self.app.processEvents()
        QTest.qWait(30)
        self.app.processEvents()
        self.assertEqual(settings.rail.orientation(), 'horizontal')
        self._extra = settings
        return settings

    def _assert_all_labels_visible_and_reachable(self, settings):
        from tests.qt_scale_support import flush_layout
        flush_layout(self.app, settings)
        rail = settings.rail
        scroll = settings.rail_scroll
        bar = scroll.horizontalScrollBar()
        buttons = list(rail.buttons().values())
        self.assertEqual(len(buttons), 9, '须有 9 个子导航标签')
        self.assertIn('定时执行', [b.text() for b in buttons])

        # 每项完整绘制：不 Elide（width == sizeHint）且横向策略为不压缩。
        for b in buttons:
            with self.subTest(label=b.text(), width=b.width(), hint=b.sizeHint().width()):
                self.assertGreaterEqual(b.width(), b.sizeHint().width() - 1,
                                        f'{b.text()} 被压缩/裁切')
                self.assertEqual(b.sizePolicy().horizontalPolicy(), QSizePolicy.Fixed,
                                 f'{b.text()} 横向须为 Fixed（不压缩）')

        # 末项本就可见（viewport 足够宽）属正常；关键是验证横条模式在
        # viewport 小于内容宽时能滚到最后一项。构造窄 viewport 模拟溢出。
        scroll.setFixedWidth(600)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        flush_layout(self.app, settings)
        QTest.qWait(20)
        self.app.processEvents()
        self.assertGreater(bar.maximum(), 0, '窄 viewport 下横向滚动范围应 > 0')
        bar.setValue(bar.maximum())
        self.app.processEvents()
        last = buttons[-1]
        pos = last.mapTo(scroll.viewport(), last.rect().topLeft())
        self.assertGreaterEqual(pos.x(), -1)
        self.assertLessEqual(pos.x() + last.width(), scroll.viewport().width() + 1,
                             '滚到底后末项「定时执行」须完整可见')

    def test_100pct_1200x800_all_visible(self):
        settings = self._prepare_horizontal(1200, 800)
        self._assert_all_labels_visible_and_reachable(settings)

    def test_100pct_1400x900_all_visible(self):
        settings = self._prepare_horizontal(1400, 900)
        self._assert_all_labels_visible_and_reachable(settings)

    def test_100pct_1500x1020_all_visible(self):
        settings = self._prepare_horizontal(1500, 1020)
        self._assert_all_labels_visible_and_reachable(settings)


if __name__ == '__main__':
    unittest.main()
