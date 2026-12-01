"""Skill registry: persisted, bounded skill definitions for prompt assembly.

A "skill" here is a small named instruction fragment (optionally imported
from a ``SKILL.md`` document) that can be enabled or disabled and, when
enabled, concatenated into the user-facing prompt via
:meth:`SkillRegistry.enabled_instructions`.

Persistence follows the same atomic-write convention used elsewhere in this
project (see ``core.config_manager.ConfigManager.save_config``): write to a
temporary file in the target directory, flush + fsync, then ``os.replace``
onto the final path. Corrupted or unreadable registry files degrade
gracefully to an empty registry instead of raising.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

MAX_NAME_LENGTH = 80
MAX_DESCRIPTION_LENGTH = 400
MAX_INSTRUCTIONS_LENGTH = 16000
MAX_SKILLS = 50
DEFAULT_ENABLED_LIMIT = 4

_REGISTRY_FILE_NAME = "skills.json"
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.DOTALL)
_HEADING_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
_SLUG_RE = re.compile(r"[^a-zA-Z0-9_\-]+")


class SkillRegistryError(Exception):
    """Base error for skill registry operations."""


class SkillLimitExceededError(SkillRegistryError):
    """Raised when adding a new skill would exceed the configured maximum."""


def _truncate(text: Any, limit: int) -> str:
    text = "" if text is None else str(text)
    return text[:limit] if len(text) > limit else text


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def _slugify(value: str, fallback: str = "skill") -> str:
    slug = _SLUG_RE.sub("-", (value or "").strip().lower()).strip("-")
    return slug or fallback


@dataclass
class Skill:
    """A single persisted skill record."""

    id: str
    name: str = ""
    description: str = ""
    enabled: bool = True
    instructions: str = ""
    updated_at: str = field(default_factory=_now_iso)

    def __post_init__(self) -> None:
        self.id = str(self.id).strip()
        if not self.id:
            raise ValueError("skill id cannot be empty")
        self.name = _truncate(self.name, MAX_NAME_LENGTH)
        self.description = _truncate(self.description, MAX_DESCRIPTION_LENGTH)
        self.instructions = _truncate(self.instructions, MAX_INSTRUCTIONS_LENGTH)
        self.enabled = bool(self.enabled)
        self.updated_at = str(self.updated_at) or _now_iso()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "enabled": self.enabled,
            "instructions": self.instructions,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Skill":
        if not isinstance(data, dict):
            raise ValueError("skill record must be a dict")
        skill_id = data.get("id")
        if not skill_id or not str(skill_id).strip():
            raise ValueError("skill record missing id")
        return cls(
            id=str(skill_id),
            name=data.get("name", ""),
            description=data.get("description", ""),
            enabled=bool(data.get("enabled", True)),
            instructions=data.get("instructions", ""),
            updated_at=str(data.get("updated_at") or _now_iso()),
        )


def parse_skill_md(text: str, default_id: str | None = None) -> dict[str, Any]:
    """Parse a ``SKILL.md`` document into a skill record dict.

    Supports an optional ``---`` delimited frontmatter block with simple
    ``key: value`` lines (``id``, ``name``, ``description``). The remainder
    of the document becomes ``instructions``. Without frontmatter, the whole
    document is used as instructions and the first markdown heading (if any)
    supplies the name.
    """
    text = text or ""
    match = _FRONTMATTER_RE.match(text)
    meta: dict[str, str] = {}
    body = text
    if match:
        header, body = match.group(1), match.group(2)
        for line in header.splitlines():
            line = line.strip()
            if not line or ":" not in line:
                continue
            key, _, value = line.partition(":")
            meta[key.strip().lower()] = value.strip().strip('"').strip("'")
    body = body.strip()
    name = meta.get("name", "")
    if not name:
        heading = _HEADING_RE.search(body)
        if heading:
            name = heading.group(1).strip()
    raw_id = meta.get("id") or default_id or name or "skill"
    skill_id = _slugify(raw_id)
    return {
        "id": skill_id,
        "name": name or skill_id,
        "description": meta.get("description", ""),
        "instructions": body,
    }


def default_skill_registry_path() -> Path:
    """Default persistence path: alongside the application config file."""
    try:
        from .config_manager import default_config_path

        return default_config_path().parent / _REGISTRY_FILE_NAME
    except Exception:
        base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "Yanlin" / _REGISTRY_FILE_NAME


class SkillRegistry:
    """Owns a persisted, bounded collection of :class:`Skill` records."""

    def __init__(self, path: str | Path | None = None, max_skills: int = MAX_SKILLS) -> None:
        self.path = Path(path) if path is not None else default_skill_registry_path()
        self.max_skills = max_skills
        self.skills: dict[str, Skill] = {}
        self.load_error: str = ""
        self.load()

    # -- persistence ------------------------------------------------------
    def load(self) -> None:
        self.load_error = ""
        self.skills = {}
        if not self.path.exists():
            return
        try:
            raw_text = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            self.load_error = f"读取技能注册表失败: {exc}"
            return
        try:
            raw: Any = json.loads(raw_text) if raw_text.strip() else []
        except (json.JSONDecodeError, ValueError) as exc:
            self.load_error = f"技能注册表文件损坏，已忽略: {exc}"
            return
        records: Iterable[Any]
        if isinstance(raw, dict):
            records = raw.get("skills", [])
        elif isinstance(raw, list):
            records = raw
        else:
            self.load_error = "技能注册表文件格式无效，已忽略"
            return
        loaded: dict[str, Skill] = {}
        corrupt_count = 0
        for record in records:
            try:
                skill = Skill.from_dict(record)
            except (ValueError, TypeError):
                corrupt_count += 1
                continue
            if len(loaded) >= self.max_skills:
                break
            loaded[skill.id] = skill
        if corrupt_count:
            self.load_error = f"忽略了 {corrupt_count} 条损坏的技能记录"
        self.skills = loaded

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"skills": [skill.to_dict() for skill in self.skills.values()]}
        fd, temporary = tempfile.mkstemp(prefix=".skills-", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if Path(temporary).exists():
                Path(temporary).unlink()

    # -- CRUD ---------------------------------------------------------------
    def list_skills(self) -> list[Skill]:
        """Return skills in insertion order (deterministic for prompt assembly)."""
        return list(self.skills.values())

    def get(self, skill_id: str) -> Skill | None:
        return self.skills.get(skill_id)

    def add(self, skill: Skill, *, save: bool = True) -> Skill:
        if skill.id not in self.skills and len(self.skills) >= self.max_skills:
            raise SkillLimitExceededError(f"已达到技能数量上限（{self.max_skills}），无法新增")
        skill.updated_at = _now_iso()
        self.skills[skill.id] = skill
        if save:
            self.save()
        return skill

    def upsert(self, **fields: Any) -> Skill:
        skill_id = str(fields.get("id") or "").strip()
        if not skill_id:
            raise ValueError("skill id cannot be empty")
        existing = self.skills.get(skill_id)
        if existing is not None:
            data = existing.to_dict()
            data.update({key: value for key, value in fields.items() if value is not None})
            skill = Skill.from_dict(data)
        else:
            skill = Skill.from_dict({**fields, "id": skill_id})
        return self.add(skill)

    def remove(self, skill_id: str, *, save: bool = True) -> bool:
        removed = self.skills.pop(skill_id, None) is not None
        if removed and save:
            self.save()
        return removed

    def set_enabled(self, skill_id: str, enabled: bool, *, save: bool = True) -> Skill:
        skill = self.skills.get(skill_id)
        if skill is None:
            raise KeyError(skill_id)
        skill.enabled = bool(enabled)
        skill.updated_at = _now_iso()
        if save:
            self.save()
        return skill

    # -- SKILL.md import ------------------------------------------------------
    def import_skill_md(
        self,
        text: str,
        *,
        skill_id: str | None = None,
        enabled: bool = True,
        save: bool = True,
    ) -> Skill:
        record = parse_skill_md(text, default_id=skill_id)
        if skill_id:
            record["id"] = _slugify(skill_id)
        record["enabled"] = enabled
        skill = Skill.from_dict(record)
        return self.add(skill, save=save)

    def import_skill_md_file(
        self,
        path: str | Path,
        *,
        skill_id: str | None = None,
        enabled: bool = True,
        save: bool = True,
    ) -> Skill:
        file_path = Path(path)
        text = file_path.read_text(encoding="utf-8")
        derived_id = skill_id or file_path.parent.name or file_path.stem
        return self.import_skill_md(text, skill_id=derived_id, enabled=enabled, save=save)

    # -- prompt assembly ----------------------------------------------------
    def enabled_instructions(self, max_skills: int = DEFAULT_ENABLED_LIMIT) -> str:
        """Concatenate up to ``max_skills`` enabled skills' instructions."""
        enabled = [skill for skill in self.list_skills() if skill.enabled]
        selected = enabled[: max(0, max_skills)]
        if not selected:
            return ""
        parts = []
        for skill in selected:
            header = skill.name or skill.id
            parts.append(f"## {header}\n{skill.instructions}".rstrip())
        return "\n\n".join(parts)