"""Atomic JSON configuration and history persistence."""

from __future__ import annotations

import copy
import json
import os
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable

from .builtin_relay import BUILTIN_RELAY, ensure_builtin_relay, set_builtin_api_key
from .history_store import HistoryStore
from .ecommerce.persistence import EcommerceImageStore
from .model_catalog import normalize_model_id


DEFAULT_CONFIG: dict[str, Any] = {
    "paths": {"prompts": "", "images": "", "output": ""},
    "ecommerce": {
        "analysis_model": "gemini-3.8-flash",
        "image_model": "gpt-image-2.5-sunburst",
        "default_tier": "1K",
        "default_carousel_ratio": "1:1",
        "default_detail_ratio": "3:4",
        "default_carousel_count": 3,
        "default_detail_count": 4,
        "language": "zh",
        "max_concurrency": 5,
        "thumbnail_adaptive": True,
    },
    "image_generation": {
        "ratio": "9:16",
        "tier": "1K",
        "count": 1,
        "custom_prompts": [],
    },
    "video_creation": {
        "model": "",
        "mode": "text",
        "ratio": "9:16",
        "output_size": "",
        "duration": 5,
        "count": 1,
        "reference_images": [],
        "reference_videos": [],
        "reference_audios": [],
    },
    "workspace": {
        "model": "video-v3",
        "aspect_ratio": "16:9",
        "resolution": "720p",
        "duration": 8,
        "generate_audio": True,
        "poll_interval": 5,
        "poll_timeout": 7200,
        "max_retries": 3,
        "skip_threshold": 3,
        "seed": "",
    },
    "api": {
        "base_url": BUILTIN_RELAY["base_url"],
        "api_key": "",
        "upload_url": BUILTIN_RELAY["upload_url"],
        "upload_api_key": "",
        "auto_upload_missing": True,
    },
    "line_routing": {"video": "active", "chat": "active", "image": "active"},
    "chat_model_pool": {
        "enabled": False, "strategy": "轮询", "auto_failover": True, "cooldown": 30, "models": [],
    },
    "image_model_pool": {
        "enabled": False, "strategy": "轮询", "auto_failover": True, "cooldown": 30, "models": [],
    },
    "model_pool": {
        "enabled": False,
        "strategy": "轮询",
        "auto_failover": True,
        "cooldown": 30,
        "models": [
            {"name": "video-v3", "enabled": True, "status": "健康"},
            {"name": "video-v2", "enabled": True, "status": "健康"},
        ],
    },
    "task_strategy": {
        "prevent_duplicates": True,
        "max_concurrency": 5,
        "auto_retry": True,
        "max_retries": 3,
        "retry_interval": 3,
        "failure_skip_threshold": 3,
        "unmatched_prompt": "跳过并警告",
        "naming_rule": "{序号}_{提示词名}.mp4",
        "open_folder_after_download": False,
        "watch_interval": 0,
        "disk_cleanup_days": 7,
        "disk_min_free_gb": 2,
    },
    "defaults": {
        "model": "video-v3",
        "aspect_ratio": "16:9",
        "resolution": "720p",
        "duration": 8,
        "poll_interval": 5,
    },
    "appearance": {"theme": "auto", "accent": "", "language": "简体中文", "blur": False, "reduce_motion": False,
                   "ui_scale": "auto", "window_geometry": None},
    "diagnostics": {"debug_mode": False},
    "updates": {"manifest_url": "", "check_on_start": True},
    "sync": {"repo_root": ""},
    "license": {"key": "", "trial_started": "", "trial_days": 14, "enforce": True},
    "prompt_detection": {"enabled": True, "fallback_model": ""},
    "prompt_conversion": {"enabled": True, "preserve_original": True, "prefer_same_format": True},
    "model_overrides": {},
    "schedule": {
        "enabled": False, "time": "23:00", "mode": "once", "after_finish": "keep",
        "next_run": "", "last_run": "",
    },
    "matching_order": {},
    "match_overrides": {},
    "history": [],
    "scan_settings": {"recursive": True},
    "download_settings": {"overwrite_existing": False, "naming_rule": "{序号}_{提示词名}.mp4", "aigc_metadata": True,
                          "parallel_download": True},
    "stations": [],
    "stations_active": "",
    "prompts_dir": "",
    "images_dir": "",
    "output_dir": "",
}

# v3.8.3：10 套旧主题收敛为 dark/light + 强调色覆盖。旧主题 id → (明暗档, 强调色)。
# 仅供 r13 一次性迁移使用；ui/ 不得再出现这些 id 的分支。
LEGACY_THEME_PAIR = {
    'midnight': ('dark', '#6366F1'),
    'nebula': ('dark', '#A855F7'),
    'abyss': ('dark', '#0D9488'),
    'graphite': ('dark', '#B8743F'),
    'dusk': ('dark', '#EA580C'),
    'mist': ('light', '#2F6FED'),
    'sand': ('light', '#B06E2C'),
    'aurora': ('light', '#4A8DFF'),
}

# The three directory selectors persist under `paths`; these flat aliases keep
# config.json compatible with the named fields prompts_dir/images_dir/output_dir.
DIRECTORY_ALIASES = (('prompts', 'prompts_dir'), ('images', 'images_dir'), ('output', 'output_dir'))

LEGACY_CONFIG = Path(__file__).resolve().parent.parent / "config.json"

_LEGACY_DATA_FILES = ('submissions.sqlite3', 'history.sqlite3', 'models_cache.json', 'config.json')


def default_config_path() -> Path:
    """默认数据目录：%APPDATA%\\Yanlin；YANLIN_CONFIG_DIR 可覆盖为便携模式。"""
    override = os.environ.get('YANLIN_CONFIG_DIR', '').strip()
    if override:
        return Path(override).expanduser() / 'config.json'
    base = os.environ.get('APPDATA') or os.environ.get('LOCALAPPDATA')
    if base:
        return Path(base) / 'Yanlin' / 'config.json'
    return LEGACY_CONFIG


def _copy_sqlite(source: Path, target: Path) -> None:
    """通过 SQLite 备份接口拷贝：即使源库正被运行中的实例使用，也是安全快照。"""
    if target.exists():
        target.unlink()
    source_conn = sqlite3.connect(str(source), timeout=10)
    try:
        target_conn = sqlite3.connect(str(target))
        try:
            source_conn.backup(target_conn)
        finally:
            target_conn.close()
    finally:
        source_conn.close()


def _migrate_legacy_files(target: Path) -> None:
    """补迁缺失数据；配置最后发布，避免首次迁移使用缺少提交账本的新目录。"""
    try:
        if not LEGACY_CONFIG.is_file() or target.parent == LEGACY_CONFIG.parent:
            return
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    for name in _LEGACY_DATA_FILES:
        source = LEGACY_CONFIG.parent / name
        destination = target.parent / name
        if not source.is_file() or destination.exists():
            continue
        temporary = None
        try:
            fd, staging = tempfile.mkstemp(prefix='.migrate-', suffix='.tmp', dir=target.parent)
            os.close(fd)
            temporary = Path(staging)
            if name.endswith('.sqlite3'):
                _copy_sqlite(source, temporary)
            else:
                shutil.copy2(source, temporary)
            # Both operations fail if another instance published the target first.
            if os.name == 'nt':
                os.rename(temporary, destination)
            else:
                os.link(temporary, destination)
        except FileExistsError:
            continue
        except Exception:
            if name.endswith('.sqlite3'):
                return
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass


def _deep_merge(defaults: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(defaults)
    for key, value in values.items():
        if isinstance(merged.get(key), dict):
            if isinstance(value, dict):
                merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _normalize_model_pool(pool: Any) -> bool:
    """Normalize and merge model-pool entries in place.

    The first entry for a model remains authoritative for metadata.  Duplicate
    entries only contribute their enabled state, which is merged with a
    logical OR so migration never silently disables a model.
    """
    if not isinstance(pool, dict) or not isinstance(pool.get('models'), list):
        return False
    models = pool['models']
    changed = False
    normalized: list[Any] = []
    indexes: dict[str, int] = {}
    for entry in models:
        if not isinstance(entry, dict) or 'name' not in entry:
            normalized.append(entry)
            continue
        original = entry.get('name')
        name = normalize_model_id(original)
        if name != original:
            entry['name'] = name
            changed = True
        key = str(name)
        previous_index = indexes.get(key)
        if previous_index is None:
            indexes[key] = len(normalized)
            normalized.append(entry)
            continue
        previous = normalized[previous_index]
        previous_enabled = bool(previous.get('enabled', False))
        duplicate_enabled = bool(entry.get('enabled', False))
        if previous_enabled or duplicate_enabled:
            if previous.get('enabled') is not True:
                previous['enabled'] = True
                changed = True
        changed = True
    if normalized != models:
        pool['models'] = normalized
        changed = True
    return changed


def _normalize_config_model_ids(config: dict[str, Any]) -> bool:
    """Apply the one-time r12 model-ID cleanup to an in-memory config."""
    changed = False
    for section, key in (
        ('ecommerce', 'analysis_model'),
        ('ecommerce', 'image_model'),
        ('defaults', 'model'),
        ('prompt_detection', 'fallback_model'),
    ):
        target = config.get(section)
        if not isinstance(target, dict) or key not in target:
            continue
        original = target.get(key)
        normalized = normalize_model_id(original)
        if normalized != original:
            target[key] = normalized
            changed = True
    for key in ('model_pool', 'chat_model_pool', 'image_model_pool'):
        changed = _normalize_model_pool(config.get(key)) or changed
    return changed


class ConfigManager:
    """Owns the in-memory configuration and its JSON representation."""

    def __init__(self, path: str | Path | None = None, migrate: bool = False) -> None:
        if path is not None:
            self.path = Path(path)
        else:
            self.path = default_config_path()
            if migrate:
                _migrate_legacy_files(self.path)
            if (not self.path.exists() and LEGACY_CONFIG.exists()
                    and not os.environ.get('YANLIN_CONFIG_DIR', '').strip()):
                # 新目录尚未就绪（或未迁移）时回退旧位置，优先保住既有配置。
                self.path = LEGACY_CONFIG
        self.config: dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.error_callback = None
        self.load_error = ''  # 最近一次加载失败原因（供界面提示；每次加载先清空）
        self._history_store: HistoryStore | None = None
        self._ecommerce_store: EcommerceImageStore | None = None

    def load_config(self) -> dict[str, Any]:
        self.load_error = ''
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("configuration root must be an object")
            for key, default in DEFAULT_CONFIG.items():
                if isinstance(default, dict) and key in raw and not isinstance(raw[key], dict):
                    raw[key] = copy.deepcopy(default)
            self.config = _deep_merge(DEFAULT_CONFIG, raw)
            relay_changed = ensure_builtin_relay(self.config)
            appearance = self.config['appearance']
            if appearance.get('theme') not in ('auto', 'light', 'dark'):
                appearance['theme'] = 'auto'
            language = str(appearance.get('language') or '').lower()
            appearance['language'] = ('English' if language.startswith('en') else '简体中文')
            # Normalize legacy aliases before any migration writes a checkpoint.
            for key, alias in DIRECTORY_ALIASES:
                value = self.config['paths'].get(key)
                if value:
                    self.config[alias] = value
                elif self.config.get(alias):
                    self.config['paths'][key] = self.config[alias]
            if 'naming_rule' not in raw.get('download_settings', {}):
                self.config['download_settings']['naming_rule'] = self.config['task_strategy']['naming_rule']
            self.config['task_strategy']['naming_rule'] = self.config['download_settings']['naming_rule']
            self.config['workspace']['max_retries'] = self.config['task_strategy']['max_retries']
            self.config['workspace']['skip_threshold'] = self.config['task_strategy']['failure_skip_threshold']
            # 一次性迁移旧版显式深色默认值。用户之后选择的主题保留不动；
            # auto 通过系统偏好解析，避免首次升级时锁定在深色。
            migrations = self.config.get('migrations')
            if (not isinstance(migrations, dict) or not migrations.get('r10_theme_auto')):
                appearance = self.config.get('appearance')
                if not isinstance(appearance, dict):
                    appearance = self.config['appearance'] = copy.deepcopy(DEFAULT_CONFIG['appearance'])
                old_appearance = raw.get('appearance')
                if isinstance(old_appearance, dict) and old_appearance.get('theme') == 'dark':
                    appearance['theme'] = 'auto'
                self.config['migrations'] = dict(migrations if isinstance(migrations, dict) else {}, r10_theme_auto=True)
                try:
                    self.save_config()
                except Exception:
                    pass
            # 一次性迁移：旧版默认值（并发 1、重试 5）升级为无人值守新默认（全队列并发 5、重试 3）。
            migrations = self.config.get('migrations')
            if not isinstance(migrations, dict) or not migrations.get('r6_unattended_defaults'):
                strategy = self.config['task_strategy']
                upgraded = False
                if strategy.get('max_concurrency') == 1:
                    strategy['max_concurrency'] = DEFAULT_CONFIG['task_strategy']['max_concurrency']
                    upgraded = True
                if strategy.get('max_retries') == 5:
                    strategy['max_retries'] = DEFAULT_CONFIG['task_strategy']['max_retries']
                    self.config['workspace']['max_retries'] = strategy['max_retries']
                    upgraded = True
                self.config['migrations'] = dict(migrations or {}, r6_unattended_defaults=True)
                if upgraded:
                    try:
                        self.save_config()
                    except Exception:
                        pass
            # 一次性迁移：统一模型 ID 的持久化格式，并合并池中重复条目。
            # 标志位随配置一同落盘；写入失败时保留内存结果，下次启动会安全重试。
            migrations = self.config.get('migrations')
            if not isinstance(migrations, dict) or not migrations.get('r12_model_id_cleanup'):
                _normalize_config_model_ids(self.config)
                self.config['migrations'] = dict(migrations or {}, r12_model_id_cleanup=True)
                try:
                    # 即使模型值没有变化也要持久化标志，确保迁移只执行一次。
                    self.save_config()
                except Exception:
                    pass
            # r13（v3.8.3）：旧 10 套主题收敛为 dark/light，旧配色转 appearance.accent。
            # 必须从 raw 读旧 id：上方已把非 auto/light/dark 的值强制改为 auto，
            # 读 self.config 会丢失旧主题 id，迁移就无法命中。
            migrations = self.config.get('migrations')
            if not isinstance(migrations, dict) or not migrations.get('r13_theme_pair'):
                appearance = self.config.get('appearance')
                if not isinstance(appearance, dict):
                    appearance = self.config['appearance'] = copy.deepcopy(DEFAULT_CONFIG['appearance'])
                old_appearance = raw.get('appearance')
                old_theme = str(old_appearance.get('theme', '') if isinstance(old_appearance, dict) else '').strip().lower()
                pair = LEGACY_THEME_PAIR.get(old_theme)
                if pair is not None:
                    appearance['theme'], legacy_accent = pair
                    if not str(appearance.get('accent') or '').strip():
                        appearance['accent'] = legacy_accent
                self.config['migrations'] = dict(migrations or {}, r13_theme_pair=True)
                try:
                    self.save_config()
                except Exception:
                    pass  # 迁移失败保留内存结果，下次启动安全重试
            # 历史记录迁移：config.json 大数组 → SQLite 历史库（终结写放大）。
            migrations = self.config.get('migrations')
            if not isinstance(migrations, dict) or not migrations.get('history_to_sqlite'):
                stored = self.config.get('history')
                if isinstance(stored, list) and stored:
                    try:
                        store = self.history_store()
                        imported = store.upsert_many(stored)
                        if (store.persistence_available
                                and (imported >= len(stored) or store.count() >= len(stored))):
                            self.config['migrations'] = dict(self.config.get('migrations') or {}, history_to_sqlite=True)
                            self.config['history'] = []
                            try:
                                self.save_config()
                            except Exception:
                                pass
                    except Exception:
                        pass  # 迁移失败保持原状，下次启动重试
                else:
                    self.config['migrations'] = dict(migrations or {}, history_to_sqlite=True)
            # Only migrate real Stage 1 bindings; synthetic demo entries never become production references.
            for name, images in raw.get('matching_order', {}).items():
                if all(not p.startswith('demo:') for p in images) and self.config['paths']['prompts']:
                    key = str((Path(self.config['paths']['prompts']) / name).resolve())
                    self.config['match_overrides'].setdefault(key, images)
        except FileNotFoundError:
            # 首次启动：配置文件尚未生成，静默使用默认值。
            self.config = copy.deepcopy(DEFAULT_CONFIG)
            self.config['migrations'] = {'r10_theme_auto': True}
        except (OSError, ValueError, json.JSONDecodeError) as error:
            # 配置损坏：回退默认值前先备份原件，并把原因留给界面提示（不静默覆盖用户数据）。
            self.config = copy.deepcopy(DEFAULT_CONFIG)
            self.config['migrations'] = {'r10_theme_auto': True}
            self.load_error = f'配置文件无法读取（{error}），已回退默认设置'
            try:
                if self.path.is_file():
                    backup = self.path.with_name(self.path.name + '.corrupt-' + time.strftime('%Y%m%d-%H%M%S'))
                    shutil.copy2(self.path, backup)
                    self.load_error += f'；原文件已备份为 {backup.name}'
            except OSError:
                pass
        changed = ensure_builtin_relay(self.config)
        if not self.load_error and (changed or locals().get('relay_changed', False)):
            try:
                self.save_config()
            except OSError:
                pass
        return copy.deepcopy(self.config)

    def save_config(self, config: dict[str, Any] | None = None) -> None:
        if config is not None:
            self.config = _deep_merge(DEFAULT_CONFIG, config)
        for key, alias in DIRECTORY_ALIASES:
            self.config[alias] = self.config['paths'].get(key, '')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix='.config-', suffix='.tmp', dir=self.path.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(self.config, stream, ensure_ascii=False, indent=2)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if Path(temporary).exists():
                Path(temporary).unlink()

    def update(self, path: Iterable[str], value: Any, *, save: bool = True) -> bool:
        keys = tuple(path)
        if not keys:
            raise ValueError("configuration path cannot be empty")
        target: dict[str, Any] = self.config
        for key in keys[:-1]:
            child = target.get(key)
            if not isinstance(child, dict):
                child = {}
                target[key] = child
            target = child
        target[keys[-1]] = value
        if keys == ('api', 'api_key'):
            set_builtin_api_key(self.config, value)
        for key, alias in DIRECTORY_ALIASES:
            if keys == ('paths', key):
                self.config[alias] = value
            elif keys == (alias,):
                self.config['paths'][key] = value
        if keys in {('task_strategy', 'naming_rule'), ('download_settings', 'naming_rule')}:
            self.config['task_strategy']['naming_rule'] = value
            self.config['download_settings']['naming_rule'] = value
        for workspace_key, strategy_key in [('max_retries', 'max_retries'), ('skip_threshold', 'failure_skip_threshold')]:
            if keys in {('workspace', workspace_key), ('task_strategy', strategy_key)}:
                self.config['workspace'][workspace_key] = value
                self.config['task_strategy'][strategy_key] = value
        generation_keys = ('model', 'aspect_ratio', 'resolution', 'duration', 'poll_interval')
        if len(keys) == 2 and keys[0] == 'defaults' and keys[1] in generation_keys:
            self.config['workspace'][keys[1]] = value
            self.config['defaults'][keys[1]] = value
        if save:
            try:
                self.save_config()
            except OSError as error:
                # GUI callers report disk errors without letting a Qt slot exception abort the process.
                if self.error_callback:
                    self.error_callback(f'配置保存失败，修改暂存于内存：{error}', 'error')
                    return False
                else:
                    raise
        return True

    # —— 历史记录（SQLite 历史库；写放大治理） ——
    def history_store(self) -> HistoryStore:
        """懒加载历史记录库，路径与 config.json 同目录。"""
        if self._history_store is None:
            self._history_store = HistoryStore(self.path.with_name('history.sqlite3'))
        return self._history_store

    def history_records(self, limit=None):
        return self.history_store().records(limit)

    def history_upsert(self, record):
        return self.history_store().upsert(record)

    def ecommerce_store(self) -> EcommerceImageStore:
        """电商图独立表与历史表共用 config.json 旁的数据库。"""
        if self._ecommerce_store is None:
            self._ecommerce_store = EcommerceImageStore(self.path.with_name('history.sqlite3'))
        return self._ecommerce_store
