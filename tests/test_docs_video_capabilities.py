import unittest
from core.kkone_docs import parse_docs, merge_docs
from core.model_catalog import _record_from_upstream, submission_block_reason
from core.video_capabilities import capabilities
from core.replica_capabilities import capabilities_for
from core.video_prompt_limits import prompt_limit_for

R = ('16:9', '9:16', '1:1')
DOCS = {  # name: (min, max, images, videos, audios, video_reference, prompt)
    'video-v2': (4, 15, 9, 3, 3, True, None),
    'video-v2-特价版': (2, 15, 9, 3, 3, True, None),
    'video-v2-fast': (4, 15, 9, 3, 3, True, None),
    'video-v3': (5, 30, 9, 3, 3, False, None),
    'video-v3-特价版': (2, 30, 10, 5, 5, True, None),
    'muse(按秒计费)': (10, 40, 4, 0, 0, False, None),
    'muse(按条计费)': (10, 10, 10, 10, 10, True, None),
    'wan-3-480': (5, 30, 10, 5, 5, False, None),
    'wan3-720': (5, 30, 10, 5, 5, True, None),
    'wan3.0-480(按条计费)': (2, 30, 10, 5, 5, True, 5000),
    'wan3.0-720(按条计费)': (2, 30, 10, 5, 5, True, 20000),
    'vidu-720': (2, 16, 10, 0, 3, False, None),
    'MiniMax-H3': (4, 15, 9, 3, 3, True, 7000),
    'video-v1': (5, 15, 9, 0, 0, False, None),
    'grok-imagine-1.5-video': (1, 15, 9, 0, 0, False, None),
}


def catalog():
    rows = [dict(model_name=n, supported_ratios=list(R), supported_resolutions=['720p'],
                 duration=dict(min_seconds=a, max_seconds=b),
                 reference_limits=dict(images=dict(max=i), videos=dict(max=v), audios=dict(max=au)),
                 modes=dict(video_reference=ref), notes=f'提示词最多{p}字' if p else '')
            for n, (a, b, i, v, au, ref, p) in DOCS.items()]
    models = {n: _record_from_upstream({'id': n, 'object': 'model'}) for n in DOCS}
    return merge_docs(models, parse_docs(rows))


class DocsVideoCapabilityTests(unittest.TestCase):
    def setUp(self):
        self.cat = catalog()

    def test_all_fifteen_submittable(self):
        self.assertEqual(len(self.cat), 15)
        for name in DOCS:
            self.assertEqual(submission_block_reason(name, self.cat), '', name)

    def test_durations_and_limits_follow_docs(self):
        for name in ('video-v2', 'video-v2-特价版', 'video-v2-fast', 'video-v3', 'video-v3-特价版',
                     'muse(按秒计费)', 'muse(按条计费)', 'wan-3-480', 'wan3-720',
                     'wan3.0-480(按条计费)', 'wan3.0-720(按条计费)', 'vidu-720'):
            a, b, i, v, au, _ref, _p = DOCS[name]
            caps = capabilities(name, self.cat)
            self.assertEqual(caps['durations'], tuple(range(a, b + 1)), name)
            if name.startswith(('video-v3', 'muse', 'wan', 'vidu')):
                self.assertEqual((caps['max_images'], caps['max_videos'], caps['max_audios']), (i, v, au), name)
            self.assertIn(caps['default_duration'], caps['durations'])

    def test_prompt_limits(self):
        self.assertEqual(prompt_limit_for('wan3.0-480(按条计费)', self.cat), 5000)
        self.assertEqual(prompt_limit_for('wan3.0-720(按条计费)', self.cat), 20000)
        self.assertEqual(prompt_limit_for('MiniMax-H3', self.cat), 7000)

    def test_replica_matrix(self):
        for name in ('wan3-720', 'wan3.0-480(按条计费)', 'wan3.0-720(按条计费)',
                     'muse(按条计费)', 'video-v3-特价版'):
            caps = capabilities_for(name, self.cat)
            self.assertTrue(caps['enabled'], (name, caps['reason']))
            self.assertEqual(caps['durations'], tuple(range(DOCS[name][0], DOCS[name][1] + 1)))
            self.assertEqual(caps['max_videos'], DOCS[name][3])
        for name in ('muse(按秒计费)', 'vidu-720'):
            self.assertFalse(capabilities_for(name, self.cat)['enabled'], name)
        self.assertNotEqual(capabilities('muse(按秒计费)', self.cat)['durations'],
                            capabilities('muse(按条计费)', self.cat)['durations'])


    def test_docs_notes_protocol_assigns_unknown_video_model_to_shared_family(self):
        notes = ('通过 JSON 的 model、prompt、duration、ratio、resolution、images、videos、audios 提交。'
                 '创建使用 POST /v1/videos，查询使用 GET /v1/videos/{task_id}。')
        rows = [dict(model_name='PixVerse-V7', supported_ratios=list(R),
                     supported_resolutions=['720p'],
                     duration=dict(min_seconds=3, max_seconds=60),
                     reference_limits=dict(images=dict(max=30), videos=dict(max=5),
                                           audios=dict(max=5)),
                     modes=dict(video_reference=True), notes=notes)]
        models = {'PixVerse-V7': _record_from_upstream(
            {'id': 'PixVerse-V7', 'supported_endpoint_types': ['openai-video']})}
        merged = merge_docs(models, parse_docs(rows))
        record = merged['PixVerse-V7']
        self.assertEqual(record['protocol'], 'videos-json')
        self.assertEqual(record['family'], 'openai-video-json')
        self.assertTrue(record['protocol_known'])
        self.assertEqual(submission_block_reason('PixVerse-V7', merged), '')
        caps = capabilities('PixVerse-V7', merged)
        self.assertEqual(caps['durations'], tuple(range(3, 61)))
        self.assertEqual(caps['resolutions'], ('720p',))
        self.assertEqual((caps['max_images'], caps['max_videos'], caps['max_audios']),
                         (30, 5, 5))
        self.assertEqual(caps['source'], 'docs')
        replica = capabilities_for('PixVerse-V7', merged)
        self.assertTrue(replica['enabled'], replica['reason'])
        self.assertEqual(replica['endpoint'], '/videos')

    def test_fallback_without_docs(self):
        models = {n: _record_from_upstream({'id': n}) for n in DOCS}
        self.assertEqual(capabilities('vidu-720', models)['durations'], tuple(range(2, 17)))
        muse = capabilities('muse(按秒计费)', models)
        self.assertEqual(muse['durations'], tuple(range(10, 41)))
        self.assertEqual(muse['default_duration'], 10)
        self.assertEqual(tuple(muse['quick_presets']), (10, 20, 30, 40))
        self.assertEqual(muse['max_videos'], 0)
        self.assertEqual(capabilities('video-v3', models)['durations'], tuple(range(5, 31)))
        self.assertFalse(capabilities_for('vidu-720', models)['enabled'])


if __name__ == '__main__':
    unittest.main()