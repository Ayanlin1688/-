"""Tests for core.replica_shot_flags.infer_shot_flags."""
import unittest

from core.replica_shot_flags import infer_shot_flags


class TestInferShotFlags(unittest.TestCase):
    def test_product_changed_true_when_images_present(self):
        result = infer_shot_flags({"index": 0}, product_image_count=1)
        self.assertTrue(result["product_changed"])

    def test_product_changed_false_when_no_images(self):
        result = infer_shot_flags({"index": 0}, product_image_count=0)
        self.assertFalse(result["product_changed"])

    def test_is_static_true_when_hashes_match(self):
        result = infer_shot_flags({"index": 0}, frame_hash_before="abc", frame_hash_after="abc")
        self.assertTrue(result["is_static"])

    def test_is_static_false_when_hashes_differ(self):
        result = infer_shot_flags({"index": 0}, frame_hash_before="abc", frame_hash_after="def")
        self.assertFalse(result["is_static"])

    def test_is_static_false_when_hashes_missing(self):
        result = infer_shot_flags({"index": 0}, frame_hash_before=None, frame_hash_after=None)
        self.assertFalse(result["is_static"])
        result = infer_shot_flags({"index": 0}, frame_hash_before="abc", frame_hash_after=None)
        self.assertFalse(result["is_static"])

    def test_is_end_card_true_when_last_and_short(self):
        result = infer_shot_flags({"index": 0}, is_last=True, duration=2.0)
        self.assertTrue(result["is_end_card"])
        result = infer_shot_flags({"index": 0}, is_last=True, duration=1.0)
        self.assertTrue(result["is_end_card"])

    def test_is_end_card_false_when_not_last(self):
        result = infer_shot_flags({"index": 0}, is_last=False, duration=1.0)
        self.assertFalse(result["is_end_card"])

    def test_is_end_card_false_when_duration_exceeds_limit(self):
        result = infer_shot_flags({"index": 0}, is_last=True, duration=2.1)
        self.assertFalse(result["is_end_card"])

    def test_index_passthrough(self):
        result = infer_shot_flags({"index": 7})
        self.assertEqual(result["index"], 7)
        result = infer_shot_flags({})
        self.assertEqual(result["index"], 0)


if __name__ == "__main__":
    unittest.main()
