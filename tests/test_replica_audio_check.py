"""Tests for audio-track detection in ReplicaService._merge_shots."""
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from core.replica_repository import ReplicaRepository
from core.replica_submission import ReplicaError, ReplicaService, _final_video_has_audio


class FinalVideoHasAudioTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.video = Path(self.temporary.name) / 'final.mp4'
        self.video.write_bytes(b'fixture')

    def tearDown(self):
        self.temporary.cleanup()

    def test_returns_true_when_ffprobe_reports_audio_stream(self):
        result = mock.Mock(returncode=0, stdout='0\n', stderr='')
        with mock.patch('core.replica_submission.shutil.which', return_value='ffprobe'), \
                mock.patch('core.replica_submission.subprocess.run', return_value=result):
            self.assertTrue(_final_video_has_audio(self.video))

    def test_returns_false_when_ffprobe_reports_no_audio_stream(self):
        result = mock.Mock(returncode=0, stdout='', stderr='')
        with mock.patch('core.replica_submission.shutil.which', return_value='ffprobe'), \
                mock.patch('core.replica_submission.subprocess.run', return_value=result):
            self.assertFalse(_final_video_has_audio(self.video))

    def test_returns_none_when_ffprobe_missing(self):
        with mock.patch('core.replica_submission.shutil.which', return_value=None):
            self.assertIsNone(_final_video_has_audio(self.video))

    def test_returns_none_when_ffprobe_run_fails(self):
        with mock.patch('core.replica_submission.shutil.which', return_value='ffprobe'), \
                mock.patch('core.replica_submission.subprocess.run', side_effect=OSError('boom')):
            self.assertIsNone(_final_video_has_audio(self.video))


class MergeShotsAudioCheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repository = ReplicaRepository(self.root / 'replica.sqlite3')
        self.config = SimpleNamespace(path=self.root / 'config.json', config={'api': {}})
        self.service = ReplicaService(self.config, self.repository)
        self.project = self.repository.create(
            title='音频检测', model='video-v3', prompt='保留镜头节奏', ratio='16:9',
            duration=4, resolution='720p')
        self.shot = self.root / 'shot1.mp4'
        self.shot.write_bytes(b'fixture-shot')

    def tearDown(self):
        self.service.close()
        self.repository.close()
        self.temporary.cleanup()

    def _run_merge_with(self, has_audio):
        def fake_run(command, **kwargs):
            final = Path(command[-1])
            final.parent.mkdir(parents=True, exist_ok=True)
            final.write_bytes(b'merged-fixture')
            return mock.Mock(returncode=0)
        with mock.patch('core.replica_submission.ffmpeg_binary', return_value='ffmpeg'), \
                mock.patch('core.replica_submission.subprocess.run', side_effect=fake_run), \
                mock.patch('core.replica_submission._final_video_has_audio', return_value=has_audio):
            return self.service._merge_shots(self.project['id'], [str(self.shot)])

    def test_merge_succeeds_when_audio_present(self):
        result_path = self._run_merge_with(True)
        self.assertTrue(Path(result_path).is_file())

    def test_merge_raises_audio_missing_when_no_audio_track(self):
        with self.assertRaises(ReplicaError) as ctx:
            self._run_merge_with(False)
        self.assertIn('AUDIO_MISSING', str(ctx.exception))
        final_path = self.repository.project_dir(self.project['id']) / 'final.mp4'
        self.assertFalse(final_path.exists())

    def test_merge_skips_check_when_ffprobe_unavailable(self):
        result_path = self._run_merge_with(None)
        self.assertTrue(Path(result_path).is_file())


if __name__ == '__main__':
    unittest.main()
