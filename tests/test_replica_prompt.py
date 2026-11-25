import unittest

from core.replica_prompt import compose_prompt, validate_prompt
from core.video_prompt_limits import prompt_limit_for


class ReplicaPromptTests(unittest.TestCase):
    def test_prompt_validation_uses_shared_unicode_limits_without_truncation(self):
        for model in ('MiniMax-H3', 'video-v2', 'video-v3', 'muse', 'wan-3.0'):
            limit = prompt_limit_for(model)
            for count in (limit - 1, limit):
                with self.subTest(model=model, count=count):
                    prompt = '中😀\n' * (count // 3) + '字' * (count % 3)
                    self.assertEqual(len(prompt), count)
                    self.assertEqual(validate_prompt(prompt, model), prompt)
            with self.assertRaisesRegex(ValueError, str(limit)):
                validate_prompt('字' * (limit + 1), model)

    def test_composition_preserves_user_text_and_ordered_product_roles(self):
        prompt = '  保持手部动作\n替换为我的商品😀  '
        result = compose_prompt(prompt, 3, 'MiniMax-H3')
        self.assertTrue(result.startswith(prompt + '\n\n'))
        for index in (1, 2, 3):
            self.assertIn(f'@图片{index} 为待替换的商品参考', result)
        self.assertLess(result.index('@图片1'), result.index('@图片2'))
        self.assertLess(result.index('@图片2'), result.index('@图片3'))
        self.assertIn('@视频1 为动作、镜头与节奏参考', result)

    def test_final_composed_prompt_stays_within_model_limit(self):
        for model in ('MiniMax-H3', 'video-v3'):
            limit = prompt_limit_for(model)
            overhead = len(compose_prompt('字', 6, model)) - 1
            prompt = '中' * (limit - overhead)
            self.assertEqual(len(compose_prompt(prompt, 6, model)), limit)
            with self.assertRaisesRegex(ValueError, '加入参考素材说明后'):
                compose_prompt(prompt + '😀', 6, model)

    def test_missing_prompt_and_invalid_product_count_are_chinese_errors(self):
        for prompt in (None, '', '\n  '):
            with self.subTest(prompt=prompt):
                with self.assertRaisesRegex(ValueError, '复刻要求不能为空'):
                    compose_prompt(prompt, 1, 'video-v3')
        for count in (0, 7, True, '1'):
            with self.subTest(count=count):
                with self.assertRaisesRegex(ValueError, '1–6 张商品图'):
                    compose_prompt('替换商品', count, 'video-v3')


if __name__ == '__main__':
    unittest.main()
