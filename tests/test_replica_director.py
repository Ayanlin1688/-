import unittest
from unittest import mock

from core.replica_director import (compile_prompt, plan_shots, probe_duration,
                                   submission_fingerprint)


class ReplicaDirectorTests(unittest.TestCase):
    def test_plan_shots_covers_duration_without_gaps(self):
        for total in (4, 5, 10, 22, 30):
            with self.subTest(total=total):
                shots = plan_shots(total, max_seconds=5, min_seconds=2)
                self.assertGreaterEqual(len(shots), 1)
                self.assertAlmostEqual(sum(item['duration'] for item in shots), total, places=2)
                self.assertEqual(shots[0]['start'], 0)
                for previous, current in zip(shots, shots[1:]):
                    self.assertAlmostEqual(previous['start'] + previous['duration'],
                                           current['start'], places=3)

    def test_plan_shots_merges_tiny_tail_and_rejects_invalid(self):
        self.assertEqual(len(plan_shots(2.5, max_seconds=5, min_seconds=2)), 1)
        for value in (0, -1, None, 'x'):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, '时长无效'):
                    plan_shots(value)

    def test_compile_prompt_keeps_user_text_and_reference_order(self):
        text = compile_prompt('保持动作，替换商品', 3, 'video-v3',
                              shot=dict(index=2, start=4.5, duration=5), shot_count=5)
        self.assertTrue(text.startswith('保持动作，替换商品'))
        self.assertIn('@图片1 为商品参考', text)
        self.assertIn('@图片2 为商品参考', text)
        self.assertIn('@图片3 为商品参考', text)
        self.assertIn('@视频1 为动作、镜头、节奏与声音参考', text)
        self.assertIn('第 2/5 段', text)
        self.assertIn('禁止原商品再次出现', text)
        self.assertLess(text.index('@图片1'), text.index('@图片2'))

    def test_compile_prompt_respects_model_limit(self):
        with self.assertRaisesRegex(ValueError, '提示词'):
            compile_prompt('字' * 20001, 1, 'video-v3')
        self.assertLessEqual(len(compile_prompt('字' * 100, 1, 'video-v3')), 20000)

    def test_compile_prompt_includes_skill_text_in_full_and_short_blocks(self):
        skill = '只替换商品时保留品牌标识。'
        full = compile_prompt('保持动作，替换商品', 2, 'video-v3', skill_text=skill)
        self.assertIn('【复刻执行约束】', full)
        self.assertTrue(full.endswith(skill))
        short = compile_prompt('字' * 6880, 1, 'MiniMax-H3', skill_text=skill)
        self.assertIn('【复刻约束】', short)
        self.assertNotIn('【复刻执行约束】', short)
        self.assertTrue(short.endswith(skill))
        self.assertLessEqual(len(short), 7000)

    def test_compile_prompt_skill_text_overflow_uses_skill_error_message(self):
        with self.assertRaisesRegex(ValueError, '加入技能指令后，MiniMax-H3 提示词不能超过7000字'):
            compile_prompt('字' * 6900, 1, 'MiniMax-H3', skill_text='技' * 200)

    def test_fingerprint_is_stable_and_shot_sensitive(self):
        left = submission_fingerprint('p1', 'video-v3', 'prompt', ['a'], 'v', 1)
        right = submission_fingerprint('p1', 'video-v3', 'prompt', ['a'], 'v', 1)
        other = submission_fingerprint('p1', 'video-v3', 'prompt', ['a'], 'v', 2)
        self.assertEqual(left, right)
        self.assertNotEqual(left, other)
        self.assertEqual(len(left), 64)

    def test_probe_duration_uses_ffprobe_result(self):
        result = mock.Mock(stdout='12.5\n', returncode=0)
        with mock.patch('core.replica_director._ffprobe_binary', return_value='ffprobe'), \
                mock.patch('core.replica_director.Path.is_file', return_value=True), \
                mock.patch('core.replica_director.subprocess.run', return_value=result):
            self.assertEqual(probe_duration('reference.mp4'), 12.5)

    def test_probe_duration_returns_zero_without_local_media(self):
        with mock.patch('core.replica_director.Path.is_file', return_value=False):
            self.assertEqual(probe_duration('missing.mp4'), 0.0)


if __name__ == '__main__':
    unittest.main()
