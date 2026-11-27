import unittest

from core import model_catalog
from core.replica_capabilities import build_payload, capabilities_for


def row(model, modes=None, videos=None):
    data = {'id': model, 'supported_endpoint_types': ['openai-video']}
    if modes is not None:
        data['modes'] = modes
    if videos is not None:
        data['reference_limits'] = {'videos': {'min': None, 'max': videos}}
    return data


class VideoReferenceSignalTests(unittest.TestCase):
    def signal(self, **kwargs):
        record = model_catalog._record_from_upstream(row('video-v3', **kwargs))
        return record['video_reference'], record['video_reference_status']

    def test_modes_take_precedence(self):
        self.assertEqual(self.signal(modes={'video_reference': True}, videos=3), (True, 'confirmed'))
        self.assertEqual(self.signal(modes={'video_reference': False}), (False, 'confirmed'))

    def test_limits_only_when_modes_field_missing(self):
        self.assertEqual(self.signal(modes={'text_to_video': True}, videos=2), (True, 'confirmed'))
        self.assertEqual(self.signal(videos=0), (False, 'confirmed'))

    def test_missing_or_contradictory_is_pending(self):
        self.assertEqual(self.signal(), (None, 'absent'))
        self.assertEqual(self.signal(modes={'text_to_video': True}), (None, 'pending'))
        self.assertEqual(self.signal(modes={'video_reference': True}, videos=0), (None, 'pending'))
        self.assertEqual(self.signal(modes={'video_reference': False}, videos=3), (None, 'pending'))

    def test_pending_record_blocks_replication(self):
        snapshot = {'video-v3': dict(model_catalog._record_from_upstream(row('video-v3', modes={})))}
        caps = capabilities_for('video-v3', snapshot)
        self.assertFalse(caps['enabled'])
        self.assertIn('待确认', caps['reason'])

    def test_false_mode_hides_model(self):
        snapshot = {'video-v3': dict(model_catalog._record_from_upstream(
            row('video-v3', modes={'video_reference': False}, videos=0)))}
        self.assertFalse(capabilities_for('video-v3', snapshot)['enabled'])


class ReplicaMatrixTests(unittest.TestCase):
    def test_matrix(self):
        expected = {
            'video-v2': (4, 15, None), 'video-v2-特价版': (2, 15, None),
            'video-v3': (5, 30, None), 'video-v3-特价版': (2, 30, (10, 5, 5)),
            'muse（按条计费）': (10, 10, (10, 10, 10)), 'MiniMax-H3': (4, 15, None),
        }
        for model, (low, high, limits) in expected.items():
            with self.subTest(model=model):
                caps = capabilities_for(model)
                self.assertTrue(caps['enabled'], caps['reason'])
                self.assertEqual((caps['durations'][0], caps['durations'][-1]), (low, high))
                if limits:
                    self.assertEqual((caps['max_images'], caps['max_videos'], caps['max_audios']), limits)

    def test_excluded_models(self):
        for model in ('muse（按秒计费）', 'vidu-720'):
            self.assertFalse(capabilities_for(model)['enabled'])

    def test_h3_uses_videos_protocol(self):
        resolution = capabilities_for('MiniMax-H3')['resolutions'][0]
        endpoint, payload = build_payload('MiniMax-H3', '复刻', ['https://a.example/x.png'],
                                          ['https://a.example/v.mp4'],
                                          dict(duration=6, aspect_ratio='16:9', resolution=resolution))
        self.assertEqual(endpoint, '/videos')
        for key in ('seconds', 'size', 'images', 'reference_videos'):
            self.assertIn(key, payload)
        for key in ('duration', 'ratio', 'resolution', 'videos'):
            self.assertNotIn(key, payload)
        with self.assertRaises(ValueError):
            build_payload('MiniMax-H3', '复刻', [], ['https://a.example/v.mp4'],
                          dict(duration=6, aspect_ratio='16:9', resolution=resolution))
        with self.assertRaises(ValueError):
            build_payload('MiniMax-H3', '字' * 7001, ['https://a.example/x.png'], ['https://a.example/v.mp4'],
                          dict(duration=6, aspect_ratio='16:9', resolution=resolution))


if __name__ == '__main__':
    unittest.main()
