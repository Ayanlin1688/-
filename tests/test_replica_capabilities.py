from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from core.image_uploader import connection_probe_png
from core.kkone_docs import merge_docs, parse_docs
from core.model_catalog import _record_from_upstream
from core.replica_capabilities import (
    build_payload, capabilities_for, replica_model_records, replica_models, validate_project,
)


def directory(*models):
    return {model: _record_from_upstream({'id': model}) for model in models}


def happywan_catalog():
    """docs fixture 行：5 个 happywan（video_reference=true）+ 两个 false 的模型。"""
    specs = {
        'happywan-s-480': (4, 45, 50, 10, 10, '480p', True),
        'happywan-s-720': (4, 45, 50, 10, 10, '720p', True),
        'happywan-s-1080': (4, 45, 50, 10, 10, '1080p', True),
        'happywan-720（按条计费）': (4, 30, 10, 5, 5, '720p', True),
        'happywan-1080（按条计费）': (4, 30, 10, 5, 5, '1080p', True),
        'muse（按秒计费）': (10, 40, 4, 0, 0, '720p', False),
        'vidu-720': (2, 16, 10, 0, 3, '720p', False),
    }
    rows = [dict(model_name=name, supported_ratios=['16:9', '9:16', '1:1', '4:3', '3:4'],
                 supported_resolutions=[res],
                 duration=dict(min_seconds=low, max_seconds=high),
                 reference_limits=dict(images=dict(max=images), videos=dict(max=videos),
                                       audios=dict(max=audios)),
                 modes=dict(video_reference=reference))
            for name, (low, high, images, videos, audios, res, reference) in specs.items()]
    models = {name: _record_from_upstream({'id': name}) for name in specs}
    return merge_docs(models, parse_docs(rows))


def docs_json_catalog():
    """docs fixture：PixVerse-V7 + 虚构新模型（都只靠 docs 协议/能力入列）。"""
    notes = ('通过 JSON 的 model、prompt、duration、ratio、resolution、images、videos、audios 提交。'
             '创建使用 POST /v1/videos，查询使用 GET /v1/videos/{task_id}。')
    specs = {
        'PixVerse-V7': (3, 60, 30, 5, 5, '720p', True),
        'NewVideo-X': (2, 20, 12, 4, 2, '1080p', True),
        'muse（按秒计费）': (10, 40, 4, 0, 0, '720p', False),
        'vidu-720': (2, 16, 10, 0, 3, '720p', False),
    }
    rows = [dict(model_name=name, supported_ratios=['16:9', '9:16', '1:1', '4:3', '3:4'],
                 supported_resolutions=[res],
                 duration=dict(min_seconds=low, max_seconds=high),
                 reference_limits=dict(images=dict(max=images), videos=dict(max=videos),
                                       audios=dict(max=audios)),
                 modes=dict(video_reference=reference), notes=notes)
            for name, (low, high, images, videos, audios, res, reference) in specs.items()]
    models = {name: _record_from_upstream({'id': name, 'supported_endpoint_types': ['openai-video']})
              for name in specs}
    return merge_docs(models, parse_docs(rows))


class ReplicaCapabilitiesTests(unittest.TestCase):
    def test_only_available_reference_video_protocols_enter_list(self):
        snapshot = directory('MiniMax-H3', 'video-v2', 'video-v3', 'muse', 'muse（按秒计费）', 'wan-3-480',
                             'video-v3-特价版', 'video-v1', 'grok-imagine-1.5-video',
                             'future-video', 'video-v3-disabled', 'video-v3-image-only',
                             'video-v3-1080P（按条计费）', 'video-v3（限时低价渠道）')
        snapshot['video-v3-disabled']['available'] = False
        snapshot['video-v3-image-only']['max_videos'] = 0
        self.assertEqual(replica_models(snapshot),
                         ['MiniMax-H3', 'video-v2', 'video-v3', 'wan-3-480', 'video-v3-特价版'])
        self.assertEqual(list(replica_model_records(snapshot)), replica_models(snapshot))
        self.assertEqual(replica_models({}), [])
        self.assertEqual(replica_models(None), [])
        self.assertNotIn('wan-3.0', replica_models(snapshot))

    def test_unconfirmed_and_explicit_video_restrictions_are_respected(self):
        for restriction in (
            {'protocol_known': False}, {'max_videos': 0},
            {'supports_video_reference': False}, {'supports_reference_video': False},
            {'capabilities': {'max_videos': 0}},
            {'capabilities': {'video_reference': False}}, {'max_images': 0},
        ):
            with self.subTest(restriction=restriction):
                snapshot = directory('video-v3')
                snapshot['video-v3'].update(restriction)
                self.assertFalse(capabilities_for('video-v3', snapshot)['enabled'])
                self.assertTrue(capabilities_for('video-v3', snapshot)['reason'])
        self.assertFalse(capabilities_for('MiniMax-H3', {})['enabled'])
        self.assertIn('协议待确认', capabilities_for('future-model')['reason'])

    def test_removed_wan_30_never_enters_replica_lists_even_with_confirmed_metadata(self):
        detail = dict(durations=[5, 10, 20], resolutions=['720p'], ratios=['9:16'],
                      max_images=10, max_videos=5, max_audios=5)
        confirmed = _record_from_upstream({'id': 'wan-3.0', 'capabilities': detail})
        for record in (directory('wan-3.0')['wan-3.0'], confirmed):
            with self.subTest(record=record):
                snapshot = directory('wan-3-480', 'video-v3')
                snapshot['wan-3.0'] = record
                self.assertNotIn('wan-3.0', replica_models(snapshot))
                self.assertNotIn('wan-3.0', replica_model_records(snapshot))
                result = capabilities_for('wan-3.0', snapshot)
                self.assertFalse(result['enabled'])
                self.assertFalse(result['visible'])
                self.assertEqual(result['reason'], '该模型已不再支持，请重新选择模型')

    def test_removed_wan_30_rejects_old_projects_and_payloads_without_mutation(self):
        project = dict(model='wan-3.0', prompt='复刻商品镜头', duration=20, ratio='9:16',
                       resolution='720p', reference_video_path='local-reference.mp4',
                       product_images=['local-product.png'])
        before = deepcopy(project)
        for catalog in (None, {}, directory('wan-3.0')):
            with self.subTest(catalog=catalog):
                with self.assertRaisesRegex(ValueError, '^该模型已不再支持，请重新选择模型$'):
                    validate_project(project, catalog, check_files=False)
                with self.assertRaisesRegex(ValueError, '^该模型已不再支持，请重新选择模型$'):
                    build_payload('wan-3.0', '复刻商品镜头', ['https://reference.invalid/image'],
                                  ['https://reference.invalid/video'],
                                  dict(duration=20, ratio='9:16', resolution='720p'), catalog)
                self.assertEqual(project, before)

    def test_fixed_replica_whitelist_parameters(self):
        cases = (
            ('MiniMax-H3', tuple(range(4, 16)), ('768p', '1080p', '2K', '4K'), (9, 3, 3)),
            ('video-v2', tuple(range(4, 16)), ('480p', '720p', '1080p'), (9, 3, 3)),
            ('video-v2-480P（按秒计费）', tuple(range(4, 16)), ('480p',), (9, 3, 3)),
            ('video-v2-480P（按条计费）', tuple(range(4, 16)), ('480p',), (9, 3, 3)),
            ('video-v2-720P', tuple(range(4, 16)), ('720p',), (9, 3, 3)),
            ('video-v2-特价版', tuple(range(2, 16)), ('720p',), (9, 3, 3)),
            ('video-v2-fast', tuple(range(4, 16)), ('720p',), (9, 3, 3)),
            ('video-v3', tuple(range(5, 31)), ('720p',), (30, 10, 10)),
            ('video-v3-480p', tuple(range(5, 31)), ('480p',), (30, 10, 10)),
            ('video-v3-720P（按条计费）', tuple(range(5, 31)), ('720p',), (30, 10, 10)),
            ('video-v3-flash-480p', tuple(range(4, 31)), ('480p',), (10, 5, 5)),
            ('video-v3-flash-720p', tuple(range(4, 31)), ('720p',), (10, 5, 5)),
            ('wan-3-480', tuple(range(5, 31)), ('480p',), (10, 5, 5)),
        )
        for model, durations, resolutions, limits in cases:
            with self.subTest(model=model):
                result = capabilities_for(model, directory(model))
                self.assertTrue(result['enabled'])
                self.assertEqual(result['durations'], durations)
                self.assertEqual(result['resolutions'], resolutions)
                self.assertEqual(tuple(result['max_' + item] for item in ('images', 'videos', 'audios')), limits)
                self.assertEqual(result['max_product_images'], 6)

    def test_conditional_models_remain_visible_until_real_capabilities_are_confirmed(self):
        models = ('seedance-2.5', 'seedance2.5', 'sd-2.5', 'sd2.5')
        snapshot = directory(*models)
        self.assertEqual(replica_models(snapshot), [])
        records = replica_model_records(snapshot)
        self.assertEqual(tuple(records), models)
        for model in models:
            self.assertFalse(records[model]['protocol_known'])
            self.assertIn('协议待确认', records[model]['description'])
            self.assertFalse(capabilities_for(model, snapshot)['enabled'])
        partial = _record_from_upstream({'id': 'seedance-2.5', 'capabilities': {'audio': True}})
        self.assertEqual(partial['capability_source'], 'upstream')
        self.assertFalse(capabilities_for('seedance-2.5', {'seedance-2.5': partial})['enabled'])
        partial['max_videos'] = 0
        self.assertEqual(replica_model_records({'seedance-2.5': partial}), {})

    def test_magi2_enters_replica_from_video_v3_contract(self):
        caps = capabilities_for('MAGI2-1080')
        self.assertTrue(caps['enabled'], caps['reason'])
        self.assertEqual(caps['endpoint'], '/video/generations')
        self.assertEqual(caps['durations'], tuple(range(5, 31)))

    def test_happywan_enters_replica_list_from_docs_video_reference_signal(self):
        snapshot = happywan_catalog()
        expected = {
            'happywan-s-480', 'happywan-s-720', 'happywan-s-1080',
            'happywan-720（按条计费）', 'happywan-1080（按条计费）',
        }
        self.assertEqual(set(replica_models(snapshot)), expected)
        self.assertEqual(set(replica_model_records(snapshot)), expected)
        for name in ('muse（按秒计费）', 'vidu-720'):
            with self.subTest(model=name):
                self.assertNotIn(name, replica_models(snapshot))
                self.assertFalse(capabilities_for(name, snapshot)['enabled'])
        caps = capabilities_for('happywan-s-720', snapshot)
        self.assertTrue(caps['enabled'], caps['reason'])
        self.assertEqual(caps['family'], 'happywan')
        self.assertEqual(caps['endpoint'], '/videos')
        self.assertEqual(caps['durations'], tuple(range(4, 46)))
        self.assertEqual(caps['default_duration'], 5)
        self.assertEqual(caps['ratios'], ('16:9', '9:16', '1:1', '4:3', '3:4'))
        self.assertEqual(caps['resolutions'], ('720p',))
        self.assertEqual((caps['max_images'], caps['max_videos'], caps['max_audios']), (50, 10, 10))
        self.assertEqual(caps['max_product_images'], 6)
        clip = capabilities_for('happywan-1080（按条计费）', snapshot)
        self.assertTrue(clip['enabled'], clip['reason'])
        self.assertEqual(clip['durations'], tuple(range(4, 31)))
        self.assertEqual(clip['resolutions'], ('1080p',))
        self.assertEqual((clip['max_images'], clip['max_videos'], clip['max_audios']), (10, 5, 5))

    def test_happywan_payload_keeps_documented_fields_and_single_reference_video(self):
        snapshot = happywan_catalog()
        images = ['https://reference.invalid/product.png']
        videos = ['https://reference.invalid/reference.mp4']
        params = dict(duration=8, ratio='9:16', resolution='720p',
                      generate_audio=True, seed=42, bypass_face_check=True)
        endpoint, payload = build_payload('happywan-s-720', '复刻商品镜头', images, videos,
                                          params, snapshot)
        self.assertEqual(endpoint, '/videos')
        self.assertEqual(payload, dict(
            model='happywan-s-720', prompt='复刻商品镜头', images=images, videos=videos,
            audios=[], duration=8, ratio='9:16', resolution='720p'))
        for changes, message in (
            ({'duration': 3}, '时长'), ({'duration': 46}, '时长'),
            ({'resolution': '1080p'}, '分辨率'), ({'ratio': '21:9'}, '比例'),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                build_payload('happywan-s-720', '复刻商品镜头', images, videos,
                              dict(params, **changes), snapshot)
        with self.assertRaisesRegex(ValueError, '1 个参考视频'):
            build_payload('happywan-s-720', '复刻商品镜头', images, videos * 2, params, snapshot)
        with self.assertRaisesRegex(ValueError, '1 个参考视频'):
            build_payload('happywan-s-720', '复刻商品镜头', images, [], params, snapshot)

    def test_happywan_without_complete_capability_fields_stays_visible_pending(self):
        record = _record_from_upstream({'id': 'happywan-s-720',
                                        'modes': {'video_reference': True}})
        snapshot = {'happywan-s-720': record}
        caps = capabilities_for('happywan-s-720', snapshot)
        self.assertFalse(caps['enabled'])
        self.assertTrue(caps['visible'])
        self.assertIn('待确认', caps['reason'])
        records = replica_model_records(snapshot)
        self.assertIn('happywan-s-720', records)
        self.assertFalse(records['happywan-s-720']['protocol_known'])
        self.assertIn('待确认', records['happywan-s-720']['description'])


    def test_pixverse_and_fictional_new_model_enter_from_docs_protocol_not_name(self):
        snapshot = docs_json_catalog()
        self.assertEqual(set(replica_models(snapshot)), {'PixVerse-V7', 'NewVideo-X'})
        self.assertEqual(set(replica_model_records(snapshot)), {'PixVerse-V7', 'NewVideo-X'})
        for name in ('muse（按秒计费）', 'vidu-720'):
            with self.subTest(model=name):
                self.assertNotIn(name, replica_models(snapshot))
                self.assertFalse(capabilities_for(name, snapshot)['enabled'])
        pix = capabilities_for('PixVerse-V7', snapshot)
        self.assertTrue(pix['enabled'], pix['reason'])
        self.assertEqual(pix['family'], 'openai-video-json')
        self.assertEqual(pix['endpoint'], '/videos')
        self.assertEqual(pix['durations'], tuple(range(3, 61)))
        self.assertEqual(pix['default_duration'], 5)
        self.assertEqual(pix['ratios'], ('16:9', '9:16', '1:1', '4:3', '3:4'))
        self.assertEqual(pix['resolutions'], ('720p',))
        self.assertEqual((pix['max_images'], pix['max_videos'], pix['max_audios']), (30, 5, 5))
        self.assertEqual(pix['max_product_images'], 6)
        new = capabilities_for('NewVideo-X', snapshot)
        self.assertTrue(new['enabled'], new['reason'])
        self.assertEqual(new['endpoint'], '/videos')
        self.assertEqual(new['durations'], tuple(range(2, 21)))
        self.assertEqual(new['resolutions'], ('1080p',))
        self.assertEqual((new['max_images'], new['max_videos'], new['max_audios']), (12, 4, 2))
        self.assertEqual(snapshot['PixVerse-V7']['protocol'], 'videos-json')
        self.assertTrue(snapshot['PixVerse-V7']['protocol_known'])

    def test_docs_json_payload_uses_ratio_and_documented_limits(self):
        snapshot = docs_json_catalog()
        images = ['https://reference.invalid/product.png']
        videos = ['https://reference.invalid/reference.mp4']
        params = dict(duration=60, ratio='9:16', resolution='720p',
                      generate_audio=True, seed=42, bypass_face_check=True)
        endpoint, payload = build_payload('PixVerse-V7', '复刻商品镜头', images, videos,
                                          params, snapshot)
        self.assertEqual(endpoint, '/videos')
        self.assertEqual(payload, dict(
            model='PixVerse-V7', prompt='复刻商品镜头', images=images, videos=videos,
            audios=[], duration=60, ratio='9:16', resolution='720p'))
        for changes, message in (
            ({'duration': 2}, '时长'), ({'duration': 61}, '时长'),
            ({'resolution': '1080p'}, '分辨率'), ({'ratio': '21:9'}, '比例'),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                build_payload('PixVerse-V7', '复刻商品镜头', images, videos,
                              dict(params, **changes), snapshot)

    def test_docs_json_model_with_incomplete_fields_stays_visible_pending(self):
        notes = ('通过 JSON 的 model、prompt、duration、ratio、resolution、images、videos、audios 提交。'
                 '创建使用 POST /v1/videos。')
        row = dict(model_name='NewVideo-Y', supported_ratios=['16:9'],
                   supported_resolutions=['720p'], duration=dict(min_seconds=2, max_seconds=20),
                   reference_limits=dict(images=dict(max=12), videos=dict(max=4)),
                   modes=dict(video_reference=True), notes=notes)
        record = _record_from_upstream({'id': 'NewVideo-Y',
                                        'supported_endpoint_types': ['openai-video']})
        snapshot = merge_docs({'NewVideo-Y': record}, parse_docs([row]))
        caps = capabilities_for('NewVideo-Y', snapshot)
        self.assertFalse(caps['enabled'])
        self.assertTrue(caps['visible'])
        self.assertIn('待确认', caps['reason'])
        records = replica_model_records(snapshot)
        self.assertIn('NewVideo-Y', records)
        self.assertFalse(records['NewVideo-Y']['protocol_known'])
        self.assertIn('待确认', records['NewVideo-Y']['description'])

    def test_wan_480_v3_contract_has_fixed_parameters_and_reference_limits(self):
        snapshot = directory('wan-3-480')
        result = capabilities_for('wan-3-480', snapshot)
        self.assertTrue(result['enabled'])
        self.assertEqual(result['reason'], '')
        self.assertEqual(result['family'], 'video-v3')
        self.assertEqual(result['endpoint'], '/video/generations')
        self.assertEqual(result['durations'], tuple(range(5, 31)))
        self.assertEqual(result['default_duration'], 30)
        self.assertEqual(result['quick_presets'], (5, 10, 15, 30))
        self.assertEqual(result['resolutions'], ('480p',))
        self.assertEqual(result['ratios'], ('16:9', '9:16', '1:1'))
        self.assertEqual((result['max_images'], result['max_videos'], result['max_audios']), (10, 5, 5))
        self.assertEqual(result['max_product_images'], 6)

    def test_wan_480_payload_has_exactly_eight_v3_fields(self):
        images = ['https://reference.invalid/second.png', 'https://reference.invalid/first.png']
        videos = ['https://reference.invalid/reference.mp4']
        prompt = '@图片1 是第二件商品，@图片2 是第一件商品，@视频1 是镜头参考'
        for duration in (5, 30):
            for ratio in ('16:9', '9:16', '1:1'):
                with self.subTest(duration=duration, ratio=ratio):
                    params = dict(duration=duration, ratio=ratio, resolution='480p',
                                  generate_audio=True, seed=42, bypass_face_check=True,
                                  workflow_id='multi-reference', seconds=99, size='2K')
                    endpoint, payload = build_payload('wan-3-480', prompt, images, videos, params,
                                                       directory('wan-3-480'))
                    self.assertEqual(endpoint, '/video/generations')
                    self.assertEqual(payload, dict(model='wan-3-480', prompt=prompt, images=images,
                        videos=videos, audios=[], ratio=ratio, duration=duration, resolution='480p'))

    def test_wan_480_parameter_boundaries_reject_invalid_values(self):
        params = dict(duration=15, ratio='9:16', resolution='480p')
        for changes, message in (
            ({'duration': 4}, '时长'), ({'duration': 31}, '时长'),
            ({'resolution': '720p'}, '分辨率'), ({'ratio': 'auto'}, '比例'),
            ({'ratio': '21:9'}, '比例'),
        ):
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(ValueError, message):
                    build_payload('wan-3-480', '商品复刻', ['https://reference.invalid/image'],
                                  ['https://reference.invalid/video'], dict(params, **changes))

    def test_wan_480_protocol_accepts_maximum_ordered_reference_arrays(self):
        images = [f'https://reference.invalid/product-{index}.png' for index in range(10, 0, -1)]
        videos = [f'https://reference.invalid/video-{index}.mp4' for index in range(5)]
        audios = [f'https://reference.invalid/audio-{index}.wav' for index in range(5)]
        endpoint, payload = build_payload('wan-3-480', '保持商品与素材顺序', images, videos,
            dict(duration=15, ratio='9:16', resolution='480p'), audio_urls=audios)
        self.assertEqual(endpoint, '/video/generations')
        self.assertEqual(payload['images'], images)
        self.assertEqual(payload['videos'], videos)
        self.assertEqual(payload['audios'], audios)
        self.assertEqual(set(payload), {'model', 'prompt', 'images', 'videos', 'audios',
                                        'ratio', 'duration', 'resolution'})

    def test_wan_480_reference_overflows_are_rejected(self):
        image = ['https://reference.invalid/product.png']
        video = ['https://reference.invalid/video.mp4']
        audio = ['https://reference.invalid/audio.wav']
        for images, videos, audios, message in (
            (image * 11, video, [], '参考图片数量超过模型上限（10）'),
            (image, video * 6, [], '参考视频数量超过模型上限（5）'),
            (image, video, audio * 6, '参考音频数量超过模型上限（5）'),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    build_payload('wan-3-480', '商品复刻', images, videos,
                        dict(duration=15, ratio='9:16', resolution='480p'), audio_urls=audios)

    def test_wan_480_project_form_keeps_six_product_image_limit(self):
        project = dict(model='wan-3-480', prompt='商品复刻', ratio='9:16', duration=15,
                       resolution='480p', product_images=['local-product.png'] * 7,
                       reference_video_path='local-reference.mp4')
        with self.assertRaisesRegex(ValueError, '1–6 张商品图'):
            validate_project(project, directory('wan-3-480'), check_files=False)

    def test_confirmed_conditional_models_use_actual_directory_values(self):
        detail = dict(durations=[5, 10, 20], resolutions=['1080p'], ratios=['9:16'],
                      max_images=9, max_videos=3, max_audios=3, audio=False, seed=False)
        for model in ('seedance-2.5', 'seedance2.5', 'sd-2.5', 'sd2.5'):
            with self.subTest(model=model):
                snapshot = {model: _record_from_upstream({'id': model, 'capabilities': detail})}
                caps = capabilities_for(model, snapshot)
                self.assertTrue(caps['enabled'])
                self.assertEqual(caps['durations'], (5, 10, 20))
                self.assertEqual(caps['resolutions'], ('1080p',))
                self.assertEqual(caps['ratios'], ('9:16',))
                self.assertEqual(caps['max_videos'], 3)
                endpoint, payload = build_payload(model, '复刻商品镜头',
                    ['https://reference.invalid/image'], ['https://reference.invalid/video'],
                    dict(duration=20, ratio='9:16', resolution='1080p'), snapshot)
                self.assertEqual(endpoint, '/video/generations')
                self.assertEqual(payload, dict(model=model, prompt='复刻商品镜头',
                    images=['https://reference.invalid/image'], videos=['https://reference.invalid/video'],
                    audios=[], duration=20, ratio='9:16', resolution='1080p', bypass_face_check=False))
                for changes in ({'duration': 4}, {'resolution': '480p'}, {'ratio': '16:9'}):
                    with self.assertRaises(ValueError):
                        build_payload(model, '复刻商品镜头', ['https://reference.invalid/image'],
                                      ['https://reference.invalid/video'],
                                      dict(dict(duration=20, ratio='9:16', resolution='1080p'), **changes), snapshot)

    def test_confirmed_optional_audio_and_seed_keep_v3_field_validation(self):
        detail = dict(durations=[20], resolutions=['1080p'], ratios=['9:16'],
                      max_images=9, max_videos=3, max_audios=3, audio=True, seed=True)
        snapshot = {'seedance-2.5': _record_from_upstream({'id': 'seedance-2.5', 'capabilities': detail})}
        images = ['https://reference.invalid/image']
        videos = ['https://reference.invalid/video']
        params = dict(duration=20, ratio='9:16', resolution='1080p', generate_audio=True, seed='4294967295')
        _, payload = build_payload('seedance-2.5', '复刻商品镜头', images, videos, params, snapshot)
        self.assertEqual(payload['seed'], 4294967295)
        self.assertIs(payload['generate_audio'], True)
        for changes in ({'generate_audio': 'true'}, {'seed': True}, {'seed': -1}, {'seed': 4294967296}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    build_payload('seedance-2.5', '复刻商品镜头', images, videos, dict(params, **changes), snapshot)
        detail.update(audio=False, seed=False)
        snapshot = {'seedance-2.5': _record_from_upstream({'id': 'seedance-2.5', 'capabilities': detail})}
        _, payload = build_payload('seedance-2.5', '复刻商品镜头', images, videos, params, snapshot)
        self.assertNotIn('generate_audio', payload)
        self.assertNotIn('seed', payload)

    def test_conditional_optional_fields_require_explicit_evidence(self):
        detail = dict(durations=[20], resolutions=['1080p'], ratios=['9:16'],
                      max_images=9, max_videos=3, max_audios=3)
        record = _record_from_upstream({'id': 'seedance-2.5', 'capabilities': detail})
        self.assertIs(record['audio'], True)
        self.assertIs(record['seed'], True)
        self.assertNotIn('audio', record['capability_fields'])
        self.assertNotIn('seed', record['capability_fields'])
        for entry in (record, dict(id='seedance-2.5', kind='video', family='video-v3',
                                  capabilities=detail, audio=True, seed=True)):
            with self.subTest(entry=entry):
                snapshot = {'seedance-2.5': entry}
                caps = capabilities_for('seedance-2.5', snapshot)
                self.assertTrue(caps['enabled'])
                self.assertFalse(caps['supports_audio'])
                self.assertFalse(caps['supports_seed'])
                _, payload = build_payload('seedance-2.5', '复刻商品镜头',
                    ['https://reference.invalid/image'], ['https://reference.invalid/video'],
                    dict(duration=20, ratio='9:16', resolution='1080p', generate_audio=True, seed=42), snapshot)
                self.assertNotIn('generate_audio', payload)
                self.assertNotIn('seed', payload)

    def test_conditional_proof_can_use_nested_metadata_but_never_invent_directory_entries(self):
        detail = dict(durations=[5], resolutions=['720p'], ratios=['16:9'],
                      max_images=6, max_videos=1, max_audios=0)
        record = dict(id='seedance-2.5', kind='video', family='video-v3', available=True,
                      protocol_known=True, capabilities=detail)
        self.assertTrue(capabilities_for('seedance-2.5', {'seedance-2.5': record})['enabled'])
        self.assertFalse(capabilities_for('seedance-2.5', {})['enabled'])
        self.assertFalse(capabilities_for('seedance-2.5')['enabled'])

    def test_flash_and_wan_reference_limits_are_enforced_before_schema_generation(self):
        image = ['https://reference.invalid/image']
        video = ['https://reference.invalid/video']
        for model, resolution, minimum in (('video-v3-flash-480p', '480p', 4),
                                           ('video-v3-flash-720p', '720p', 4),
                                           ('wan-3-480', '480p', 5)):
            with self.subTest(model=model):
                params = dict(duration=minimum, ratio='16:9', resolution=resolution)
                with self.assertRaisesRegex(ValueError, '5'):
                    build_payload(model, '复刻镜头', image, video, params,
                                  audio_urls=['https://reference.invalid/audio'] * 6)
                with self.assertRaisesRegex(ValueError, '至少'):
                    build_payload(model, '复刻镜头', [], video, params)
                with self.assertRaisesRegex(ValueError, '整数'):
                    build_payload(model, '复刻镜头', image, video, dict(params, duration=minimum - 1))

    def test_final_http_payloads_keep_reference_order_and_endpoint_contract(self):
        images = ['https://reference.invalid/second.png', 'https://reference.invalid/first.png']
        videos = ['https://reference.invalid/reference.mp4']
        audios = ['https://reference.invalid/reference.wav']
        for model, resolution, endpoint in (
            ('MiniMax-H3', '768p', '/videos'), ('video-v2', '720p', '/video/generations'),
            ('video-v3', '720p', '/video/generations'),
        ):
            with self.subTest(model=model):
                params = dict(duration=5, aspect_ratio='16:9', resolution=resolution,
                              generate_audio=False)
                route, payload = build_payload(model, '按参考节奏替换商品', images, videos, params,
                                               directory(model), audio_urls=audios)
                self.assertEqual(route, endpoint)
                self.assertEqual(payload['images'], images)
                self.assertEqual(payload['model'], model)
                self.assertEqual(payload['prompt'], '按参考节奏替换商品')
                if model == 'MiniMax-H3':
                    self.assertEqual(payload, dict(model=model, prompt='按参考节奏替换商品', images=images,
                        seconds=5, size='1376x768', workflow_id='multi-reference',
                        reference_videos=videos, reference_audios=audios))
                else:
                    self.assertEqual(payload['videos'], videos)
                    self.assertEqual(payload['audios'], audios)
                    self.assertEqual(payload['ratio'], '16:9')
                    self.assertEqual(payload['duration'], 5)
                    self.assertEqual(payload['resolution'], '720p')
                    self.assertNotIn('seconds', payload)
                    self.assertNotIn('size', payload)
                    self.assertNotIn('aspect_ratio', payload)

    def test_h3_high_resolution_workflow(self):
        for resolution in ('2K', '4K'):
            with self.subTest(resolution=resolution):
                endpoint, payload = build_payload('MiniMax-H3', '商品复刻',
                    ['https://reference.invalid/product.png'], ['https://reference.invalid/video.mp4'],
                    dict(duration=15, ratio='9:16', resolution=resolution))
                self.assertEqual(endpoint, '/videos')
                self.assertEqual(payload['workflow_id'], 'cf-multi-reference')
                self.assertEqual(payload['size'], resolution)
                self.assertEqual(payload['aspect_ratio'], '9:16')

    def test_missing_and_invalid_references_fail_before_submission(self):
        params = dict(duration=5, ratio='16:9', resolution='720p')
        image = ['https://reference.invalid/product.png']
        video = ['https://reference.invalid/reference.mp4']
        for images, videos, message in (([], video, '至少'), (image, [], '1 个参考视频'),
                                       (image * 7, video, '数量'), (image, video * 2, '1 个参考视频'),
                                       (['file:///product.png'], video, '上传结果无效')):
            with self.subTest(images=images, videos=videos):
                with self.assertRaisesRegex(ValueError, message):
                    build_payload('video-v3', '商品复刻', images, videos, params)

    def test_local_validation_checks_inputs_prompt_parameters_and_image(self):
        with tempfile.TemporaryDirectory() as directory_path:
            root = Path(directory_path)
            image = root / '商品.png'
            image.write_bytes(connection_probe_png())
            video = root / '参考.mp4'
            video.write_bytes(b'fixture-video')
            project = dict(model='video-v3', prompt='替换商品，保留镜头节奏', ratio='16:9',
                           duration=30, resolution='720p', product_images=[str(image)],
                           reference_video_path=str(video))
            before = deepcopy(project)
            self.assertTrue(validate_project(project)['enabled'])
            self.assertEqual(project, before)
            for changes, message in (
                ({'reference_video_path': ''}, '参考视频'),
                ({'product_images': []}, '商品图'),
                ({'prompt': ' '}, '不能为空'),
                ({'duration': 31}, '整数'),
                ({'ratio': 'auto'}, '比例'),
                ({'prompt': '中' * 20000}, '加入参考素材说明后'),
            ):
                with self.subTest(changes=changes):
                    with self.assertRaisesRegex(ValueError, message):
                        validate_project(dict(project, **changes))
            image.write_bytes(b'broken png')
            with self.assertRaisesRegex(ValueError, '无法读取'):
                validate_project(project)
            with image.open('wb') as stream:
                stream.truncate(20 * 1024 * 1024 + 1)
            with self.assertRaisesRegex(ValueError, '20MB'):
                validate_project(project)


def test_special_aliases_enabled():
    """规范名（v3-special / muse-clip）直呼时也要命中能力表。"""
    assert capabilities_for('v3-special')['enabled'] is True
    assert capabilities_for('muse-clip')['enabled'] is True


if __name__ == '__main__':
    unittest.main()
