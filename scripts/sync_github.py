"""Commit verified changes once, then push only to origin.

提交前会对 ui/ core/ main.py 的改动跑一次 UI 探针门禁：几何、截断、对比度与折叠态
全绿才允许提交，避免视觉回归混进历史。探针装在用户级 skill 目录，缺失时门禁输出
SKIP 不阻断；确需跳过时用 ``--skip-ui-probe`` 并说明理由。
"""
import argparse
import subprocess
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.config_manager import ConfigManager
from core.repository_sync import RepositorySync, GitSyncError, repository_secrets

UI_SCOPE = ('ui', 'core', 'main.py')
PROBE_SCALES = '1'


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


def probe_verdict():
    """返回 (是否放行, 说明)。探针缺失时放行并标 SKIP。"""
    gate = ROOT / 'scripts' / 'ui_probe_gate.py'
    if not gate.is_file():
        return True, 'SKIP（scripts/ui_probe_gate.py 缺失）'
    proc = subprocess.run([sys.executable, '-X', 'utf8', str(gate), '--scales', PROBE_SCALES],
                          capture_output=True, text=True, cwd=str(ROOT))
    lines = [line for line in (proc.stdout or '').strip().splitlines() if line.strip()]
    tail = ' | '.join(lines[-2:]) if lines else '(无输出)'
    if proc.returncode == 0:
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

    changed = ui_changed_files()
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
