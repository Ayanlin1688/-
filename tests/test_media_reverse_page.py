"""Unit tests for MediaReversePage._split_result prompt-marker detection."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ui.pages.media_reverse_page import MediaReversePage


class SplitResultTests(unittest.TestCase):
    def test_chinese_marker_splits_analysis_and_prompt(self):
        text = "主体：产品。环境：桌面。\n\n生成提示词：A product on a table."
        analysis, prompt = MediaReversePage._split_result(text)
        self.assertEqual(analysis, "主体：产品。环境：桌面。")
        self.assertTrue(prompt.startswith("生成提示词"))

    def test_markdown_heading_before_marker_is_absorbed(self):
        text = "分析内容在这里。\n\n### Image Generation Prompt\nA cinematic shot."
        analysis, prompt = MediaReversePage._split_result(text)
        self.assertEqual(analysis, "分析内容在这里。")
        self.assertTrue(prompt.startswith("### Image Generation Prompt"))

    def test_video_generation_prompt_marker_case_insensitive(self):
        text = "Shot analysis text.\n\nvideo generation prompt: dolly in on product."
        analysis, prompt = MediaReversePage._split_result(text)
        self.assertEqual(analysis, "Shot analysis text.")
        self.assertTrue(prompt.lower().startswith("video generation prompt"))

    def test_plain_prompt_colon_marker(self):
        text = "Analysis body here.\n\nPrompt: cinematic lighting, slow pan."
        analysis, prompt = MediaReversePage._split_result(text)
        self.assertEqual(analysis, "Analysis body here.")
        self.assertTrue(prompt.startswith("Prompt:"))

    def test_chinese_fullwidth_colon_prompt_marker(self):
        text = "分析正文。\n\nPrompt：中文冒号变体。"
        analysis, prompt = MediaReversePage._split_result(text)
        self.assertEqual(analysis, "分析正文。")
        self.assertTrue(prompt.startswith("Prompt："))

    def test_no_marker_returns_full_text_as_analysis(self):
        text = "No marker present in this analysis text at all."
        analysis, prompt = MediaReversePage._split_result(text)
        self.assertEqual(analysis, text)
        self.assertEqual(prompt, "")

    def test_marker_as_first_token_keeps_empty_analysis_behavior(self):
        text = "生成提示词：Only a prompt, no leading analysis."
        analysis, prompt = MediaReversePage._split_result(text)
        self.assertEqual(analysis, text)
        self.assertEqual(prompt, "")

    def test_marker_word_inside_analysis_sentence_still_splits(self):
        text = (
            "画面展示了产品细节与纹理，光影柔和。\n"
            "下面生成提示词部分将给出完整描述。\n\n"
            "生成提示词：Macro shot of fabric texture, soft studio light."
        )
        analysis, prompt = MediaReversePage._split_result(text)
        self.assertIn("画面展示了产品细节", analysis)
        self.assertTrue(prompt.startswith("生成提示词"))


class AutoSkillTests(unittest.TestCase):
    """反推页不再展示技能下拉：内置 visual-analysis 始终自动调用。"""

    @staticmethod
    def _stub(with_skill=True):
        import tempfile
        from pathlib import Path
        from core.skill_registry import Skill, SkillRegistry

        class Stub:
            pass

        stub = Stub()
        stub.skill_registry = SkillRegistry(Path(tempfile.mkdtemp()) / 'skills.json')
        if with_skill:
            stub.skill_registry.add(Skill(
                id='visual-analysis', name='visual-analysis',
                instructions='视觉拆解自动指令', enabled=True))
        return stub

    def test_visual_analysis_is_auto_applied_without_selector(self):
        stub = self._stub()
        self.assertFalse(hasattr(stub, 'skill_combo'))
        self.assertEqual(
            MediaReversePage._skill_instructions_for_worker(stub), '视觉拆解自动指令')

    def test_disabled_or_missing_skill_injects_nothing(self):
        stub = self._stub()
        stub.skill_registry.set_enabled('visual-analysis', False)
        self.assertEqual(MediaReversePage._skill_instructions_for_worker(stub), '')
        self.assertEqual(
            MediaReversePage._skill_instructions_for_worker(self._stub(with_skill=False)), '')


if __name__ == "__main__":
    unittest.main()
