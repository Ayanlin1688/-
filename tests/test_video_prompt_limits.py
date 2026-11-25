import unittest

from core.video_prompt_limits import (
    DEFAULT_VIDEO_PROMPT_LIMIT,
    H3_PROMPT_LIMIT,
    prompt_limit_for,
)


class VideoPromptLimitTests(unittest.TestCase):
    def test_h3_family_uses_official_limit(self):
        self.assertEqual(H3_PROMPT_LIMIT, 7000)
        for model in ('MiniMax-H3', 'minimax-h3', ' MINIMAX-H3 ',
                      'MiniMax-H3-1080p', 'MiniMax-H3（按次计费）'):
            with self.subTest(model=model):
                self.assertEqual(prompt_limit_for(model), 7000)

    def test_verified_video_families_and_skus_use_relay_limit(self):
        self.assertEqual(DEFAULT_VIDEO_PROMPT_LIMIT, 20000)
        models = (
            'video-v1', 'video-v2', 'video-v3', 'video-v3-480p',
            'video-v3-flash-480p', 'video-v3-flash-720p',
            'video-v3-720P（按条计费）', 'video-v3-1080P（按条计费）',
            'video-v3-480P（按条计费）', 'video-v3-特价版',
            'video-v3（限时低价渠道）', 'muse', 'muse（按秒计费）',
            'wan-3.0', 'wan-3-480', 'grok-imagine-1.5-video',
            'seedance-2.5', 'seedance2.5', 'sd-2.5', 'sd2.5',
        )
        for model in models:
            with self.subTest(model=model):
                self.assertEqual(prompt_limit_for(model), 20000)

    def test_unverified_or_empty_model_uses_relay_limit(self):
        for model in ('future-video-model', 'MiniMax-H30', '', None):
            with self.subTest(model=model):
                self.assertEqual(prompt_limit_for(model), 20000)


if __name__ == '__main__':
    unittest.main()
