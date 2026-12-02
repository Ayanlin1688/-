"""Tests for core.replica_errors."""
import unittest

from core.replica_errors import REPLICA_ERRORS, DEFAULT_MESSAGE, message_for, normalize


class ReplicaErrorsTests(unittest.TestCase):
    def test_message_for_submission_unknown(self):
        self.assertEqual(message_for('SUBMISSION_UNKNOWN'), '提交结果待确认，请保留项目并核对任务')

    def test_message_for_remote_unknown(self):
        self.assertEqual(message_for('REMOTE_UNKNOWN'), '任务状态暂未确认，已保留任务编号，将继续查询')

    def test_message_for_receipt_mismatch(self):
        self.assertEqual(message_for('RECEIPT_MISMATCH'), '提交回执与远端不一致，请人工核对')

    def test_message_for_reference_unresolved(self):
        self.assertEqual(message_for('REFERENCE_UNRESOLVED'), '参考素材无法解析，请更换文件')

    def test_message_for_reference_visual_unproven(self):
        self.assertEqual(message_for('REFERENCE_VISUAL_UNPROVEN'), '参考画面未通过核对')

    def test_message_for_delivery_visual_unproven(self):
        self.assertEqual(message_for('DELIVERY_VISUAL_UNPROVEN'), '成片画面未通过核对，已保留分段')

    def test_message_for_audio_missing(self):
        self.assertEqual(message_for('AUDIO_MISSING'), '成片缺少音频，已保留分段')

    def test_message_for_unknown_code_returns_default(self):
        self.assertEqual(message_for('SOME_UNKNOWN_CODE'), DEFAULT_MESSAGE)

    def test_all_seven_codes_present(self):
        self.assertEqual(len(REPLICA_ERRORS), 7)

    def test_normalize_plain_code_string(self):
        for code, msg in REPLICA_ERRORS.items():
            self.assertEqual(normalize(code), (code, msg))

    def test_normalize_code_prefixed_exception_string(self):
        error = RuntimeError('RECEIPT_MISMATCH: timeout while verifying remote receipt')
        self.assertEqual(normalize(error), ('RECEIPT_MISMATCH', REPLICA_ERRORS['RECEIPT_MISMATCH']))

    def test_normalize_code_embedded_in_longer_message(self):
        text = 'task failed with REFERENCE_UNRESOLVED after retry'
        self.assertEqual(normalize(text), ('REFERENCE_UNRESOLVED', REPLICA_ERRORS['REFERENCE_UNRESOLVED']))

    def test_normalize_unknown_code_returns_default(self):
        self.assertEqual(normalize('TOTALLY_UNRECOGNIZED_FAILURE'), (None, DEFAULT_MESSAGE))

    def test_normalize_plain_string_without_any_code(self):
        self.assertEqual(normalize('network timeout, no code here'), (None, DEFAULT_MESSAGE))


if __name__ == '__main__':
    unittest.main()
