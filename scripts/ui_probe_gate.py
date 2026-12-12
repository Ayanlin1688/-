"""UI 探针门禁：几何截断 + 对比度 + DPI 缩放矩阵 + 折叠态宽度。

一条命令跑完 software-dev-guide-agent 的 qt_runtime_probe / qt_state_probe，
把结果收敛成 PASS / FAIL / SKIP 三态，供提交前自查或 CI 使用。

设计取舍：
- 探针装在用户级 skill 目录，不随本仓库分发，所以按 --probe > YANLIN_UI_PROBE >
  DSH_HOME/skills/... 三级解析；都找不到时输出 SKIP 且退出码 0，不阻断换机流程。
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
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'temp' / 'ui_probe'
SKIP_LOG = ROOT / 'temp' / 'ui_probe' / 'skip-log.jsonl'
MODULE = 'ui.main_window'
CLASS_NAME = 'MainWindow'
DEFAULT_SCALES = '1,1.25,1.5,1.75'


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
        return 1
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


def probe_candidates(explicit: str | None) -> list[str]:
    """与 resolve_probe 同源的候选列表，仅用于 SKIP 留痕时记录搜索路径。"""
    out = []
    if explicit:
        out.append(explicit)
    if os.getenv('YANLIN_UI_PROBE'):
        out.append(os.environ['YANLIN_UI_PROBE'])
    if os.getenv('DSH_HOME'):
        out.append(str(Path(os.environ['DSH_HOME']) / 'skills' / 'software-dev-guide-agent'
                       / 'scripts' / 'qt_runtime_probe.py'))
    out.append(str(Path.home() / '.dsh' / 'skills' / 'software-dev-guide-agent'
                   / 'scripts' / 'qt_runtime_probe.py'))
    return out


def run_probe(probe: Path, out_dir: Path, scales: str) -> tuple[bool, str, dict]:
    cmd = [sys.executable, '-X', 'utf8', str(probe),
           '--project-root', str(ROOT), '--module', MODULE, '--class-name', CLASS_NAME,
           '--output-dir', str(out_dir), '--scales', scales]
    env = dict(os.environ)
    env.setdefault('QT_QPA_PLATFORM', 'offscreen')
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900, env=env,
                              cwd=str(ROOT))
    except subprocess.TimeoutExpired:
        return False, '探针超时（>900s）', {}
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or '').strip().splitlines()[-3:]
        return False, '探针退出码 %d: %s' % (proc.returncode, ' | '.join(tail)), {}

    report = out_dir / 'qt-geometry-report.json'
    if not report.is_file():
        return False, '未生成 %s' % report.name, {}
    try:
        data = json.loads(report.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        return False, '报告解析失败: %s' % exc, {}

    groups = data.get('scale_views') or [{'scale': None,
                                          'viewports': data.get('viewports_tested', [])}]
    geom = contrast = pairs = 0
    worst = []
    for group in groups:
        for view in group.get('viewports', []):
            geom += int(view.get('issues_count') or 0)
            contrast += int(view.get('contrast_issues_count') or len(view.get('contrast_issues') or []))
            pairs += int(view.get('contrast_pairs_checked') or 0)
            if view.get('issues_count'):
                worst.append('%s@%s' % (view.get('viewport'), group.get('scale')))
    summary = {'scales': [g.get('scale') for g in groups], 'groups': len(groups),
               'contrast_pairs': pairs, 'geometry_issues': geom,
               'contrast_issues': contrast}
    ok = geom == 0 and contrast == 0
    detail = ('%d 档 × %d 组：几何 %d、对比度 %d（取样 %d 对）%s'
              % (len(groups), len(groups), geom, contrast, pairs,
                 '' if not worst else '  问题视口: ' + ', '.join(worst[:4])))
    return ok, detail, summary


def run_state_probe(probe: Path, out_dir: Path) -> tuple[str, str]:
    state_probe = probe.parent / 'qt_state_probe.py'
    if not state_probe.is_file():
        return 'SKIP', '未找到 qt_state_probe.py'
    cmd = [sys.executable, '-X', 'utf8', str(state_probe),
           '--project-root', str(ROOT), '--module', MODULE, '--class-name', CLASS_NAME,
           '--states', 'collapsed,expanded', '--output-dir', str(out_dir / 'states')]
    env = dict(os.environ)
    env.setdefault('QT_QPA_PLATFORM', 'offscreen')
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
        data = json.loads(report.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        return 'FAIL', '状态报告解析失败: %s' % exc
    totals = data.get('totals') or {}
    issues = int(totals.get('issues') or 0)
    width_fail = int(totals.get('width_assert_failures') or 0)
    widths = {name: state.get('sidebar_width')
              for name, state in (data.get('states') or {}).items()}
    ok = issues == 0 and width_fail == 0
    return ('PASS' if ok else 'FAIL'), (
        'collapsed=%s expanded=%s  几何 %d、宽度断言失败 %d'
        % (widths.get('collapsed'), widths.get('expanded'), issues, width_fail))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', help='qt_runtime_probe.py 路径')
    parser.add_argument('--scales', default=DEFAULT_SCALES, help='逗号分隔的缩放档，默认 1,1.25,1.5,1.75')
    parser.add_argument('--out', default=str(OUT), help='输出目录')
    parser.add_argument('--audit-skips', action='store_true',
                        help='只打印 SKIP 留痕汇总，不跑探针')
    args = parser.parse_args()

    if args.audit_skips:
        return audit_skips()

    OUT_ACTUAL = Path(args.out).resolve()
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
                             'scales': args.scales})
        emit('探针: 未找到 → SKIP（不计入判定；已留痕 %s）' % SKIP_LOG.name)
        emit('留痕时间: %s' % entry['at'])
        emit('提示: 设 YANLIN_UI_PROBE 指向 qt_runtime_probe.py，或让 DSH_HOME/skills 下存在 software-dev-guide-agent')
        emit('审计: py -3.12 scripts/ui_probe_gate.py --audit-skips')
        emit('=' * 72)
        emit('总判定: SKIP')
        (OUT_ACTUAL / 'probe_report.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        return 0

    emit('探针: %s' % probe)
    geom_ok, geom_detail, _summary = run_probe(probe, OUT_ACTUAL, args.scales)
    emit('1) 几何/截断/对比度/DPI 矩阵（期望全 0）: %s  %s'
         % (geom_detail, 'PASS' if geom_ok else 'FAIL'))

    state_verdict, state_detail = run_state_probe(probe, OUT_ACTUAL)
    emit('2) 折叠态宽度与几何（期望 collapsed=64）: %s  %s' % (state_detail, state_verdict))

    emit('=' * 72)
    if state_verdict == 'SKIP':
        total = 'PASS' if geom_ok else 'FAIL'
    else:
        total = 'PASS' if (geom_ok and state_verdict != 'FAIL') else 'FAIL'
    emit('总判定: %s' % total)
    emit('证据目录: %s' % OUT_ACTUAL)
    (OUT_ACTUAL / 'probe_report.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return 0 if total != 'FAIL' else 1


if __name__ == '__main__':
    sys.exit(main())
