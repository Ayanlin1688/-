"""Commit verified changes once, then push only to origin.

提交前会对 ui/ core/ main.py 的改动跑一次 UI 探针门禁：几何、截断、对比度与折叠态
全绿才允许提交，避免视觉回归混进历史。门禁默认 4 档 × 8 页 × 双主题（light + dark，
与 CI 对齐，覆盖全部页面而不只是启动页）；输出 SKIP、或门禁脚本本身缺失时，一律按
失败处理（SKIP 不再放行）；确需跳过时用 ``--skip-ui-probe`` 并说明理由。
"""
import argparse
import os
import re
import subprocess
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.config_manager import ConfigManager
from core.repository_sync import RepositorySync, GitSyncError, repository_secrets

# tests 也纳入：只动测试的提交约占全部提交的 10%，平均只多 4.7 秒，
# 但它堵住的是「先改测试让门禁变绿」这条唯一还敞着的绕过路径。
UI_SCOPE = ('ui', 'core', 'main.py', 'tests')
# 门禁自身、以及决定门禁怎么跑的脚本也要纳入：否则改 scripts/ui_probe_gate.py
# 就能让门禁恒过而不触发任何检查（只读审计列出的绕过路径之一）。
GATE_SCOPE = ('scripts/ui_probe_gate.py', 'scripts/sync_github.py', 'scripts/probe',
              '.github/workflows/ci.yml', 'requirements.txt')
# 默认四档。以前写死 '1'，于是本地与 CI 都只验 100% 一档，125%/150%
# （Windows 笔记本最常见的两档）从来没进过门禁。
PROBE_SCALES = os.getenv('YANLIN_PROBE_SCALES', '1,1.25,1.5,1.75')
# 默认全 8 页，与 CI 的 --pages all 对齐，避免其它页面回归拖到 CI 才暴露。
PROBE_PAGES = os.getenv('YANLIN_PROBE_PAGES', 'all')
# 默认浅色 + 暗色两套主题，各起独立进程从配置出生即固定主题（运行中切主题不可靠）。
PROBE_THEMES = os.getenv('YANLIN_PROBE_THEMES', 'light,dark')


def _git_lines(*args):
    proc = subprocess.run(['git', *args], capture_output=True, text=True, cwd=str(ROOT))
    return [line for line in (proc.stdout or '').splitlines() if line.strip()]


def ui_changed_files():
    """本次待提交（暂存 / 未暂存 / 未跟踪）里落在 UI 作用域内的文件。"""
    collected = set()
    for args in (('diff', '--cached', '--name-only'),
                 ('diff', '--name-only'),
                 ('ls-files', '--others', '--exclude-standard')):
        collected.update(_git_lines(*args, '--', *UI_SCOPE))
    return sorted(collected)


def gate_changed_files():
    """门禁脚本自身的改动：改了门禁就必须重新完整跑一遍，不能借作用域豁免。"""
    collected = set()
    for args in (('diff', '--cached', '--name-only'),
                 ('diff', '--name-only'),
                 ('ls-files', '--others', '--exclude-standard')):
        collected.update(_git_lines(*args, '--', *GATE_SCOPE))
    return sorted(collected)


def probe_verdict():
    """返回 (是否放行, 说明)。门禁缺失或输出 SKIP 时一律不放行，避免假绿。"""
    gate = ROOT / 'scripts' / 'ui_probe_gate.py'
    if not gate.is_file():
        return False, 'FAIL（scripts/ui_probe_gate.py 缺失，门禁不可用）'
    proc = subprocess.run([sys.executable, '-X', 'utf8', str(gate), '--scales', PROBE_SCALES,
                           '--pages', PROBE_PAGES, '--themes', PROBE_THEMES],
                          capture_output=True, text=True, encoding='utf-8', errors='replace',
                          cwd=str(ROOT))
    output = (proc.stdout or '') + (proc.stderr or '')
    lines = [line for line in output.strip().splitlines() if line.strip()]
    tail = ' | '.join(lines[-2:]) if lines else '(无输出)'
    # 门禁不再有「总判定: SKIP」这条输出：探针缺失走退出码 3、可信度自检走 4、
    # 结论失败走 1，全部落到下面的非零分支，不会再出现 SKIP 被当 PASS。
    if proc.returncode == 0:
        themes = [token.strip().lower() for token in str(PROBE_THEMES or '').split(',')
                  if token.strip()]
        if not themes:
            return False, 'FAIL（未指定主题，实际：%s）' % tail
        # 每个请求主题一行：``主题 light: 4 档 × 3 视口 × 8 页（共 96 组）… PASS``。
        theme_lines = {}
        for line in lines:
            match = re.match(r'^\s*主题\s+(\w+)\s*:\s*(.*?)\s+(PASS|FAIL)\s*$', line)
            if match:
                theme_lines[match.group(1).lower()] = (match.group(2), match.group(3))
        pages_all = str(PROBE_PAGES or '').strip().lower() == 'all'
        for theme in themes:
            if theme not in theme_lines:
                return False, 'FAIL（缺少主题 %s 的探针结果，实际：%s）' % (theme, tail)
            detail_line, verdict = theme_lines[theme]
            if verdict != 'PASS':
                return False, 'FAIL（主题 %s 未通过，实际：%s）' % (theme, tail)
            # 档数下限：YANLIN_PROBE_SCALES 能把档位下调且自洽通过，这里硬断言跑满四档。
            if '4 档 ×' not in detail_line:
                return False, 'FAIL（主题 %s 未跑满 4 档，实际：%s）' % (theme, tail)
            # 页数下限：默认/显式 all 时必须跑满 8 页（96 组），否则退回只跑启动页会假绿。
            if pages_all and '8 页' not in detail_line and '96 组' not in detail_line:
                return False, 'FAIL（主题 %s 未跑满 8 页，实际：%s）' % (theme, tail)
        # 放行标记与通过标记必须分开：门禁带 --allow-skip 时输出 SKIP-ALLOWED 但退出码 0，
        # 谁给本函数的 cmd 补上 --allow-skip 就会被这里挡住，不会变成整体假绿。
        if 'SKIP-ALLOWED' in output:
            return False, 'FAIL（门禁被 --allow-skip 放行，不算通过：%s）' % tail
        return True, 'PASS  ' + tail
    return False, 'FAIL  ' + tail


def record_gate_skip(reason, changed):
    """把 --skip-ui-probe 的跳过写进与探针同一份日志，便于 --audit-skips 汇总。"""
    import json
    from datetime import datetime
    path = ROOT / 'temp' / 'ui_probe' / 'skip-log.jsonl'
    entry = {
        'at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'reason': 'skip-ui-probe-flag',
        'detail': reason,
        'files': list(changed)[:20],
        'project_root': str(ROOT),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--message', default='refactor: 同步软件代码修改')
    parser.add_argument('--message-file', type=Path)
    parser.add_argument('--skip-ui-probe', metavar='REASON', default=None,
                        help='跳过 UI 探针门禁并给出原因；提交说明里也必须出现 '
                             '"[SKIP-UI-PROBE] <原因>"，否则拒绝提交')
    args = parser.parse_args()
    message = args.message_file.read_text(encoding='utf-8').strip() if args.message_file else args.message

    # 探针基线与清单同批改动时，必须显式签字：否则「升级探针」和「让门禁恒过」
    # 在 git 里长得一模一样（审计：清单与被测探针同源自证，无法自动辨别语义）。
    baseline_touched = sorted(
        set(_git_lines('diff', '--cached', '--name-only', '--', 'scripts/probe'))
        | set(_git_lines('diff', '--name-only', '--', 'scripts/probe'))
        | set(_git_lines('ls-files', '--others', '--exclude-standard', '--', 'scripts/probe')))
    if baseline_touched and '[PROBE-BASELINE]' not in message:
        print('ERROR: 改动了探针基线（%d 个文件：%s），提交说明里必须出现 '
              '"[PROBE-BASELINE] <原因>"，否则无法区分「升级探针」与「让门禁恒过」'
              % (len(baseline_touched), ', '.join(baseline_touched[:4])), flush=True)
        return 1

    changed = sorted(set(ui_changed_files()) | set(gate_changed_files()))
    if changed and not args.skip_ui_probe:
        ok, detail = probe_verdict()
        print(f'[{"PASS" if ok else "FAIL"}] UI 探针门禁（{len(changed)} 个 UI 文件）: {detail}',
              flush=True)
        if not ok:
            print('ERROR: UI 探针门禁未通过，先修视觉问题再提交；'
                  '确需跳过请加 --skip-ui-probe 并在提交说明里写明原因', flush=True)
            return 1
    elif changed:
        # 跳过门禁必须留痕且可核对：空原因、或提交说明里没有对应标记，一律拒绝。
        reason = (args.skip_ui_probe or '').strip()
        marker = '[SKIP-UI-PROBE]'
        if not reason:
            print('ERROR: --skip-ui-probe 必须给出非空原因', flush=True)
            return 1
        if marker not in message or reason not in message:
            print('ERROR: 提交说明里必须出现 "%s %s"，否则无法追溯这次跳过' % (marker, reason),
                  flush=True)
            return 1
        record_gate_skip(reason, changed)
        print('[SKIP] UI 探针门禁被跳过（%d 个 UI 文件）: %s' % (len(changed), reason), flush=True)

    config = ConfigManager().load_config()
    secrets = repository_secrets(config)
    try:
        RepositorySync(ROOT, secrets, log=lambda text, level: print(f'[{level.upper()}] {text}', flush=True)).sync(message)
    except GitSyncError as error:
        print('ERROR: ' + str(error)); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
