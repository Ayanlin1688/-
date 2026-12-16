"""Guarded code-only Git commits and bounded pushes using locally stored Git auth."""
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time

from .log_redaction import redact_text

GITHUB_REPOSITORY = 'https://github.com/Ayanlin1688/-.git'


class GitSyncError(RuntimeError):
    pass


def default_repository_root():
    return Path(__file__).resolve().parent.parent


def validate_repository_root(root, secrets=()):
    """Inspect a selected working tree without staging, committing or pushing."""
    report = dict(root=str(root or ''), valid=False, errors=[])
    if not root:
        report['errors'].append('目录：请先选择本地项目Git根目录')
        return report
    try:
        selected = Path(root).resolve()
        report['root'] = str(selected)
        service = RepositorySync(root=selected, secrets=secrets)
        toplevel = Path(service._git(['rev-parse', '--show-toplevel'], timeout=10)).resolve()
    except (GitSyncError, OSError, ValueError) as error:
        report['errors'].append('目录：不是可用的Git工作区，请选择项目Git根目录；' + str(error))
        return report
    if toplevel != selected:
        report['errors'].append('目录：所选目录不是项目Git根目录，请选择 ' + str(toplevel))
    try:
        if service._git(['branch', '--show-current'], timeout=10) != 'main':
            report['errors'].append('分支：请先切换到main分支再同步')
    except GitSyncError:
        report['errors'].append('分支：无法读取当前分支，请确认处于main分支')
    try:
        origins = service._git(['remote', 'get-url', '--all', 'origin'], timeout=10).splitlines()
        push_origins = service._git(['remote', 'get-url', '--push', '--all', 'origin'], timeout=10).splitlines()
        expected = [GITHUB_REPOSITORY.rstrip('/')]
        if ([url.rstrip('/') for url in origins] != expected or
                [url.rstrip('/') for url in push_origins] != expected):
            report['errors'].append('origin：与项目授权仓库不一致（包括推送地址），拒绝同步，不会推送；只允许 ' + GITHUB_REPOSITORY)
    except GitSyncError:
        report['errors'].append('origin：无法读取授权仓库地址，拒绝同步，不会推送；只允许 ' + GITHUB_REPOSITORY)
    report['valid'] = not report['errors']
    return report


def repository_secrets(config):
    """Protect credentials for both the selected provider and saved stations."""
    sections = [config.get('api')]
    stations = config.get('stations')
    if isinstance(stations, list):
        sections.extend(stations)
    secrets = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        for key in ('api_key', 'upload_api_key'):
            value = section.get(key)
            if isinstance(value, str) and value.strip():
                secrets.append(value.strip())
    return tuple(dict.fromkeys(secrets))


class RepositorySync:
    _lock = threading.Lock()

    def __init__(self, root=None, secrets=(), log=None, expected_origin=GITHUB_REPOSITORY,
                 retry_delay=2):
        self.root = Path(root or default_repository_root()).resolve()
        self.secrets = tuple(secret for secret in secrets if secret)
        self.log = log or (lambda *_: None)
        self.expected_origin = expected_origin
        self.retry_delay = retry_delay

    def _git(self, args, timeout=45, allow_codes=(0,), raw=False):
        env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never', GCM_GUI_PROMPT='0')
        try:
            process = subprocess.run(['git', *args], cwd=self.root, env=env, capture_output=True,
                                     timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.TimeoutExpired) as error:
            raise GitSyncError(redact_text(f'Git执行失败：{error}', self.secrets)) from None
        if process.returncode not in allow_codes:
            output = (process.stderr or process.stdout).decode('utf-8', errors='replace').strip()
            raise GitSyncError(redact_text(output or f'Git退出码{process.returncode}', self.secrets))
        output = process.stdout.decode('utf-8', errors='replace')
        return output if raw else output.rstrip('\r\n')

    @staticmethod
    def _sensitive_path(name):
        path = Path(name)
        basename = path.name.casefold()
        folders = {part.casefold() for part in path.parts}
        return (basename in {'config.json', 'models_cache.json', 'models_cache.json.tmp'} or basename.startswith('.env') or
                basename.startswith(('submissions.sqlite3', '.storyboard-submissions.sqlite3', 'history.sqlite3')) or
                path.suffix.casefold() in {'.mp4', '.mov', '.avi', '.log', '.pyc', '.pyo', '.key', '.pem'} or
                bool(folders & {'artifacts', 'screenshots', 'temp', 'tmp', '__pycache__', '.vscode', '.idea', '.venv', 'venv', '视频输出目录', '视频保存目录'}))

    def _check_snapshot(self, staged=False):
        command = ['ls-files', '-z'] if staged else ['ls-files', '--cached', '--others', '--exclude-standard', '-z']
        names = self._git(command).split('\0')
        for name in filter(None, names):
            if self._sensitive_path(name):
                raise GitSyncError('已阻止同步敏感/生成文件：' + name)
            path = self.root / name
            if not staged:
                if not path.exists():
                    continue
                if path.is_symlink() or not path.resolve().is_relative_to(self.root):
                    raise GitSyncError('已阻止同步项目外链接：' + name)
            if path.is_dir():
                # `git ls-files --others` 把嵌套 git 仓库（如遗留 worktree）报成一条
                # 目录条目；旧实现直接 read_bytes() 会抛 PermissionError 裸 traceback。
                # 这里在 git add 之前就明确拒绝，避免把 gitlink 带进提交。
                raise GitSyncError('已阻止同步嵌套仓库目录：' + name + '（请先移出仓库再同步）')
            if staged:
                content = self._git(['show', ':' + name], raw=True)
            else:
                content = path.read_bytes().decode('utf-8', errors='replace')
            self._check_content(name, content)

    def _check_content(self, name, content):
        for secret in self.secrets:
            forms = {secret, json.dumps(secret, ensure_ascii=False)[1:-1], json.dumps(secret, ensure_ascii=True)[1:-1]}
            if any(value in content for value in forms):
                raise GitSyncError('已阻止同步含本地凭据的文件：' + name)
        if re.search(r'\b(?:sk-[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,})\b', content):
            raise GitSyncError('已阻止同步疑似API Key或GitHub凭据的文件：' + name)

    def _check_pending_history(self):
        base = self._git(['rev-parse', '--verify', '--quiet', 'refs/remotes/origin/main'], allow_codes=(0, 1))
        commits = self._git(['rev-list', 'HEAD', *(['^' + base] if base else [])]).splitlines()
        checked = set()
        for commit in commits:
            entries = self._git(['ls-tree', '-r', '-z', commit], raw=True).split('\0')
            for entry in filter(None, entries):
                metadata, name = entry.split('\t', 1)
                mode, kind, oid = metadata.split()
                if self._sensitive_path(name):
                    raise GitSyncError('已阻止待推送历史中的敏感文件：' + name + ' @ ' + commit[:12])
                if kind != 'blob' or mode == '12000':
                    raise GitSyncError('已阻止待推送历史中的链接/子模块：' + name)
                if oid not in checked:
                    self._check_content(name + ' @ ' + commit[:12], self._git(['cat-file', 'blob', oid], raw=True))
                    checked.add(oid)

    def _push_and_verify(self, remote, commit):
        args = ['push', '-u', remote, 'main'] if remote == 'origin' else ['push', remote, 'main']
        try:
            self._git(args, timeout=90)
            remote_head = self._git(['ls-remote', remote, 'refs/heads/main'])
        except GitSyncError as error:
            raise GitSyncError(f'{remote}推送失败：{error}') from None
        if not remote_head or remote_head.split()[0] != commit:
            raise GitSyncError(f'{remote}远端commit尚未与本地一致')

    def sync(self, message='refactor: 同步软件代码修改'):
        if not self._lock.acquire(blocking=False):
            raise GitSyncError('已有GitHub同步正在运行')
        try:
            root = Path(self._git(['rev-parse', '--show-toplevel'])).resolve()
            if root != self.root:
                raise GitSyncError('同步目录必须是项目Git根目录')
            if self._git(['branch', '--show-current']) != 'main':
                raise GitSyncError('请先切换到main分支再同步')
            if self._git(['remote', 'get-url', 'origin']).rstrip('/') != self.expected_origin.rstrip('/'):
                raise GitSyncError('origin与项目授权仓库不一致，停止同步')
            for name in ('config.json', 'models_cache.json', 'history.sqlite3', 'history.sqlite3-wal', 'history.sqlite3-shm',
                         'sample.mp4', 'sample.log', '__pycache__/sample.pyc', 'screenshots/sample.png', 'temp/sample.txt'):
                self._git(['check-ignore', '--no-index', name])
            self._check_snapshot()
            self._git(['add', '.'])
            self._check_snapshot(staged=True)
            changed = bool(self._git(['diff', '--cached', '--name-only']))
            if changed:
                if not re.match(r'^(feat|fix|refactor|docs):\s*\S', message):
                    raise GitSyncError('提交说明需使用feat/fix/refactor/docs前缀')
                self._git(['commit', '-m', message])
            commit = self._git(['rev-parse', 'HEAD'])
            self._check_pending_history()
            verified = []
            for attempt in range(3):
                try:
                    self._push_and_verify('origin', commit)
                    verified.append('origin')
                    self.log('已同步到GitHub，最新commit: ' + commit, 'success')
                    return dict(commit=commit, changed=changed, attempts=attempt + 1, remotes=('origin',))
                except GitSyncError as error:
                    if attempt == 2:
                        done = '、'.join(verified) or '无'
                        raise GitSyncError(
                            f'推送失败（共3次尝试）：{error}。已核验远端：{done}。本地提交已保留；请检查网络/GitHub登录后重试。'
                        ) from None
                    self.log(f'GitHub推送失败，准备重试{attempt + 1}/2：{error}', 'warning')
                    time.sleep(self.retry_delay)
        finally:
            self._lock.release()
