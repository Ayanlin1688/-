"""UI 探针门禁：几何截断 + 对比度 + DPI 缩放矩阵 + 折叠态宽度。

一条命令跑完 software-dev-guide-agent 的 qt_runtime_probe / qt_state_probe，
把结果收敛成 PASS / FAIL / SKIP 三态，供提交前自查或 CI 使用。

设计取舍：
- 探针优先用仓库内 vendored 副本 scripts/probe/qt_runtime_probe.py（哈希见
  scripts/probe/PROBE.sha256），否则按 --probe > YANLIN_UI_PROBE >
  DSH_HOME/skills/... 解析；都找不到时按 FAIL 处理（SKIP 不再放行，
  确需放行要显式 --allow-skip）。
- QT_SCALE_FACTOR 必须在 QApplication 构造前生效，因此每一档都由探针自己在
  子进程里起；本脚本只负责编排与汇总，不导入 Qt。
- 只读：不写业务代码，输出落 temp/ui_probe/，该目录已被 .gitignore 的 temp/ 覆盖。

用法（离线、只读）::

    py -3.12 scripts/ui_probe_gate.py
    py -3.12 scripts/ui_probe_gate.py --scales 1,1.5 --probe <path/to/qt_runtime_probe.py>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'temp' / 'ui_probe'
SKIP_LOG = ROOT / 'temp' / 'ui_probe' / 'skip-log.jsonl'
MODULE = 'ui.main_window'
CLASS_NAME = 'MainWindow'
DEFAULT_SCALES = '1,1.25,1.5,1.75'
DEFAULT_PAGES = 'workspace'
DEFAULT_THEMES = 'light,dark'
KNOWN_THEMES = ('light', 'dark')
KNOWN_PAGES = ('workspace', 'image_generation', 'video_creation', 'replica',
               'media_reverse', 'ecommerce', 'history', 'settings')


def record_skip(reason: str, extra: dict | None = None) -> dict:
    """每次 SKIP 都留痕：门禁放行但不能悄无声息，供 --audit-skips 汇总。"""
    from datetime import datetime
    entry = {
        'at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'reason': reason,
        'project_root': str(ROOT),
    }
    if extra:
        entry.update(extra)
    try:
        SKIP_LOG.parent.mkdir(parents=True, exist_ok=True)
        with SKIP_LOG.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except OSError:
        pass
    return entry


def audit_skips() -> int:
    """打印 SKIP 汇总：总次数、按原因分组、最近 5 条。"""
    if not SKIP_LOG.is_file():
        print('无 SKIP 记录（%s 不存在）' % SKIP_LOG)
        return 0
    try:
        entries = [json.loads(line) for line in SKIP_LOG.read_text(encoding='utf-8').splitlines() if line.strip()]
    except (OSError, ValueError) as exc:
        print('SKIP 日志解析失败：%s' % exc)
        return 5
    from collections import Counter
    print('SKIP 记录：%d 条  日志=%s' % (len(entries), SKIP_LOG))
    for reason, count in Counter(entry.get('reason', '?') for entry in entries).most_common():
        print('  %-24s %d 次' % (reason, count))
    print('最近 5 条：')
    for entry in entries[-5:]:
        print('  %s  %s  %s' % (entry.get('at'), entry.get('reason'), entry.get('detail', '')))
    return 0


def resolve_probe(explicit: str | None) -> Path | None:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    # 仓库内 vendored 副本优先：CI 与换机环境没有 DSH_HOME/skills，早先只能
    # SKIP（等于假绿）。vendored 之后本地与 CI 跑同一份，哈希记录在 PROBE.sha256。
    candidates.append(ROOT / 'scripts' / 'probe' / 'qt_runtime_probe.py')
    env = os.getenv('YANLIN_UI_PROBE')
    if env:
        candidates.append(Path(env))
    dsh_home = os.getenv('DSH_HOME')
    if dsh_home:
        candidates.append(Path(dsh_home) / 'skills' / 'software-dev-guide-agent'
                          / 'scripts' / 'qt_runtime_probe.py')
    candidates.append(Path.home() / '.dsh' / 'skills' / 'software-dev-guide-agent'
                      / 'scripts' / 'qt_runtime_probe.py')
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def verify_probe_hash(probe: Path) -> str | None:
    """仓库内探针必须与 scripts/probe/PROBE.sha256 完全一致。

    审计发现的放行漏洞集中堵在这里：
    - 清单缺条目曾被静默跳过 → 现在两个 vendored 文件都必须登记且都存在；
    - 符号链接解析后落到目录外会让 relative_to 抛错并被当成「外部探针不强制」
      → 现在显式拒绝链接与目录外解析；
    - OSError 曾与「不强制」共用同一放行分支 → 现在分别报错。
    返回 None 表示通过（或确实是不受管的外部探针）。
    """
    import hashlib
    probe_dir = ROOT / 'scripts' / 'probe'
    names = ('qt_runtime_probe.py', 'qt_state_probe.py')
    raw = Path(probe)
    try:
        resolved = raw.resolve()
        real_dir = probe_dir.resolve()
        real_root = ROOT.resolve()
    except OSError:
        return '探针路径无法解析：%s' % probe
    # 目录级重定向（把 scripts/probe 换成指向仓库外的 junction/链接）会让
    # 「归属判定」和「清单自证」一起落到外部目录上，必须先从根封住。
    if real_root not in real_dir.parents:
        return 'scripts/probe 解析到仓库外（%s），拒绝作为基线' % real_dir
    if real_dir not in resolved.parents:
        if raw.is_symlink():
            return '探针是符号链接（%s），vendored 基线不允许链接' % probe
        return None
    if raw.is_symlink():
        return '%s 是符号链接，vendored 基线必须是实体文件' % raw.name
    # 被校验的文件必须就是被执行的文件：只比 basename 的话，
    # --probe scripts/probe/sub/qt_runtime_probe.py 会「校验规范文件、执行子目录副本」。
    if resolved.parent != real_dir or resolved.name not in names:
        return 'scripts/probe/ 直属目录只接受 %s，实际 %s（被校验的文件必须就是被执行的文件）' % (
            '、'.join(names), resolved)
    listing = probe_dir / 'PROBE.sha256'
    if not listing.is_file():
        return 'scripts/probe/PROBE.sha256 缺失，无法确认探针未被改动'
    try:
        text = listing.read_text(encoding='utf-8')
    except OSError as exc:
        return 'PROBE.sha256 读取失败: %s' % exc
    expected = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split()
        if len(parts) >= 2:
            expected[parts[1]] = parts[0].lower()
    for name in names:
        want = expected.get(name)
        if not want:
            return 'PROBE.sha256 未登记 %s（清单必须同时登记两个探针）' % name
        target = resolved if name == resolved.name else (probe_dir / name)
        if target.is_symlink():
            return '%s 是符号链接，vendored 基线必须是实体文件' % name
        if not target.is_file():
            return 'scripts/probe/%s 缺失' % name
        try:
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
        except OSError as exc:
            return '读取 %s 失败: %s' % (name, exc)
        if actual != want:
            return '%s 哈希不符（基线 %s…，实际 %s…）' % (name, want[:12], actual[:12])
    return None


def probe_candidates(explicit: str | None) -> list[str]:
    """与 resolve_probe 同源的候选列表，仅用于 SKIP 留痕时记录搜索路径。"""
    out = []
    if explicit:
        out.append(explicit)
    out.append(str(ROOT / 'scripts' / 'probe' / 'qt_runtime_probe.py'))
    if os.getenv('YANLIN_UI_PROBE'):
        out.append(os.environ['YANLIN_UI_PROBE'])
    if os.getenv('DSH_HOME'):
        out.append(str(Path(os.environ['DSH_HOME']) / 'skills' / 'software-dev-guide-agent'
                       / 'scripts' / 'qt_runtime_probe.py'))
    out.append(str(Path.home() / '.dsh' / 'skills' / 'software-dev-guide-agent'
                   / 'scripts' / 'qt_runtime_probe.py'))
    return out


def _missing_scales(requested: str, reported):
    """``--scales`` 要求的每一档都必须出现在报告里，缺失即视为假绿。

    返回缺失档位列表。返回 ``None`` 表示**要求本身非法**（空串、只有逗号、
    或含非数字 token）——那必须判 FAIL：早先非法 token 被静默跳过，于是
    ``--scales ''`` 或 ``--scales abc`` 会让缺档校验整体消失（审计发现的假绿路径）。
    """
    tokens = [token.strip() for token in (requested or '').split(',')]
    tokens = [token for token in tokens if token]
    if not tokens:
        return None
    want = []
    for token in tokens:
        try:
            want.append(float(token))
        except ValueError:
            return None
    want = list(dict.fromkeys(want))
    got = set()
    for value in reported:
        try:
            got.add(float(value))
        except (TypeError, ValueError):
            continue
    return [('%g' % scale) for scale in want if scale not in got]


def _requested_pages(spec: str):
    """解析 ``--pages``：all 展开为全部 8 页；未知页名或空串返回 None（判 FAIL）。"""
    tokens = [token.strip().lower() for token in str(spec or '').split(',')]
    tokens = [token for token in tokens if token]
    if not tokens:
        return None
    names = []
    for token in tokens:
        if token == 'all':
            for name in KNOWN_PAGES:
                if name not in names:
                    names.append(name)
        elif token in KNOWN_PAGES:
            if token not in names:
                names.append(token)
        else:
            return None
    return names


def _requested_themes(spec: str):
    """解析 ``--themes``：仅接受 light / dark，未知或空串返回 None（判 FAIL）。"""
    tokens = [token.strip().lower() for token in str(spec or '').split(',')]
    tokens = [token for token in tokens if token]
    if not tokens:
        return None
    themes = []
    for token in tokens:
        if token not in KNOWN_THEMES:
            return None
        if token not in themes:
            themes.append(token)
    return themes


def _short_widget(label: str) -> str:
    match = re.search(r"name='([^']+)'", label or '')
    if match:
        return '%s#%s' % ((label or '').split('(', 1)[0], match.group(1))
    return (label or '?')[:40]


def _isolate_config_dir(path: Path, theme: str | None = None) -> Path:
    """准备空配置目录并占位，阻止 ConfigManager(migrate=True) 把仓库根目录遗留的
    config.json / history.sqlite3 复制进来——否则全页扫描会读到真实任务历史，
    结果随本机数据漂移（本机历史行会多出几何与对比度问题），也偏离 CI 基线。

    指定 ``theme`` 时写入固定主题（light/dark，不写 auto），让探针进程从出生
    就按该主题渲染；运行中切主题会拿到旧底色导致误报，因此每套主题独立进程。"""
    import sqlite3

    path.mkdir(parents=True, exist_ok=True)
    config_target = path / 'config.json'
    if theme:
        # 预置一次性迁移标志：否则 ConfigManager.load_config 的 r10_theme_auto
        # 会把显式 dark 当成旧版默认值改回 auto（并写盘），暗色根本进不去。
        config_target.write_text(json.dumps({
            'appearance': {'theme': theme},
            'migrations': {
                'r10_theme_auto': True,
                'r6_unattended_defaults': True,
                'r12_model_id_cleanup': True,
                'r13_theme_pair': True,
                'history_to_sqlite': True,
            },
        }), encoding='utf-8')
    elif not config_target.exists():
        config_target.write_text('{}', encoding='utf-8')
    cache_target = path / 'models_cache.json'
    if not cache_target.exists():
        cache_target.write_text('{}', encoding='utf-8')
    for name in ('history.sqlite3', 'submissions.sqlite3'):
        target = path / name
        if not target.exists():
            conn = sqlite3.connect(str(target))
            try:
                conn.execute('PRAGMA user_version')
            finally:
                conn.close()
    return path


def run_probe(probe: Path, out_dir: Path, scales: str,
              pages: str = DEFAULT_PAGES, theme: str = 'light') -> tuple[bool, str, dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stale = out_dir / 'qt-geometry-report.json'
    # 与状态侧对齐：先删旧报告。探针若在写文件之前崩掉，旧实现会读到上一次的
    # 结果并据此判 PASS（只有状态侧做过这层清理）。
    try:
        stale.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        return False, '无法清理旧几何报告：%s' % exc, {}
    # 隔离本机真实配置 / 历史库：全页扫描会进入带任务历史列表的页面，读真实
    # 配置会让结果随用户数据漂移，也与 CI（无配置 → 默认值）的基线不一致。
    isolated_config = _isolate_config_dir(out_dir / 'isolated-config', theme)
    cmd = [sys.executable, '-X', 'utf8', str(probe),
           '--project-root', str(ROOT), '--module', MODULE, '--class-name', CLASS_NAME,
           '--output-dir', str(out_dir), '--scales', scales, '--pages', pages]
    env = dict(os.environ)
    env.setdefault('QT_QPA_PLATFORM', 'offscreen')
    env['YANLIN_CONFIG_DIR'] = str(isolated_config)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900, env=env,
                              cwd=str(ROOT))
    except subprocess.TimeoutExpired:
        return False, '探针超时（>900s）', {}

    report = out_dir / 'qt-geometry-report.json'
    if proc.returncode != 0 and not report.is_file():
        # 探针发现几何问题时会写出报告并以 1 退出；只有「非零且没有报告」才算
        # 探针自身失败，有报告时交给下面的计数逻辑给出具体问题明细。
        tail = (proc.stderr or proc.stdout or '').strip().splitlines()[-3:]
        return False, '探针退出码 %d: %s' % (proc.returncode, ' | '.join(tail)), {}
    if not report.is_file():
        return False, '未生成 %s' % report.name, {}
    try:
        data = json.loads(report.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        return False, '报告解析失败: %s' % exc, {}

    # 报告的分档结果在 ``scales``（每档一个 {scale, viewports:[...]}）。
    # 旧实现读 ``scale_views`` 这个并不存在的键，于是永远回退到兼容用的
    # ``viewports_tested``（恒为第一档的三视口），多档等于没验。
    groups = data.get('scales') or data.get('scale_views')
    if not isinstance(groups, list) or not groups:
        # 单档报告是平铺结构：顶层直接给 scale + viewports_tested，没有分档数组。
        groups = [{'scale': data.get('scale'),
                   'viewports': data.get('viewports_tested') or []}]
    groups = [group for group in groups if isinstance(group, dict)]
    geom = contrast = pairs = 0
    worst = []
    contrast_samples = []
    seen_pages = set()
    for group in groups:
        for view in (group.get('viewports') or []):
            if not isinstance(view, dict):
                continue
            page_name = view.get('page')
            if page_name:
                seen_pages.add(str(page_name))
            geom += int(view.get('issues_count') or 0)
            contrast += int(view.get('contrast_issues_count') or len(view.get('contrast_issues') or []))
            pairs += int(view.get('contrast_pairs_checked') or 0)
            if view.get('issues_count'):
                label = '%s@%s' % (view.get('viewport'), group.get('scale'))
                if page_name:
                    label = '%s@%s' % (page_name, label)
                worst.append(label)
            for item in (view.get('contrast_issues') or []):
                if not isinstance(item, dict):
                    continue
                contrast_samples.append(
                    '%s@%s@%s %s %s<4.5' % (
                        page_name or 'workspace', view.get('viewport'), group.get('scale'),
                        _short_widget(str(item.get('widget') or '')), item.get('ratio', '?')))
    reported = [group.get('scale') for group in groups]
    view_count = sum(len(group.get('viewports') or []) for group in groups)
    reported_theme = str(data.get('theme') or '').strip().lower()
    theme_ok = reported_theme == theme
    expected_pages = _requested_pages(pages)
    bad_pages_request = expected_pages is None
    if not seen_pages and not bad_pages_request and expected_pages == ['workspace']:
        # 默认单页模式：探针不切页，报告里也没有 page 字段，按启动页 workspace 记账。
        seen_pages = {'workspace'}
    missing_pages = [name for name in (expected_pages or []) if name not in seen_pages]
    pages_covered = sorted(seen_pages)
    # 某档 viewports 为空＝探针在该档失败（qt_runtime_probe 出错时正会写成
    # viewports: []），账面上是「0 问题」，必须单独判掉，否则整档等于没验。
    empty_groups = [group.get('scale') for group in groups
                    if not [view for view in (group.get('viewports') or [])
                            if isinstance(view, dict)]]
    missing = _missing_scales(scales, reported)
    bad_request = missing is None
    summary = {'scales': reported, 'groups': len(groups), 'views': view_count,
               'contrast_pairs': pairs, 'geometry_issues': geom,
               'contrast_issues': contrast,
               'pages': pages_covered, 'page_count': len(pages_covered),
               'missing_pages': missing_pages, 'bad_pages_arg': bad_pages_request,
               'contrast_samples': contrast_samples[:20],
               'missing_scales': missing, 'empty_groups': empty_groups,
               'bad_scales_arg': bad_request,
               'theme': theme, 'theme_reported': reported_theme, 'theme_ok': theme_ok}
    ok = (geom == 0 and contrast == 0 and not bad_request
          and not missing and not empty_groups
          and not bad_pages_request and not missing_pages and theme_ok)
    per_scale = (view_count // len(groups)) if groups else 0
    show_pages = expected_pages != ['workspace'] or len(pages_covered) > 1
    if show_pages and pages_covered:
        per_page_view = per_scale // len(pages_covered)
        detail = ('%d 档 × %d 视口 × %d 页（共 %d 组）：几何 %d、对比度 %d（取样 %d 对）%s'
                  % (len(groups), per_page_view, len(pages_covered), view_count, geom, contrast, pairs,
                     '' if not worst else '  问题视口: ' + ', '.join(worst[:4])))
    else:
        detail = ('%d 档 × %d 视口（共 %d 组）：几何 %d、对比度 %d（取样 %d 对）%s'
                  % (len(groups), per_scale, view_count, geom, contrast, pairs,
                     '' if not worst else '  问题视口: ' + ', '.join(worst[:4])))
    if bad_request:
        detail += '  --scales 非法或为空（%r），档位要求无法成立' % (scales,)
    elif missing:
        detail += '  缺档位: ' + ','.join(missing)
    if bad_pages_request:
        detail += '  --pages 非法或为空（%r），页面要求无法成立' % (pages,)
    elif missing_pages:
        detail += '  缺页面: ' + ','.join(missing_pages)
    if empty_groups:
        detail += '  空档位（该档无任何视口数据）: ' + ','.join('%s' % s for s in empty_groups)
    if contrast_samples:
        extra = '' if len(contrast_samples) <= 6 else ' …共 %d 条' % len(contrast_samples)
        detail += '  低对比: ' + '; '.join(contrast_samples[:6]) + extra
    if not theme_ok:
        detail += '  主题回显不符: 期望 %s，报告 %r' % (theme, reported_theme or '(缺失)')
    return ok, detail, summary


def run_state_probe(probe: Path, out_dir: Path, theme: str = 'light') -> tuple[str, str]:
    state_probe = probe.parent / 'qt_state_probe.py'
    if not state_probe.is_file():
        # 早先这里返回 SKIP 再被合成 PASS：删掉这个脚本就等于关掉折叠态检查。
        return 'FAIL', '未找到 qt_state_probe.py（折叠态无法验证，按失败处理）'
    # 先删旧报告：报告路径固定，探针在写文件之前崩掉时旧实现会读到上一次的
    # 结果并判 PASS（审计发现的陈旧报告假绿）。删不掉就直接 FAIL——无法保证
    # 本次结果不是上一次的残留。
    for stale in (out_dir / 'states' / 'qt-state-report.json',
                  out_dir / 'states' / 'collapsed-report.json'):
        try:
            stale.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            return 'FAIL', '无法清理旧状态报告 %s：%s' % (stale.name, exc)
    started = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    state_config = _isolate_config_dir(out_dir / 'isolated-config-state', theme)
    cmd = [sys.executable, '-X', 'utf8', str(state_probe),
           '--project-root', str(ROOT), '--module', MODULE, '--class-name', CLASS_NAME,
           '--states', 'collapsed,expanded', '--output-dir', str(out_dir / 'states')]
    env = dict(os.environ)
    env.setdefault('QT_QPA_PLATFORM', 'offscreen')
    env['YANLIN_CONFIG_DIR'] = str(state_config)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env,
                              cwd=str(ROOT))
    except subprocess.TimeoutExpired:
        return 'FAIL', '状态探针超时（>600s）'
    report = out_dir / 'states' / 'qt-state-report.json'
    if not report.is_file():
        report = out_dir / 'states' / 'collapsed-report.json'
    if proc.returncode != 0 and not report.is_file():
        tail = (proc.stderr or proc.stdout or '').strip().splitlines()[-2:]
        return 'FAIL', '状态探针退出码 %d: %s' % (proc.returncode, ' | '.join(tail))
    if not report.is_file():
        return 'FAIL', '未生成状态报告（qt-state-report.json）'
    try:
        if report.stat().st_mtime < started - 1:
            return 'FAIL', '状态报告早于本次运行，疑似上一次的残留：%s' % report.name
    except OSError as exc:
        return 'FAIL', '状态报告无法读取元信息：%s' % exc
    try:
        data = json.loads(report.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        return 'FAIL', '状态报告解析失败: %s' % exc
    totals = data.get('totals')
    states = data.get('states')
    # 结构断言：totals / states 缺失时，下面的 .get 链会退化成 0/0/0 判 PASS。
    if not isinstance(totals, dict) or not totals:
        return 'FAIL', '状态报告缺少 totals 段，无法判定'
    if not isinstance(states, dict) or not states:
        return 'FAIL', '状态报告缺少 states 段，无法判定'
    for need in ('collapsed', 'expanded'):
        if need not in states:
            return 'FAIL', '状态报告缺少 %s 状态' % need
    issues = int(totals.get('issues') or 0)
    width_fail = int(totals.get('width_assert_failures') or 0)
    # 探针已经统计了折叠态对比度，早先门禁却没读，导致折叠态对比度回归恒绿。
    contrast = int(totals.get('contrast_issues') or 0)
    # 与几何报告同口径：主题必须是探针进程实际渲染的主题，不能只看配置回显。
    reported_theme = str(data.get('theme') or '').strip().lower()
    theme_ok = reported_theme == theme
    widths = {name: state.get('sidebar_width') for name, state in states.items()}
    ok = issues == 0 and width_fail == 0 and contrast == 0 and theme_ok
    detail = ('collapsed=%s expanded=%s  几何 %d、宽度断言失败 %d、对比度 %d'
              % (widths.get('collapsed'), widths.get('expanded'), issues, width_fail, contrast))
    if not theme_ok:
        detail += '  主题回显不符: 期望 %s，报告 %r' % (theme, reported_theme or '(缺失)')
    return ('PASS' if ok else 'FAIL'), detail


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', help='qt_runtime_probe.py 路径')
    parser.add_argument('--scales', default=DEFAULT_SCALES, help='逗号分隔的缩放档，默认 1,1.25,1.5,1.75')
    parser.add_argument('--pages', default=DEFAULT_PAGES,
                        help="逗号分隔的页面名，或 all（全部 8 页）；默认 workspace（仅启动页，快检）")
    parser.add_argument('--themes', default=DEFAULT_THEMES,
                        help='逗号分隔的主题，支持 light、dark；默认 light,dark（两套主题各起独立进程）')
    parser.add_argument('--out', default=str(OUT), help='输出目录')
    parser.add_argument('--audit-skips', action='store_true',
                        help='只打印 SKIP 留痕汇总，不跑探针')
    parser.add_argument('--allow-skip', action='store_true',
                        help='探针不可用时放行（退出码 0）。默认 SKIP 视为失败，'
                             '避免「删掉探针 / 改名脚本」变成隐式豁免')
    args = parser.parse_args()

    if args.audit_skips:
        return audit_skips()

    # 每次运行独立子目录：并发跑门禁时不再共享固定报告路径（最小隔离，不加锁）。
    # CI 的 artifact 仍按 temp/ui_probe 递归收集。
    OUT_ACTUAL = (Path(args.out) / ('run-%d' % os.getpid())).resolve()
    OUT_ACTUAL.mkdir(parents=True, exist_ok=True)

    lines = []
    def emit(text=''):
        print(text)
        lines.append(text)

    emit('UI 探针门禁（只读 / %s）' % ROOT)
    emit('=' * 72)

    probe = resolve_probe(args.probe)
    if probe is None:
        entry = record_skip('probe-not-found',
                            {'candidates': probe_candidates(args.probe),
                             'scales': args.scales, 'pages': args.pages,
                             'themes': args.themes})
        emit('探针: 未找到 → SKIP（不计入判定；已留痕 %s）' % SKIP_LOG.name)
        emit('留痕时间: %s' % entry['at'])
        emit('提示: 设 YANLIN_UI_PROBE 指向 qt_runtime_probe.py，或让 DSH_HOME/skills 下存在 software-dev-guide-agent')
        emit('审计: py -3.12 scripts/ui_probe_gate.py --audit-skips')
        emit('=' * 72)
        if args.allow_skip:
            # 语义必须与「通过」区分：任何消费方（sync_github / CI / 人工）看到
            # SKIP-ALLOWED 就该判 FAIL，否则补上 --allow-skip 就能整体放行成假绿。
            emit('总判定: SKIP-ALLOWED（探针不可用，已按 --allow-skip 放行；留痕见上）')
            code = 0
        else:
            emit('总判定: FAIL（探针不可用：SKIP 不再视为通过）')
            emit('如需临时放行: 加 --allow-skip，并在提交说明里写明原因')
            code = 3
        (OUT_ACTUAL / 'probe_report.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        return code

    emit('探针: %s' % probe)
    # 基线必须存在：vendored 副本被删后会静默降级到 skill 目录里未受控的副本，
    # 门禁仍判 PASS 而输出里毫无提示（审计列出的「静默降级」）。
    vendored = ROOT / 'scripts' / 'probe' / 'qt_runtime_probe.py'
    if not args.probe:
        try:
            used_vendored = probe.resolve() == vendored.resolve()
        except OSError:
            used_vendored = False
        if not used_vendored:
            emit('探针自检: FAIL  vendored 基线缺失（scripts/probe/qt_runtime_probe.py），'
                 '当前落到未校验的外部副本：%s' % probe)
            emit('=' * 72)
            emit('总判定: FAIL（vendored 基线必须存在；确需用外部探针请显式 --probe）')
            (OUT_ACTUAL / 'probe_report.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
            return 4
    hash_error = verify_probe_hash(probe)
    if hash_error:
        emit('探针自检: FAIL  %s' % hash_error)
        emit('=' * 72)
        emit('总判定: FAIL（探针可信度自检不通过：PROBE.sha256 是唯一可信基线）')
        (OUT_ACTUAL / 'probe_report.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        return 4
    emit('探针自检: PASS  （与 scripts/probe/PROBE.sha256 一致）')

    themes = _requested_themes(args.themes)
    if themes is None:
        emit('主题参数非法或为空（%r）：仅支持 light,dark' % (args.themes,))
        emit('=' * 72)
        emit('总判定: FAIL')
        emit('证据目录: %s' % OUT_ACTUAL)
        (OUT_ACTUAL / 'probe_report.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        return 1

    theme_verdicts = []
    for theme in themes:
        # 每套主题独立目录与独立配置：报告互不覆盖，且探针进程从出生就处于该主题。
        theme_out = OUT_ACTUAL / theme
        geom_ok, geom_detail, _summary = run_probe(probe, theme_out, args.scales, args.pages,
                                                   theme=theme)
        emit('主题 %s: %s  %s' % (theme, geom_detail, 'PASS' if geom_ok else 'FAIL'))
        state_verdict, state_detail = run_state_probe(probe, theme_out, theme=theme)
        emit('主题 %s 折叠态: %s  %s' % (theme, state_detail, state_verdict))
        theme_verdicts.append(geom_ok and state_verdict == 'PASS')

    emit('=' * 72)
    # 折叠态只有 PASS / FAIL 两种结论：缺探针、超时、陈旧报告一律 FAIL，
    # 不再有"SKIP 合成 PASS"这条隐式豁免；总判定要求所有请求主题全部通过。
    total = 'PASS' if theme_verdicts and all(theme_verdicts) else 'FAIL'
    emit('总判定: %s' % total)
    emit('证据目录: %s' % OUT_ACTUAL)
    (OUT_ACTUAL / 'probe_report.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return 0 if total != 'FAIL' else 1


if __name__ == '__main__':
    sys.exit(main())
