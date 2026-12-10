"""v3.8.11 21项视觉返工验收取证（offscreen，1449×876，隔离配置，禁网络）。

用法：
    py -3.12 -X utf8 tools/capture_v3811_evidence.py <label> [repo_root]
      label ∈ {before, after}；repo_root 缺省为脚本所在仓库根。
      before 传基线 worktree 根（如 /d/bendihua-wt-pre3811-visual），after 传主工作区根。
产物：<repo_root>/temp/f3811_evidence/<label>/。

- 8 页各一张 1449×876 整窗截图（light 主题）。
- 关键页（replica 编辑器 / settings / ecommerce 结果 / history）明暗各一张。
- 每页截图后用 ui_symmetry_check.run_checks 输出五类清单到 stdout。
- 任一页构造失败（如并行中间态 NameError）明确打印 ERROR 并跳过，不静默。
"""
from __future__ import annotations

import os
import sys

# 用目标仓库根优先（baseline worktree 可能有独立 site 依赖）。
_REPO = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REPO = os.path.abspath(_REPO)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, _REPO)

import tempfile
import traceback
from pathlib import Path
from unittest.mock import patch

from PyQt5.QtWidgets import QApplication
from PyQt5.QtTest import QTest

from core.config_manager import ConfigManager
from ui.main_window import MainWindow
from ui.theme import apply_ui_mode

LABEL = sys.argv[1] if len(sys.argv) > 1 else 'after'
OUT = Path(_REPO) / 'temp' / 'f3811_evidence' / LABEL
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1449, 876

app = QApplication.instance() or QApplication([])
for p in (patch('requests.sessions.Session.request',
                side_effect=AssertionError('capture must not access HTTP')),
          patch.object(MainWindow, '_check_updates')):
    p.start()

tmp = tempfile.TemporaryDirectory(prefix='f3811_')
cfg = ConfigManager(Path(tmp.name) / 'config.json')
cfg.config['updates']['check_on_start'] = False
cfg.config['appearance']['ui_scale'] = '1.0'
cfg.config['appearance']['language'] = '简体中文'
cfg.save_config()

window = MainWindow(cfg, network_time=False, model_sync=False)
window.resize(W, H)
window.show()
QTest.qWait(120)

# 依赖注入的 fixture（若基线 worktree 有该脚本则复用，保证前后同数据）。
def _seed_fixture():
    try:
        sys.path.insert(0, str(Path(_REPO) / 'scripts'))
        from screenshot_fixture import make_fixture
        make_fixture(Path(tmp.name))
        return True
    except Exception as exc:
        print(f'[fixture] skipped: {exc}', flush=True)
        return False

_seeded = _seed_fixture()
if _seeded:
    cfg.load_config()

# 页面导航表：属性名 → 截图 basename；关键页集合用于明暗双主题。
PAGES = [
    ('workspace_page', 'workspace'),
    ('replica_page', 'replica_projects'),
    ('media_reverse_page', 'media_reverse'),
    ('ecommerce_page', 'ecommerce_tasks'),
    ('history_page', 'history'),
    ('settings_page', 'settings'),
]
KEY_PAGES = {'replica_page', 'settings_page', 'ecommerce_page', 'history_page'}


def grab(name, mode):
    pm = window.grab()
    path = OUT / f'{name}_{mode}_{W}x{H}.png'
    pm.save(str(path), 'PNG')
    print(f'[shot] {path.name} mode={mode}', flush=True)


def switch(mode):
    apply_ui_mode(mode)
    window.apply_appearance(skip_interface_scale=True)
    app.processEvents()
    QTest.qWait(80)


def capture_page(attr, name):
    for mode in ('light', 'dark') if attr in KEY_PAGES else ('light',):
        switch(mode)
        try:
            page = getattr(window, attr)
            window.switchTo(page)
            app.processEvents()
            QTest.qWait(80)
            grab(name, mode)
        except Exception as exc:
            print(f'[ERROR] page={attr} mode={mode}: {type(exc).__name__}: {exc}', flush=True)
            traceback.print_exc()


for attr, name in PAGES:
    capture_page(attr, name)

# 复刻编辑器是 replica_page 的子视图，单独截取。
# fixture 不含 replica 项目时临时造一个草稿项目进入编辑态，保证 A1–A5 有前后对照；
# 该项目写入临时配置目录，随 tmp.cleanup 一并销毁，不污染真实数据。
try:
    switch('light')
    rp = window.replica_page
    window.switchTo(rp)
    app.processEvents()
    QTest.qWait(50)
    opener = getattr(rp, 'open_project', None) or getattr(rp, 'show_editor', None)
    if opener:
        projects = rp.repository.list_projects()
        if not projects:
            demo = rp.repository.create(title='界面取证示例项目', language='zh-CN')
            projects = [demo]
        pid = projects[0].get('id') if isinstance(projects[0], dict) else projects[0]
        opener(pid)
        app.processEvents()
        QTest.qWait(120)
        grab('replica_editor', 'light')
        switch('dark')
        grab('replica_editor', 'dark')
    else:
        print('[skip] replica editor: no open_project/show_editor API', flush=True)
except Exception as exc:
    print(f'[ERROR] replica_editor: {type(exc).__name__}: {exc}', flush=True)
    traceback.print_exc()

# 五类清单（基线 worktree 尚无此脚本，属预期跳过，不算错误）。
try:
    sys.path.insert(0, str(Path(_REPO) / 'scripts'))
    import ui_symmetry_check as sym
    switch('light')
    result = sym.run_checks(app, window)
    print('[symmetry] ' + sym.format_report(result), flush=True)
except ModuleNotFoundError:
    print('[skip] ui_symmetry_check: baseline 无此脚本（v3.8.11 新增）', flush=True)
except Exception as exc:
    print(f'[ERROR] ui_symmetry_check: {type(exc).__name__}: {exc}', flush=True)
    traceback.print_exc()

window.close()
tmp.cleanup()
print(f'[done] label={LABEL} out={OUT}', flush=True)
