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
        self.assertEqual(set(REPLICA_ERRORS), {
            'SUBMISSION_UNKNOWN', 'REMOTE_UNKNOWN', 'RECEIPT_MISMATCH',
            'REFERENCE_UNRESOLVED', 'REFERENCE_VISUAL_UNPROVEN',
            'DELIVERY_VISUAL_UNPROVEN', 'AUDIO_MISSING',
            'DURATION_UNREADABLE', 'DURATION_PROBE_MISSING',
        })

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


class ReplicaErrorsLocalizationTests(unittest.TestCase):
    ENGLISH = {
        'SUBMISSION_UNKNOWN':
            'Submission is awaiting confirmation. Keep the project and check the task.',
        'REMOTE_UNKNOWN':
            'Task status is not confirmed yet. The task ID is preserved and will keep being checked.',
        'RECEIPT_MISMATCH':
            'The submission receipt does not match the remote record. Check it manually.',
        'REFERENCE_UNRESOLVED':
            'The reference media could not be resolved. Choose another file.',
        'REFERENCE_VISUAL_UNPROVEN':
            'The reference frames did not pass verification.',
        'DELIVERY_VISUAL_UNPROVEN':
            'The output frames did not pass verification. The segments are preserved.',
        'AUDIO_MISSING':
            'The output has no audio. The segments are preserved.',
        'DURATION_UNREADABLE':
            'Unable to read the reference video duration, so the duration limit could not be checked. '
            'Choose another reference video and try again.',
        'DURATION_PROBE_MISSING':
            'Video duration detection is unavailable because ffmpeg/ffprobe is missing. '
            'Install it and try again, or choose another reference video.',
    }
    DEFAULT_EN = 'Replica task failed. Try again later.'

    def tearDown(self):
        from core.i18n import set_language
        set_language('zh-CN')

    def test_every_error_code_is_translated_in_english(self):
        import re
        from core.i18n import set_language
        set_language('en-US')
        for code in REPLICA_ERRORS:
            message = message_for(code)
            self.assertEqual(message, self.ENGLISH[code], code)
            self.assertIsNone(re.search(r'[\u4e00-\u9fff]', message), code)

    def test_every_error_code_keeps_chinese_source_in_chinese_mode(self):
        from core.i18n import set_language
        set_language('zh-CN')
        for code, source in REPLICA_ERRORS.items():
            self.assertEqual(message_for(code), source, code)

    def test_unknown_code_returns_localized_default(self):
        import re
        from core.i18n import set_language
        set_language('en-US')
        self.assertEqual(message_for('UNKNOWN'), self.DEFAULT_EN)
        self.assertIsNone(re.search(r'[\u4e00-\u9fff]', message_for('UNKNOWN')))
        set_language('zh-CN')
        self.assertEqual(message_for('UNKNOWN'), DEFAULT_MESSAGE)


if __name__ == '__main__':
    unittest.main()
