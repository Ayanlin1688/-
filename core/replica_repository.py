"""Durable projects and owned media for the native video-reference workflow."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sqlite3
import threading
from uuid import UUID, uuid4


PROJECT_STATUSES = (
    'draft', 'uploading', 'submitting', 'queued', 'processing', 'saving',
    'succeeded', 'failed', 'cancelled', 'uncertain',
)
ACTIVE_STATUSES = ('uploading', 'submitting', 'queued', 'processing', 'saving')
SHOT_STATUSES = ('draft', 'submitting', 'queued', 'processing', 'succeeded', 'failed', 'uncertain')
RECOVERABLE_SHOT_STATUSES = ('submitting', 'queued', 'processing', 'uncertain')

_SCHEMA = """
CREATE TABLE IF NOT EXISTS replica_projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    reference_video_path TEXT NOT NULL DEFAULT '',
    product_images_json TEXT NOT NULL DEFAULT '[]',
    prompt TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    ratio TEXT NOT NULL DEFAULT '16:9',
    duration INTEGER NOT NULL DEFAULT 5,
    resolution TEXT NOT NULL DEFAULT '720p',
    language TEXT NOT NULL DEFAULT 'zh-CN',
    task_id TEXT NOT NULL DEFAULT '',
    result_path TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_progress REAL NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    result_url TEXT NOT NULL DEFAULT '',
    task_history_json TEXT NOT NULL DEFAULT '[]',
    claim_token TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_replica_updated ON replica_projects(updated_at DESC);
CREATE TABLE IF NOT EXISTS replica_shots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT,
    shot_index INTEGER,
    start REAL,
    duration REAL,
    status TEXT DEFAULT 'draft',
    task_id TEXT DEFAULT '',
    result_path TEXT DEFAULT '',
    error TEXT DEFAULT '',
    updated_at TEXT,
    UNIQUE(project_id, shot_index)
);
CREATE INDEX IF NOT EXISTS idx_replica_shots_project ON replica_shots(project_id, shot_index);
"""
_EDITABLE = {
    'title', 'reference_video_path', 'product_images', 'prompt', 'model', 'ratio',
    'duration', 'resolution', 'language', 'notes',
}
_INTERNAL = {'status', 'task_id', 'result_path', 'result_url', 'error', 'last_progress', 'archived'}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


class ReplicaRepository:
    """SQLite is required before submitting a task so a restart cannot replay it."""

    def __init__(self, path=None, projects_root=None):
        if path is None:
            # 与配置/技能库同源：%APPDATA%\Yanlin，YANLIN_CONFIG_DIR 可覆盖为便携模式。
            from .config_manager import default_config_path
            path = default_config_path().parent / 'replica_projects.sqlite3'
        self.path = Path(path)
        self.projects_root = Path(projects_root or self.path.with_name('replica_projects')).resolve()
        self.lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.projects_root.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript(_SCHEMA)
            columns = {row['name'] for row in connection.execute('PRAGMA table_info(replica_projects)')}
            if 'archived' not in columns:
                connection.execute(
                    'ALTER TABLE replica_projects ADD COLUMN archived INTEGER NOT NULL DEFAULT 0')
            connection.commit()

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(str(self.path), timeout=15)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.execute('PRAGMA synchronous=FULL')
            yield connection
        finally:
            connection.close()

    @staticmethod
    def _record(row):
        if row is None:
            return None
        record = dict(row)
        record['product_images'] = json.loads(record['product_images_json'])
        record['task_history'] = json.loads(record['task_history_json'])
        record.pop('claim_token', None)
        return record

    @staticmethod
    def _fields(fields):
        unknown = set(fields) - _EDITABLE - _INTERNAL
        if unknown:
            raise ValueError('复刻项目包含无法识别的字段')
        values = dict(fields)
        if 'status' in values and values['status'] not in PROJECT_STATUSES:
            raise ValueError('复刻项目状态无效')
        if 'product_images' in values:
            images = values.pop('product_images')
            if not isinstance(images, (list, tuple)) or len(images) > 6:
                raise ValueError('商品图必须为 1–6 张图片')
            values['product_images_json'] = json.dumps([str(item) for item in images], ensure_ascii=False)
        for key in values:
            if key not in {'duration', 'last_progress', 'archived'}:
                values[key] = str(values[key] or '')
        if 'archived' in values:
            if values['archived'] not in (0, 1, False, True, '0', '1'):
                raise ValueError('复刻项目归档状态无效')
            values['archived'] = int(values['archived'])
        if 'duration' in values and (type(values['duration']) is not int or values['duration'] < 1):
            raise ValueError('复刻时长必须是正整数')
        if 'last_progress' in values:
            values['last_progress'] = max(0, min(100, float(values['last_progress'])))
        return values

    def create(self, **fields):
        values = self._fields(fields)
        identity = uuid4().hex
        stamp = _now()
        values = dict(id=identity, title='未命名复刻项目', status='draft', created_at=stamp,
                      updated_at=stamp) | values
        columns = ','.join(values)
        placeholders = ','.join('?' for _ in values)
        with self.lock, self._connection() as connection:
            with connection:
                connection.execute(f'INSERT INTO replica_projects({columns}) VALUES({placeholders})', tuple(values.values()))
        return self.get(identity)

    def get(self, project_id):
        with self.lock, self._connection() as connection:
            return self._record(connection.execute('SELECT * FROM replica_projects WHERE id=?', (str(project_id),)).fetchone())

    def list_projects(self, search='', status=None, include_archived=True):
        predicates, parameters = [], []
        if search:
            predicates.append('(instr(lower(title), lower(?)) > 0 OR instr(lower(prompt), lower(?)) > 0)')
            parameters.extend((str(search), str(search)))
        if status:
            if str(status) == 'archived':
                predicates.append('archived=1')
            else:
                predicates.append('status=?')
                parameters.append(str(status))
        elif not include_archived:
            predicates.append('archived=0')
        where = ' WHERE ' + ' AND '.join(predicates) if predicates else ''
        with self.lock, self._connection() as connection:
            return [self._record(row) for row in connection.execute(
                'SELECT * FROM replica_projects' + where + ' ORDER BY updated_at DESC, id DESC', parameters)]

    def list(self, search='', status=None, include_archived=True):
        return self.list_projects(search, status, include_archived)

    def update(self, project_id, *, _internal=False, _claim_token=None, **fields):
        values = self._fields(fields)
        if not values:
            return self.get(project_id)
        values['updated_at'] = _now()
        with self.lock, self._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            row = connection.execute('SELECT * FROM replica_projects WHERE id=?', (str(project_id),)).fetchone()
            if row is None:
                raise ValueError('复刻项目不存在，请刷新列表')
            if _claim_token is not None and row['claim_token'] != _claim_token:
                return self._record(row)
            if (not _internal and set(fields) & _EDITABLE
                    and (row['task_id'] or row['status'] not in ('draft', 'failed'))):
                raise ValueError('任务已提交，请等待结果后再新建项目')
            assignments = ','.join(key + '=?' for key in values)
            connection.execute('UPDATE replica_projects SET ' + assignments + ' WHERE id=?', (*values.values(), str(project_id)))
            connection.commit()
        return self.get(project_id)

    def project_dir(self, project_id):
        try:
            identity = UUID(str(project_id)).hex
        except (ValueError, AttributeError):
            raise ValueError('复刻项目编号无效') from None
        candidate = self.projects_root / identity
        if candidate.resolve().parent != self.projects_root or candidate.is_symlink():
            raise ValueError('复刻项目目录无效')
        return candidate

    def copy_media(self, project_id, source, kind='image'):
        if self.get(project_id) is None:
            raise ValueError('复刻项目不存在，请刷新列表')
        source = Path(source).resolve()
        if not source.is_file():
            raise ValueError('参考素材不存在，请重新选择')
        folder = self.project_dir(project_id) / 'inputs'
        folder.mkdir(parents=True, exist_ok=True)
        if source.parent == folder.resolve():
            return str(source)
        extension = source.suffix.lower()
        name = ('reference-' if kind == 'video' else 'product-') + uuid4().hex + extension
        destination = folder / name
        temporary = folder / (name + '.part')
        try:
            shutil.copyfile(source, temporary)
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
        return str(destination)

    def claim_submission(self, project_id):
        token = uuid4().hex
        with self.lock, self._connection() as connection:
            with connection:
                changed = connection.execute(
                    "UPDATE replica_projects SET status='uploading', claim_token=?, error='', last_progress=0, updated_at=? "
                    "WHERE id=? AND status IN ('draft','failed') AND task_id=''",
                    (token, _now(), str(project_id))).rowcount
        return token if changed else None

    def begin_creation(self, project_id, token):
        with self.lock, self._connection() as connection:
            with connection:
                changed = connection.execute(
                    "UPDATE replica_projects SET status='submitting', updated_at=? WHERE id=? AND status='uploading' AND claim_token=?",
                    (_now(), str(project_id), token)).rowcount
        return bool(changed)

    def record_task(self, project_id, token, task_id):
        with self.lock, self._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            row = connection.execute('SELECT * FROM replica_projects WHERE id=? AND claim_token=?', (str(project_id), token)).fetchone()
            if row is None:
                raise ValueError('复刻提交记录已变更，请刷新项目')
            history = json.loads(row['task_history_json'])
            history.append(dict(task_id=str(task_id), model=row['model'], created_at=_now()))
            connection.execute(
                "UPDATE replica_projects SET task_id=?,task_history_json=?,status='queued',error='',updated_at=? WHERE id=? AND claim_token=?",
                (str(task_id), json.dumps(history, ensure_ascii=False), _now(), str(project_id), token))
            connection.commit()
        return self.get(project_id)

    def recoverable(self):
        return [record for record in self.list_projects() if record['status'] in (*ACTIVE_STATUSES, 'uncertain')]

    def recover_interrupted(self):
        with self.lock, self._connection() as connection:
            with connection:
                # Revoking an upload claim also prevents that old worker from reaching POST.
                connection.execute(
                    "UPDATE replica_projects SET status='draft',claim_token='',error=?,updated_at=? WHERE status='uploading' AND task_id=''",
                    ('素材上传已中断，可以继续制作', _now()))
                connection.execute(
                    "UPDATE replica_projects SET status='uncertain',error=?,updated_at=? WHERE status='submitting' AND task_id=''",
                    ('创建结果待确认，已保留项目，请联系维护者核对任务', _now()))
                connection.execute(
                    "UPDATE replica_projects SET status='queued',updated_at=? WHERE status='submitting' AND task_id<>''", (_now(),))
        return self.recoverable()

    def delete(self, project_id):
        with self.lock, self._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            row = connection.execute('SELECT status FROM replica_projects WHERE id=?', (str(project_id),)).fetchone()
            if row is None:
                return False
            if row['status'] in ('uploading', 'submitting', 'saving'):
                raise ValueError('项目正在处理，请稍后删除')
            folder = self.project_dir(project_id)
            if folder.exists():
                shutil.rmtree(folder)
            connection.execute('DELETE FROM replica_projects WHERE id=?', (str(project_id),))
            connection.commit()
        return True

    def archive(self, project_id):
        """Hide a project from the active list while preserving all task history."""
        with self.lock, self._connection() as connection:
            with connection:
                changed = connection.execute(
                    'UPDATE replica_projects SET archived=1,updated_at=? WHERE id=?',
                    (_now(), str(project_id))).rowcount
        if not changed:
            raise ValueError('复刻项目不存在，请刷新列表')
        return self.get(project_id)

    def restore(self, project_id):
        """Restore an archived project to the normal project list."""
        with self.lock, self._connection() as connection:
            with connection:
                changed = connection.execute(
                    'UPDATE replica_projects SET archived=0,updated_at=? WHERE id=?',
                    (_now(), str(project_id))).rowcount
        if not changed:
            raise ValueError('复刻项目不存在，请刷新列表')
        return self.get(project_id)

    def replace_shots(self, project_id, shots):
        # shots: iterable of dict(index=int, start=float, duration=float); replaces all rows for the project.
        if self.get(project_id) is None:
            raise ValueError('复刻项目不存在，请刷新列表')
        prepared = []
        seen = set()
        for shot in shots:
            index = int(shot['index'])
            if index in seen:
                raise ValueError('镜头序号重复')
            seen.add(index)
            prepared.append((str(project_id), index, float(shot['start']), float(shot['duration'])))
        stamp = _now()
        with self.lock, self._connection() as connection:
            with connection:
                connection.execute('DELETE FROM replica_shots WHERE project_id=?', (str(project_id),))
                connection.executemany(
                    "INSERT INTO replica_shots(project_id, shot_index, start, duration, status, updated_at) "
                    "VALUES(?,?,?,?,'draft',?)",
                    [(*row, stamp) for row in prepared])
        return self.list_shots(project_id)

    def list_shots(self, project_id):
        with self.lock, self._connection() as connection:
            rows = connection.execute(
                'SELECT * FROM replica_shots WHERE project_id=? ORDER BY shot_index ASC',
                (str(project_id),)).fetchall()
        return [dict(row) for row in rows]

    def claim_shot(self, project_id, shot_index):
        with self.lock, self._connection() as connection:
            with connection:
                changed = connection.execute(
                    "UPDATE replica_shots SET status='submitting', error='', updated_at=? "
                    "WHERE project_id=? AND shot_index=? AND status IN ('draft','failed')",
                    (_now(), str(project_id), int(shot_index))).rowcount
        return bool(changed)

    def record_shot_task(self, project_id, shot_index, task_id):
        with self.lock, self._connection() as connection:
            with connection:
                changed = connection.execute(
                    "UPDATE replica_shots SET status='queued', task_id=?, error='', updated_at=? "
                    'WHERE project_id=? AND shot_index=?',
                    (str(task_id), _now(), str(project_id), int(shot_index))).rowcount
        return bool(changed)

    def update_shot(self, project_id, shot_index, **fields):
        allowed = {'status', 'task_id', 'result_path', 'error', 'start', 'duration'}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError('镜头包含无法识别的字段')
        values = dict(fields)
        if 'status' in values and values['status'] not in SHOT_STATUSES:
            raise ValueError('镜头状态无效')
        if 'start' in values:
            values['start'] = float(values['start'])
        if 'duration' in values:
            values['duration'] = float(values['duration'])
        values['updated_at'] = _now()
        assignments = ','.join(key + '=?' for key in values)
        with self.lock, self._connection() as connection:
            with connection:
                changed = connection.execute(
                    'UPDATE replica_shots SET ' + assignments + ' WHERE project_id=? AND shot_index=?',
                    (*values.values(), str(project_id), int(shot_index))).rowcount
        return bool(changed)

    def recoverable_shots(self):
        with self.lock, self._connection() as connection:
            placeholders = ','.join('?' for _ in RECOVERABLE_SHOT_STATUSES)
            rows = connection.execute(
                f'SELECT * FROM replica_shots WHERE status IN ({placeholders}) ORDER BY project_id, shot_index',
                RECOVERABLE_SHOT_STATUSES).fetchall()
        return [dict(row) for row in rows]

    def close(self):
        """Connections are scoped to each operation and have already been closed."""


def get_replica_repository(config_manager):
    repository = getattr(config_manager, '_replica_repository', None)
    if repository is None:
        repository = ReplicaRepository(Path(config_manager.path).with_name('replica_projects.sqlite3'))
        config_manager._replica_repository = repository
    return repository
