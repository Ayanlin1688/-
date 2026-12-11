"""Tests for core.replica_strategy.decide_shot_strategy."""
import unittest

from core.replica_strategy import decide_shot_strategy


class ReplicaStrategyTests(unittest.TestCase):
    def test_end_card_uses_local_composite(self):
        result = decide_shot_strategy({}, is_end_card=True)
        self.assertEqual(result['strategy'], 'local-composite')
        self.assertEqual(result['channels'], [])
        self.assertEqual(result['required'], [])

    def test_product_unchanged_reuses_media_cut(self):
        result = decide_shot_strategy({}, product_changed=False, is_end_card=False)
        self.assertEqual(result['strategy'], 'reuse-media-cut')
        self.assertEqual(result['channels'], [])
        self.assertEqual(result['required'], [])

    def test_static_shot_uses_first_frame_only(self):
        result = decide_shot_strategy({}, is_static=True, is_end_card=False)
        self.assertEqual(result['strategy'], 'first-frame-only')

    def test_video_reference_uses_cut_then_videos(self):
        result = decide_shot_strategy({}, video_reference=True, is_end_card=False)
        self.assertEqual(result['strategy'], 'cut-then-videos')
        self.assertEqual(result['channels'], ['videos', 'images'])
        self.assertEqual(result['required'], [])

    def test_default_falls_back_to_cut_then_frames(self):
        shot = {'firstFrame': 'f1.jpg', 'lastFrame': 'f2.jpg'}
        result = decide_shot_strategy(shot, video_reference=False, is_end_card=False)
        self.assertEqual(result['strategy'], 'cut-then-frames')
        self.assertEqual(result['required'], ['firstFrame', 'lastFrame'])

    def test_cut_then_frames_missing_first_frame_raises(self):
        shot = {'lastFrame': 'f2.jpg'}
        with self.assertRaises(ValueError) as ctx:
            decide_shot_strategy(shot, video_reference=False, is_end_card=False)
        self.assertEqual(str(ctx.exception), 'FIRST_LAST_FRAME_REQUIRED')

    def test_cut_then_frames_missing_last_frame_raises(self):
        shot = {'firstFrame': 'f1.jpg'}
        with self.assertRaises(ValueError) as ctx:
            decide_shot_strategy(shot, video_reference=False, is_end_card=False)
        self.assertEqual(str(ctx.exception), 'FIRST_LAST_FRAME_REQUIRED')

    def test_cut_then_frames_missing_both_frames_raises(self):
        with self.assertRaises(ValueError) as ctx:
            decide_shot_strategy({}, video_reference=False, is_end_card=False)
        self.assertEqual(str(ctx.exception), 'FIRST_LAST_FRAME_REQUIRED')

    def test_priority_end_card_overrides_other_flags(self):
        shot = {}
        result = decide_shot_strategy(shot, product_changed=False, video_reference=False,
                                      is_end_card=True, is_static=True)
        self.assertEqual(result['strategy'], 'local-composite')

    def test_priority_product_unchanged_overrides_static_and_video(self):
        result = decide_shot_strategy({}, product_changed=False, video_reference=True,
                                      is_static=True, is_end_card=False)
        self.assertEqual(result['strategy'], 'reuse-media-cut')

    def test_end_card_default_avoids_automatic_paid_generation(self):
        # Compatibility default: callers must opt out explicitly to pay.
        self.assertEqual(decide_shot_strategy({})['strategy'], 'local-composite')


if __name__ == '__main__':
    unittest.main()
