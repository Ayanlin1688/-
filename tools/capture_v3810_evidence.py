"""v3.8.10 D1/D2/D4 验收取证（offscreen，隔离配置，禁网络）。

用法：py -3.12 -X utf8 tools/capture_v3810_evidence.py <label>
  label ∈ {before, after}；产物落 temp/f3810_evidence/<label>/。

- D1：关于对话框首帧 grab()（QTimer.singleShot(0) 首帧），输出像素方差。
- D2：四档 DPI 的 display 文案（修复后基于 system_dpi；修复前基于 logical=96）。
- D4：100% 缩放 1200×800 下 horizontal 标签条 + 窄 viewport 滚动末项截图。
"""
from __future__ import annotations

import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core.config_manager import ConfigManager
from ui.main_window import MainWindow


LABEL = sys.argv[1] if len(sys.argv) > 1 else 'after'
OUT = ROOT / 'temp' / 'f3810_evidence' / LABEL
OUT.mkdir(parents=True, exist_ok=True)


def stats(img: QImage):
    img = img.convertToFormat(QImage.Format_RGB32)
    w, h = img.width(), img.height()
    ptr = img.bits()
    ptr.setsize(w * h * 4)
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape(h, w, 4)[:, :, :3].astype(np.float64)
    lum = arr.mean(axis=2)
    return float(lum.var()), float((lum < 250).mean())


app = QApplication.instance() or QApplication([])
for p in (patch('requests.sessions.Session.request',
                side_effect=AssertionError('capture must not access HTTP')),
          patch.object(MainWindow, '_check_updates')):
    p.start()
tmp = tempfile.TemporaryDirectory(prefix='f3810_')
cfg = ConfigManager(Path(tmp.name) / 'config.json')
cfg.config['updates']['check_on_start'] = False
cfg.config['appearance']['ui_scale'] = '1.0'
cfg.save_config()
window = MainWindow(cfg, network_time=False, model_sync=False)
window.show()
QTest.qWait(50)

# ---------------- D1 首帧 ----------------
for idx in range(5):
    captured = {}

    def grab_first():
        dlg = app.activeModalWidget()
        if dlg is not None:
            pm = dlg.grab()
            pm.save(str(OUT / f'd1_about_frame{idx + 1}.png'), 'PNG')
            captured['var'], captured['nonwhite'] = stats(pm.toImage())
            dlg.accept()

    QTimer.singleShot(0, grab_first)
    window.show_about()
    app.processEvents()
    print(f'D1 frame{idx + 1}: variance={captured.get("var", -1):.2f} '
          f'nonwhite={captured.get("nonwhite", -1):.4f} '
          f'threshold=>500 {"PASS" if captured.get("var", 0) > 500 else "FAIL"}', flush=True)

# ---------------- D2 显示文案四档 ----------------
from ui.pages.settings_page import SettingsPage
try:
    from ui.scaling import system_dpi
    HAS_SYSTEM_DPI = True
except ImportError:
    HAS_SYSTEM_DPI = False

from ui.scaling import interface_factors
from tests.test_interface_scaling import FakeScreen as _FakeScreen

# 真机 2560×1600 物理，四档系统缩放：逻辑尺寸 = 物理 * 96 / dpi。
# auto 补偿 z 由现有公式算出（96→122% / 120→109% / 144→100% / 168→100%），原样显示。
for dpi, pct in ((96, 100), (120, 125), (144, 150), (168, 175)):
    lw, lh = round(2560 * 96 / dpi), round(1600 * 96 / dpi)
    z = interface_factors(_FakeScreen(dpi, lw, lh))['z']
    factors = {'dpi': dpi / 96.0, 'system_dpi': dpi, 'z': z, 'total': (dpi / 96.0) * z}
    page = SettingsPage(ConfigManager(), lambda *a: None)
    page.update_interface_scale_status(factors)
    text = page.ui_scale_status.text()
    print(f'D2 dpi={dpi} expected_pct={pct}% text="{text}"', flush=True)
    # 局部截图：缩放状态标签所在卡片
    page.resize(1000, 700)
    page.show()
    QTest.qWait(20)
    status = page.ui_scale_status
    pm = QPixmap(status.size())
    status.render(pm)
    pm.save(str(OUT / f'd2_dpi{dpi}.png'), 'PNG')
    page.deleteLater()

# ---------------- D4 横向导航 + 末项 ----------------
# 独立 SettingsPage：固定窄档 + 冻结自适应（与断言测试同路径）。
settings = SettingsPage(ConfigManager(), lambda *a: None)
settings._settings_narrow_target = lambda: True
settings.resizeEvent = lambda e: None
settings.resize(1200, 800)
settings.show()
settings._apply_settings_responsive(True)
rail = settings.rail
app.processEvents()
QTest.qWait(50)
app.processEvents()
print(f'D4 orient after force={rail.orientation()}', flush=True)
# 构造窄 viewport 以展示滚动可达（1200 宽下内容不溢出）。
scroll = settings.rail_scroll
scroll.setFixedWidth(600)
scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
app.processEvents()
QTest.qWait(30)
app.processEvents()


def grab_widget(widget, name):
    pm = QPixmap(widget.size())
    widget.render(pm)
    pm.save(str(OUT / name), 'PNG')


grab_widget(settings.rail_scroll, 'd4_rail_narrow.png')
bar = scroll.horizontalScrollBar()
print(f'D4 1200x800: orientation={rail.orientation()} rail.minWidth={rail.minimumWidth()} '
      f'viewport={scroll.viewport().width()} bar.max={bar.maximum()}', flush=True)
bar.setValue(bar.maximum())
app.processEvents()
grab_widget(settings.rail_scroll, 'd4_rail_scrolled_end.png')
last = list(rail.buttons().values())[-1]
pos = last.mapTo(scroll.viewport(), last.rect().topLeft())
print(f'D4 last="{last.text()}" width={last.width()} hint={last.sizeHint().width()} '
      f'pos.x={pos.x()} fully_visible={0 <= pos.x() and pos.x() + last.width() <= scroll.viewport().width() + 1}', flush=True)

window.close()
tmp.cleanup()
print(f'CAPTURE DONE -> {OUT}', flush=True)
