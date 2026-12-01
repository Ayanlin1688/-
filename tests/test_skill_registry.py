"""Tests for :mod:`core.skill_registry`.

Covers: SKILL.md import, disabling a skill, the max-skills upper limit,
field truncation, and graceful handling of corrupted persisted data.
"""

import json
import tempfile
import unittest
from pathlib import Path

from core.skill_registry import (
    MAX_DESCRIPTION_LENGTH,
    MAX_INSTRUCTIONS_LENGTH,
    MAX_NAME_LENGTH,
    MAX_SKILLS,
    Skill,
    SkillLimitExceededError,
    SkillRegistry,
    parse_skill_md,
)


class SkillRegistryTests(unittest.TestCase):
    def _registry(self, directory: Path, max_skills: int = MAX_SKILLS) -> SkillRegistry:
        return SkillRegistry(Path(directory) / "skills.json", max_skills=max_skills)

    # -- import ------------------------------------------------------------
    def test_import_skill_md_with_frontmatter(self):
        text = (
            "---\n"
            "name: 排版助手\n"
            "description: 帮助排版文档\n"
            "---\n"
            "# 排版助手\n"
            "请遵循以下排版规则...\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            registry = self._registry(Path(directory))
            skill = registry.import_skill_md(text, skill_id="layout-helper")
            self.assertEqual(skill.id, "layout-helper")
            self.assertEqual(skill.name, "排版助手")
            self.assertEqual(skill.description, "帮助排版文档")
            self.assertIn("排版规则", skill.instructions)
            self.assertTrue(skill.enabled)
            reloaded = SkillRegistry(registry.path)
            self.assertIn("layout-helper", reloaded.skills)
            self.assertEqual(reloaded.skills["layout-helper"].name, "排版助手")

    def test_import_skill_md_without_frontmatter_uses_heading(self):
        text = "# 快速总结\n正文说明"
        with tempfile.TemporaryDirectory() as directory:
            registry = self._registry(Path(directory))
            skill = registry.import_skill_md(text, skill_id="summary")
            self.assertEqual(skill.name, "快速总结")
            self.assertEqual(skill.instructions, "# 快速总结\n正文说明")

    def test_parse_skill_md_generates_slug_id_when_missing(self):
        text = "---\nname: My Skill!!\n---\nBody"
        record = parse_skill_md(text)
        self.assertTrue(record["id"])
        self.assertNotIn(" ", record["id"])
        self.assertNotIn("!", record["id"])

    def test_import_skill_md_file(self):
        with tempfile.TemporaryDirectory() as directory:
            skill_md = Path(directory) / "demo-skill" / "SKILL.md"
            skill_md.parent.mkdir(parents=True, exist_ok=True)
            skill_md.write_text("---\nname: Demo\n---\nDo the demo thing.", encoding="utf-8")
            registry = self._registry(Path(directory))
            skill = registry.import_skill_md_file(skill_md)
            self.assertEqual(skill.id, "demo-skill")
            self.assertEqual(skill.name, "Demo")

    # -- disable -------------------------------------------------------------
    def test_disable_excludes_from_enabled_instructions(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = self._registry(Path(directory))
            registry.upsert(id="a", name="A", instructions="instA")
            registry.upsert(id="b", name="B", instructions="instB")
            registry.set_enabled("a", False)
            combined = registry.enabled_instructions(max_skills=4)
            self.assertNotIn("instA", combined)
            self.assertIn("instB", combined)
            self.assertFalse(registry.get("a").enabled)

    # -- upper limit ---------------------------------------------------------
    def test_enabled_instructions_respects_max_skills(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = self._registry(Path(directory))
            for index in range(6):
                registry.upsert(id=f"s{index}", name=f"S{index}", instructions=f"inst{index}")
            combined = registry.enabled_instructions(max_skills=4)
            for index in range(4):
                self.assertIn(f"inst{index}", combined)
            for index in range(4, 6):
                self.assertNotIn(f"inst{index}", combined)

    def test_upper_limit_raises(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = self._registry(Path(directory), max_skills=3)
            registry.upsert(id="s1", name="S1", instructions="i1")
            registry.upsert(id="s2", name="S2", instructions="i2")
            registry.upsert(id="s3", name="S3", instructions="i3")
            with self.assertRaises(SkillLimitExceededError):
                registry.upsert(id="s4", name="S4", instructions="i4")
            self.assertEqual(len(registry.skills), 3)

    def test_updating_existing_skill_does_not_count_against_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = self._registry(Path(directory), max_skills=1)
            registry.upsert(id="s1", name="S1", instructions="i1")
            updated = registry.upsert(id="s1", name="S1-renamed", instructions="i1-new")
            self.assertEqual(updated.name, "S1-renamed")
            self.assertEqual(len(registry.skills), 1)

    def test_default_registry_respects_fifty_skill_cap(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = self._registry(Path(directory))
            self.assertEqual(registry.max_skills, 50)

    # -- truncation ------------------------------------------------------
    def test_field_truncation(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = self._registry(Path(directory))
            long_name = "n" * 500
            long_description = "d" * 1000
            long_instructions = "i" * 20000
            skill = registry.upsert(
                id="long",
                name=long_name,
                description=long_description,
                instructions=long_instructions,
            )
            self.assertEqual(len(skill.name), MAX_NAME_LENGTH)
            self.assertEqual(len(skill.description), MAX_DESCRIPTION_LENGTH)
            self.assertEqual(len(skill.instructions), MAX_INSTRUCTIONS_LENGTH)

    def test_skill_dataclass_rejects_empty_id(self):
        with self.assertRaises(ValueError):
            Skill(id="   ")

    # -- corruption ------------------------------------------------------
    def test_corrupted_json_file_is_ignored_gracefully(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "skills.json"
            path.write_text("{not valid json", encoding="utf-8")
            registry = SkillRegistry(path)
            self.assertEqual(registry.skills, {})
            self.assertTrue(registry.load_error)
            registry.upsert(id="ok", name="OK", instructions="fine")
            self.assertIn("ok", registry.skills)

    def test_corrupted_individual_record_is_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "skills.json"
            payload = {
                "skills": [
                    {"id": "good", "name": "Good", "instructions": "ok"},
                    {"name": "missing id"},
                    "not-a-dict",
                ]
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            registry = SkillRegistry(path)
            self.assertIn("good", registry.skills)
            self.assertEqual(len(registry.skills), 1)
            self.assertTrue(registry.load_error)

    def test_persistence_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "skills.json"
            registry = SkillRegistry(path)
            registry.upsert(id="s1", name="S1", description="desc", instructions="inst")
            reloaded = SkillRegistry(path)
            self.assertEqual(reloaded.get("s1").name, "S1")
            self.assertEqual(reloaded.get("s1").instructions, "inst")


if __name__ == "__main__":
    unittest.main()