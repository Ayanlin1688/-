from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from core.image_uploader import connection_probe_png
from core.kkone_docs import docs_key, merge_docs, parse_docs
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
        'happywan-720（按条计费）': (2, 20, 50, 0, 0, '720p', False),
        'happywan-1080（按条计费）': (4, 45, 45, 10, 10, '1080p', True),
        'muse（按秒计费）': (10, 40, 4, 0, 0, '720p', False),
        'vidu-720': (2, 16, 10, 0, 3, '720p', False),
    }
    rules = {
        name: dict(sum_reference_durations=True,
                   notes='上游按所有参考视频时长之和额外计费。每段参考视频时长不得超过本次输出时长。')
        for name in specs if name.startswith('happywan-s-')
    }
    rows = [dict(model_name=name, supported_ratios=['16:9', '9:16', '1:1', '4:3', '3:4'],
                 supported_resolutions=[res],
                 duration=dict(min_seconds=low, max_seconds=high),
                 reference_limits=dict(images=dict(max=images), videos=dict(max=videos),
                                       audios=dict(max=audios)),
                 modes=dict(video_reference=reference), notes='',
                 **({'reference_video_rules': rules[name]} if name in rules else {}))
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
    rules = {
        'PixVerse-V7': dict(max_total_reference_seconds=30, sum_reference_durations=True,
                            notes='参考视频合计最多 30 秒。'),
    }
    rows = [dict(model_name=name, supported_ratios=['16:9', '9:16', '1:1', '4:3', '3:4'],
                 supported_resolutions=[res],
                 duration=dict(min_seconds=low, max_seconds=high),
                 reference_limits=dict(images=dict(max=images), videos=dict(max=videos),
                                       audios=dict(max=audios)),
                 modes=dict(video_reference=reference), notes=notes,
                 **({'reference_video_rules': rules[name]} if name in rules else {}))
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
            'happywan-1080（按条计费）',
        }
        self.assertEqual(set(replica_models(snapshot)), expected)
        self.assertEqual(set(replica_model_records(snapshot)), expected)
        for name in ('happywan-720（按条计费）', 'muse（按秒计费）', 'vidu-720'):
            with self.subTest(model=name):
                self.assertNotIn(name, replica_models(snapshot))
                self.assertNotIn(name, replica_model_records(snapshot))
                caps = capabilities_for(name, snapshot)
                self.assertFalse(caps['enabled'])
                self.assertFalse(caps['visible'])
        clip_only = capabilities_for('happywan-720（按条计费）', snapshot)
        self.assertEqual(clip_only['reason'], '该模型仅支持参考图，不能用于视频复刻')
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
        self.assertEqual(clip['durations'], tuple(range(4, 46)))
        self.assertEqual(clip['resolutions'], ('1080p',))
        self.assertEqual((clip['max_images'], clip['max_videos'], clip['max_audios']), (45, 10, 10))

    def test_happywan_payload_keeps_documented_fields_and_single_reference_video(self):
        snapshot = happywan_catalog()
        images = ['https://reference.invalid/product.png']
        videos = ['https://reference.invalid/reference.mp4']
        params = dict(duration=8, ratio='9:16', resolution='720p',
                      generate_audio=True, seed=42, bypass_face_check=True)
        endpoint, payload = build_payload('happywan-s-720', '复刻商品镜头', images, videos,
                                          params, snapshot, video_durations=[8])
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
                              dict(params, **changes), snapshot, video_durations=[8])
        with self.assertRaisesRegex(ValueError, '1 个参考视频'):
            build_payload('happywan-s-720', '复刻商品镜头', images, videos * 2, params, snapshot,
                          video_durations=[8, 8])
        with self.assertRaisesRegex(ValueError, '1 个参考视频'):
            build_payload('happywan-s-720', '复刻商品镜头', images, [], params, snapshot,
                          video_durations=[8])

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
                                          params, snapshot, video_durations=[8])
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
                              dict(params, **changes), snapshot, video_durations=[8])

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



def kling_docs_rows():
    return [
        dict(model_name='kling4.5-480', model_type='video',
             duration=dict(min_seconds=4, max_seconds=45),
             reference_limits=dict(images=dict(min=0, max=6), videos=dict(min=0, max=0),
                                   audios=dict(min=0, max=0)),
             supported_ratios=['16:9', '9:16', '1:1', '4:3', '3:4', '21:9'],
             supported_resolutions=['480p'],
             modes=dict(text_to_video=True, image_reference=True, video_reference=False),
             notes='固定 480p 输出，支持 4–45 秒整数时长，最多 6 张参考图片。不支持参考视频或参考音频。'),
        dict(model_name='kling4.5-1080', model_type='video',
             duration=dict(min_seconds=4, max_seconds=45),
             reference_limits=dict(images=dict(min=0, max=6), videos=dict(min=0, max=0),
                                   audios=dict(min=0, max=0)),
             supported_ratios=['16:9', '9:16', '1:1', '4:3', '3:4', '21:9'],
             supported_resolutions=['1080p'],
             modes=dict(text_to_video=True, image_reference=True, video_reference=False),
             notes='固定 1080p 输出，支持 4–45 秒整数时长，最多 6 张参考图片。不支持参考视频或参考音频。'),
    ]


def kling_docs_catalog():
    models = {row['model_name']: _record_from_upstream(
        {'id': row['model_name'], 'supported_endpoint_types': ['openai-video']})
        for row in kling_docs_rows()}
    return merge_docs(models, parse_docs(kling_docs_rows()))


class DocsDrivenVideoTests(unittest.TestCase):
    def test_kling_docs_models_use_unified_video_generations_protocol(self):
        from core.model_catalog import family_for, submission_block_reason
        from core.model_parameters import generation_fields, model_options
        from core.model_catalog import DOCS_GENERATIONS_FAMILY

        snapshot = kling_docs_catalog()
        for name, resolution in (('kling4.5-480', '480p'), ('kling4.5-1080', '1080p')):
            with self.subTest(model=name):
                record = snapshot[name]
                self.assertEqual(record['protocol'], 'video-generations')
                self.assertTrue(record['protocol_known'])
                self.assertEqual(family_for(name, snapshot), DOCS_GENERATIONS_FAMILY)
                self.assertEqual(submission_block_reason(name, snapshot), '')
                options = model_options(name, snapshot)
                self.assertTrue(options['protocol_known'])
                self.assertEqual(options['durations'], tuple(range(4, 46)))
                self.assertEqual(options['ratios'], ('16:9', '9:16', '1:1', '4:3', '3:4', '21:9'))
                self.assertEqual(options['resolutions'], (resolution,))
                self.assertEqual((options['max_images'], options['max_videos'], options['max_audios']), (6, 0, 0))
                fields = generation_fields(
                    name, dict(duration=10, aspect_ratio='21:9', resolution=resolution,
                               generate_audio=True, seed=7, bypass_face_check=True), 2, snapshot)
                self.assertEqual(fields, dict(duration=10, ratio='21:9', resolution=resolution,
                                              videos=[], audios=[]))
                for forbidden in ('bypass_face_check', 'generate_audio', 'seed'):
                    self.assertNotIn(forbidden, fields)
                replica = capabilities_for(name, snapshot)
                self.assertFalse(replica['enabled'])
                self.assertFalse(replica['visible'])
                self.assertEqual(replica['reason'], '该模型仅支持参考图，不能用于视频复刻')
                self.assertEqual(replica['family'], DOCS_GENERATIONS_FAMILY)
                self.assertEqual(replica['endpoint'], '/video/generations')

    def test_pixverse_protocol_falls_back_to_docs_html_section_when_notes_trimmed(self):
        from core.model_catalog import family_for, submission_block_reason
        from core.replica_capabilities import build_payload

        notes = 'PixVerse V7 官方支持 480p、720p、1080p 和 2k。官方参考视频与音频时长规则已同步到 reference_video_rules。'
        row = dict(model_name='PixVerse-V7', model_type='video',
                   supported_ratios=['16:9', '9:16', '4:3', '3:4', '1:1', '21:9'],
                   supported_resolutions=['720p'],
                   duration=dict(min_seconds=3, max_seconds=60),
                   reference_limits=dict(images=dict(max=30), videos=dict(max=5), audios=dict(max=5)),
                   modes=dict(video_reference=True),
                   reference_video_rules=dict(max_total_reference_seconds=30,
                                              sum_reference_durations=True,
                                              notes='每段参考视频和音频为 3–30 秒，参考视频合计最多 30 秒。'),
                   notes=notes)
        docs_html = ('<section id="pixverse-v7" class="section">'
                     '<h2>PixVerse-V7 视频生成</h2>'
                     '<p>创建任务 POST https://api.kkone.vip/v1/videos ，提交 application/json 。</p>'
                     '<p>参考素材合计最多 40 个。</p></section>')
        models = {'PixVerse-V7': _record_from_upstream(
            {'id': 'PixVerse-V7', 'supported_endpoint_types': ['openai-video']})}
        parsed = parse_docs([row], docs_html=docs_html)
        merged = merge_docs(models, parsed)
        record = merged['PixVerse-V7']
        self.assertEqual(record['protocol'], 'videos-json')
        self.assertTrue(record['protocol_known'])
        self.assertEqual(family_for('PixVerse-V7', merged), 'openai-video-json')
        self.assertEqual(submission_block_reason('PixVerse-V7', merged), '')
        self.assertEqual(record['max_total_media'], 40)
        self.assertEqual(record['max_total_reference_seconds'], 30)
        self.assertTrue(record['reference_sum_billing'])
        images = ['https://reference.invalid/product.png']
        videos = ['https://reference.invalid/reference.mp4']
        endpoint, payload = build_payload(
            'PixVerse-V7', '复刻商品镜头', images, videos,
            dict(duration=8, ratio='9:16', resolution='720p'), merged, video_durations=[8])
        self.assertEqual(endpoint, '/videos')
        self.assertEqual(payload['duration'], 8)
        self.assertEqual(payload['ratio'], '9:16')
        self.assertEqual(payload['resolution'], '720p')
        self.assertNotIn('bypass_face_check', payload)
        self.assertNotIn('generate_audio', payload)

    def test_fetch_docs_live_uses_docs_html_sections_and_utf8(self):
        from unittest.mock import patch
        from core.kkone_docs import DOCS_HTML_URL, fetch_docs_live

        class Response:
            def __init__(self, payload=None, content=b'', encoding='iso-8859-1'):
                self.payload = payload
                self.content = content
                self.encoding = encoding

            @property
            def text(self):
                return self.content.decode(self.encoding or 'iso-8859-1')

            def raise_for_status(self):
                return None

            def json(self):
                return self.payload

        row = dict(model_name='PixVerse-V7', model_type='video', notes='无端点说明')
        html = ('<section id="pixverse-v7"><h2>PixVerse-V7</h2>'
                '<p>创建任务 POST https://api.kkone.vip/v1/videos</p></section>')
        page = Response(content=html.encode('utf-8'))
        with patch('requests.get', side_effect=[Response(payload={'data': [row]}), page]) as get:
            rows = fetch_docs_live()
        self.assertEqual(DOCS_HTML_URL, 'https://docs.kkone.vip/docs.html')
        self.assertEqual(get.call_args_list[1].args[0], 'https://docs.kkone.vip/docs.html')
        self.assertEqual(page.encoding, 'utf-8')
        self.assertEqual(rows[0].get('_docs_protocol'), 'videos-json')
        self.assertNotIn('_docs_protocol', row)
        parsed = parse_docs(rows)
        self.assertEqual(parsed[docs_key('PixVerse-V7')]['protocol'], 'videos-json')

        # 含中文模型名的 UTF-8 页面：显式 utf-8 解码后能匹配到章节。
        chinese_row = dict(model_name='happywan-1080（按条计费）', model_type='video', notes='无端点说明')
        chinese_html = ('<section id="happywan-request-videos"><p>happywan-1080（按条计费） '
                        '创建任务 POST https://api.kkone.vip/v1/videos</p></section>')
        chinese_page = Response(content=chinese_html.encode('utf-8'))
        with patch('requests.get', side_effect=[Response(payload={'data': [chinese_row]}), chinese_page]):
            rows = fetch_docs_live()
        self.assertEqual(chinese_page.encoding, 'utf-8')
        self.assertEqual(rows[0].get('_docs_protocol'), 'videos-json')

    def test_fetch_docs_live_fails_instead_of_degrading_when_html_breaks(self):
        from unittest.mock import Mock, patch
        from core.kkone_docs import fetch_docs_live

        row = dict(model_name='PixVerse-V7', model_type='video', notes='无端点说明')

        def response(payload=None, text=''):
            mock = Mock()
            mock.raise_for_status.return_value = None
            mock.json.return_value = payload
            mock.text = text
            return mock

        with patch('requests.get', side_effect=[response({'data': [row]}), RuntimeError('html down')]):
            with self.assertRaises(RuntimeError):
                fetch_docs_live()
        generic = ''.join(f'<section id="{name}"><p>通用说明</p></section>'
                          for name in ('overview', 'common', 'models', 'media', 'responses', 'errors'))
        with patch('requests.get', side_effect=[response({'data': [row]}), response(text=generic)]):
            with self.assertRaisesRegex(ValueError, '模型章节'):
                fetch_docs_live()

    def test_load_docs_keeps_previous_cache_when_fetch_fails(self):
        from core.kkone_docs import DOCS_CACHE_NAME, load_docs
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / DOCS_CACHE_NAME
            original = json.dumps({'fetched_at': 1, 'models': {'pixverse-v7': {'protocol': 'videos-json'}}},
                                  ensure_ascii=False)
            path.write_text(original, encoding='utf-8')
            messages = []

            def failing():
                raise RuntimeError('html down')

            result = load_docs(directory, failing, lambda message, level='info': messages.append((message, level)))
            self.assertEqual(result, {'pixverse-v7': {'protocol': 'videos-json'}})
            self.assertEqual(path.read_text(encoding='utf-8'), original)
            self.assertTrue(any(level == 'warning' for _, level in messages))

    def test_model_type_fallback_only_for_unknown_family_new_models(self):
        from core.model_catalog import DOCS_GENERATIONS_FAMILY, family_for
        known = ('MiniMax-H3', 'video-v2', 'video-v2-fast', 'video-v3', 'video-v3-480p',
                 'muse（按秒计费）', 'muse（按条计费）', 'vidu-720', 'wan-3-480', 'MAGI2-1080',
                 'happywan-s-720', 'happywan-720（按条计费）')
        new_models = ('kling4.5-480', 'kling4.5-1080')
        rows = [dict(model_name=name, model_type='video',
                     supported_ratios=['16:9', '9:16', '1:1'], supported_resolutions=['720p'],
                     duration=dict(min_seconds=4, max_seconds=20),
                     reference_limits=dict(images=dict(max=9), videos=dict(max=3), audios=dict(max=3)),
                     modes=dict(video_reference=True), notes='')
                for name in known + new_models]
        models = {name: _record_from_upstream(
            {'id': name, 'supported_endpoint_types': ['openai-video']}) for name in known + new_models}
        families = {name: family_for(name, models) for name in known}
        merged = merge_docs(models, parse_docs(rows))
        for name in known:
            with self.subTest(model=name):
                record = merged[name]
                self.assertNotIn('protocol', record)
                self.assertNotIn('docs_protocol', record)
                self.assertEqual(record['family'], families[name])
        for name in new_models:
            with self.subTest(model=name):
                record = merged[name]
                self.assertEqual(record['protocol'], 'video-generations')
                self.assertEqual(record['family'], DOCS_GENERATIONS_FAMILY)
                self.assertTrue(record['protocol_known'])
        # 已有家族即使 docs 显式声明协议也只留信息，不覆盖 protocol/protocol_known。
        notes = ('通过 JSON 的 model、prompt、duration、ratio、resolution、images、videos、audios 提交，'
                 '创建使用 POST /v1/videos。')
        explicit = [dict(model_name='happywan-s-720', model_type='video',
                         supported_ratios=['16:9', '9:16', '1:1'], supported_resolutions=['720p'],
                         duration=dict(min_seconds=4, max_seconds=20),
                         reference_limits=dict(images=dict(max=9), videos=dict(max=3), audios=dict(max=3)),
                         modes=dict(video_reference=True), notes=notes)]
        record = merge_docs({'happywan-s-720': _record_from_upstream(
            {'id': 'happywan-s-720', 'supported_endpoint_types': ['openai-video']})},
            parse_docs(explicit))['happywan-s-720']
        self.assertNotIn('protocol', record)
        self.assertEqual(record['docs_protocol'], 'videos-json')
        self.assertEqual(record['family'], 'happywan')
        self.assertTrue(record['protocol_known'])
        # 未知模型若没有完整 video 能力证据，不触发 model_type 兜底。
        unknown_row = dict(model_name='Mystery-Video', model_type='video', notes='')
        unknown = merge_docs({'Mystery-Video': _record_from_upstream(
            {'id': 'Mystery-Video', 'supported_endpoint_types': ['openai-video']})},
            parse_docs([unknown_row]))['Mystery-Video']
        self.assertNotIn('protocol', unknown)
        self.assertFalse(unknown['protocol_known'])

    def test_reference_video_rules_and_total_media_limits(self):
        from core.model_catalog import family_for, submission_block_reason
        notes = ('图片、视频和音频参考素材合计最多 70 个。\n'
                 '通过 JSON 的 model、prompt、duration、ratio、resolution、images、videos、audios 提交，'
                 '创建使用 POST /v1/videos，查询使用 GET /v1/videos/{task_id}。')
        rows = [
            dict(model_name='happywan-s-720', model_type='video',
                 supported_ratios=['16:9', '9:16', '1:1', '4:3', '3:4'],
                 supported_resolutions=['720p'], duration=dict(min_seconds=4, max_seconds=45),
                 reference_limits=dict(images=dict(max=50), videos=dict(max=10), audios=dict(max=10)),
                 modes=dict(video_reference=True),
                 reference_video_rules=dict(max_total_reference_seconds=None,
                                            sum_reference_durations=True,
                                            notes='上游按所有参考视频时长之和额外计费。每段参考视频时长不得超过本次输出时长。'),
                 notes=notes),
            dict(model_name='PixVerse-V7', model_type='video',
                 supported_ratios=['16:9', '9:16', '4:3', '3:4', '1:1', '21:9'],
                 supported_resolutions=['720p'], duration=dict(min_seconds=3, max_seconds=60),
                 reference_limits=dict(images=dict(max=30), videos=dict(max=5), audios=dict(max=5)),
                 modes=dict(video_reference=True),
                 reference_video_rules=dict(max_total_reference_seconds=30,
                                            sum_reference_durations=True,
                                            notes='参考视频合计最多 30 秒。'),
                 notes=('参考素材合计最多 40 个。通过 JSON 的 model、prompt、duration、ratio、'
                        'resolution、images、videos、audios 提交，创建使用 POST /v1/videos。')),
        ]
        parsed = parse_docs(rows)
        hw = parsed[docs_key('happywan-s-720')]
        self.assertTrue(hw['reference_sum_billing'])
        self.assertTrue(hw['reference_video_within_output'])
        self.assertEqual(hw['max_total_media'], 70)
        pix = parsed[docs_key('PixVerse-V7')]
        self.assertEqual(pix['max_total_reference_seconds'], 30)
        self.assertTrue(pix['reference_sum_billing'])
        self.assertEqual(pix['max_total_media'], 40)
        self.assertNotIn('reference_video_within_output', pix)
        models = {row['model_name']: _record_from_upstream(
            {'id': row['model_name'], 'supported_endpoint_types': ['openai-video']}) for row in rows}
        merged = merge_docs(models, parsed)
        caps = capabilities_for('happywan-s-720', merged)
        self.assertTrue(caps['reference_sum_billing'])
        self.assertTrue(caps['reference_video_within_output'])
        self.assertEqual(caps['max_total_media'], 70)
        self.assertIsNone(caps['max_total_reference_seconds'])
        pix_caps = capabilities_for('PixVerse-V7', merged)
        self.assertTrue(pix_caps['reference_sum_billing'])
        self.assertEqual(pix_caps['max_total_reference_seconds'], 30)
        self.assertEqual(pix_caps['max_total_media'], 40)
        self.assertFalse(pix_caps['reference_video_within_output'])
        images = ['https://reference.invalid/product.png']
        videos = ['https://reference.invalid/reference.mp4']
        # 每段参考视频不能超过输出时长：happywan-s-720 阻止，拿不到时长时跳过。
        with self.assertRaisesRegex(ValueError, '每段参考视频时长不能超过本次输出时长'):
            build_payload('happywan-s-720', '复刻商品镜头', images, videos,
                          dict(duration=5, ratio='9:16', resolution='720p'), merged,
                          video_durations=[8])
        endpoint, payload = build_payload(
            'happywan-s-720', '复刻商品镜头', images, videos,
            dict(duration=8, ratio='9:16', resolution='720p'), merged, video_durations=[8])
        self.assertEqual(endpoint, '/videos')
        self.assertEqual(payload['duration'], 8)
        # 规则未要求每段≤输出时长的模型不因参考视频较长而阻塞（合计 30 秒内）。
        endpoint, _ = build_payload(
            'PixVerse-V7', '复刻商品镜头', images, videos,
            dict(duration=5, ratio='9:16', resolution='720p'), merged, video_durations=[30])
        self.assertEqual(endpoint, '/videos')
        # max_total_reference_seconds：合计超过 30 秒拒绝，30 秒通过，多段求和。
        with self.assertRaisesRegex(ValueError, '参考视频合计时长不能超过 30 秒（当前 30.1 秒）'):
            build_payload('PixVerse-V7', '复刻商品镜头', images, videos,
                          dict(duration=8, ratio='9:16', resolution='720p'), merged,
                          video_durations=[30.1])
        # 条数与参考视频数量不一致按「无法读取时长」拒绝（fail-closed）。
        with self.assertRaisesRegex(ValueError, '无法读取参考视频时长，未能校验时长限制'):
            build_payload('PixVerse-V7', '复刻商品镜头', images, videos,
                          dict(duration=8, ratio='9:16', resolution='720p'), merged,
                          video_durations=[20, 15])
        # 多段参考视频（video_count=2）按合计时长求和。
        from core.replica_capabilities import _check_reference_video_durations
        with self.assertRaisesRegex(ValueError, '参考视频合计时长不能超过 30 秒（当前 35 秒）'):
            _check_reference_video_durations('PixVerse-V7', pix_caps, 8, [20, 15], video_count=2)
        # max_total_reference_seconds 为 None 的模型不因合计时长拦阻（仍校验单段≤输出）。
        endpoint, _ = build_payload(
            'happywan-s-720', '复刻商品镜头', images, videos,
            dict(duration=45, ratio='9:16', resolution='720p'), merged, video_durations=[20])
        self.assertEqual(endpoint, '/videos')
        pix_project = dict(model='PixVerse-V7', prompt='复刻商品镜头', duration=8, ratio='9:16',
                           resolution='720p', reference_video_path='local-reference.mp4',
                           product_images=['local-product.png'])
        self.assertTrue(validate_project(pix_project, merged, check_files=False, video_durations=[30])['enabled'])
        with self.assertRaisesRegex(ValueError, '参考视频合计时长不能超过 30 秒（当前 60 秒）'):
            validate_project(pix_project, merged, check_files=False, video_durations=[60])
        # 合计素材上限越界报中文错误。
        tight = deepcopy(merged)
        tight['happywan-s-720']['max_total_media'] = 2
        with self.assertRaisesRegex(ValueError, '参考素材.*合计最多 2 个，当前为 3 个'):
            build_payload('happywan-s-720', '复刻商品镜头', images, videos,
                          dict(duration=5, ratio='9:16', resolution='720p'), tight,
                          audio_urls=['https://reference.invalid/a.wav'], video_durations=[5])
        # validate_project 同样校验时长与合计上限。
        project = dict(model='happywan-s-720', prompt='复刻商品镜头', duration=5, ratio='9:16',
                       resolution='720p', reference_video_path='local-reference.mp4',
                       product_images=['local-product.png'])
        with self.assertRaisesRegex(ValueError, '每段参考视频时长不能超过本次输出时长'):
            validate_project(project, merged, check_files=False, video_durations=[8])
        caps = validate_project(project, merged, check_files=False, video_durations=[5])
        self.assertTrue(caps['enabled'])
        tight_project = dict(project, product_images=['a.png', 'b.png'])
        tight['happywan-s-720']['max_total_media'] = 2
        with self.assertRaisesRegex(ValueError, '参考素材.*合计最多 2 个，当前为 3 个'):
            validate_project(tight_project, tight, check_files=False)
        # 声明了时长规则却读不到时长：不得静默放行（fail-closed）。
        from unittest.mock import patch
        with patch('core.replica_director.probe_duration', return_value=0.0):
            with self.assertRaisesRegex(ValueError, '无法读取参考视频时长，未能校验时长限制'):
                validate_project(project, merged, check_files=True)
        with patch('core.replica_director.probe_duration', return_value=8.0):
            with self.assertRaisesRegex(ValueError, '每段参考视频时长不能超过本次输出时长'):
                validate_project(dict(project, duration=5), merged, check_files=True)
        # 英文界面下错误文案走 tr 映射。
        from core.i18n import set_language
        try:
            set_language('en-US')
            with self.assertRaisesRegex(ValueError, 'Total reference video duration must not exceed 30s'):
                build_payload('PixVerse-V7', '复刻商品镜头', images, videos,
                              dict(duration=8, ratio='9:16', resolution='720p'), merged,
                              video_durations=[60])
            with self.assertRaisesRegex(ValueError, 'reference media .* limited to 2; currently 3'):
                build_payload('happywan-s-720', '复刻商品镜头', images, videos,
                              dict(duration=5, ratio='9:16', resolution='720p'), tight,
                              audio_urls=['https://reference.invalid/a.wav'], video_durations=[5])
        finally:
            set_language('zh-CN')

    def test_duration_parameter_boundaries_fail_closed_for_rule_models(self):
        from core.i18n import set_language
        from unittest.mock import patch
        snapshot = happywan_catalog()
        snapshot.update(docs_json_catalog())
        images = ['https://reference.invalid/product.png']
        videos = ['https://reference.invalid/reference.mp4']
        params = dict(duration=8, ratio='9:16', resolution='720p')
        invalid = (None, [], [0], ['bad'], [float('nan')], [-5], [float('inf')],
                   [8, 8], [True])
        for model in ('happywan-s-720', 'PixVerse-V7'):
            for value in invalid:
                with self.subTest(model=model, value=value):
                    with self.assertRaisesRegex(ValueError, '无法读取参考视频时长，未能校验时长限制'):
                        build_payload(model, '复刻商品镜头', images, videos, params, snapshot,
                                      video_durations=value)
        # 合法正数通过。
        for model in ('happywan-s-720', 'PixVerse-V7'):
            endpoint, _ = build_payload(model, '复刻商品镜头', images, videos, params, snapshot,
                                        video_durations=[8])
            self.assertEqual(endpoint, '/videos')
        # 未声明规则的模型保持原行为：不传时长也能生成请求体。
        endpoint, _ = build_payload('video-v3', '复刻商品镜头', images, videos,
                                    dict(duration=5, ratio='16:9', resolution='720p'),
                                    directory('video-v3'))
        self.assertEqual(endpoint, '/video/generations')
        # validate_project：[] 视为未提供，check_files=True 重新探测；check_files=False 拒绝。
        from PyQt5.QtGui import QImage
        import imageio_ffmpeg
        with tempfile.TemporaryDirectory() as directory_path:
            video_path = Path(directory_path) / 'reference.mp4'
            writer = imageio_ffmpeg.write_frames(
                str(video_path), (64, 64), fps=5, codec='libx264',
                pix_fmt_in='rgb24', pix_fmt_out='yuv420p', macro_block_size=1)
            writer.send(None)
            frame = bytes([0, 0, 0]) * (64 * 64)
            for _ in range(10):
                writer.send(frame)
            writer.close()
            image_path = Path(directory_path) / 'product.png'
            image = QImage(32, 32, QImage.Format_RGB32)
            image.fill(0xFFFFFFFF)
            self.assertTrue(image.save(str(image_path)))
            project = dict(model='happywan-s-720', prompt='复刻商品镜头', duration=8, ratio='9:16',
                           resolution='720p', reference_video_path=str(video_path),
                           product_images=[str(image_path)])
            with patch('core.replica_director.probe_duration', return_value=8.0) as probe:
                caps = validate_project(project, snapshot, check_files=True, video_durations=[])
            self.assertTrue(caps['enabled'])
            self.assertEqual(probe.call_count, 1)
            with self.assertRaisesRegex(ValueError, '无法读取参考视频时长，未能校验时长限制'):
                validate_project(project, snapshot, check_files=False, video_durations=[])
            with self.assertRaisesRegex(ValueError, '无法读取参考视频时长，未能校验时长限制'):
                validate_project(project, snapshot, check_files=False, video_durations=None)
        # 英文界面下探测失败文案同步翻译。
        try:
            set_language('en-US')
            with self.assertRaisesRegex(ValueError, 'Unable to read the reference video duration'):
                build_payload('happywan-s-720', '复刻商品镜头', images, videos, params, snapshot,
                              video_durations=[0])
        finally:
            set_language('zh-CN')

    def test_duration_probe_works_without_system_ffprobe_or_ffmpeg(self):
        from unittest.mock import patch
        import imageio_ffmpeg
        from core.replica_director import probe_duration
        with tempfile.TemporaryDirectory() as directory_path:
            path = Path(directory_path) / 'reference.mp4'
            writer = imageio_ffmpeg.write_frames(
                str(path), (64, 64), fps=5, codec='libx264',
                pix_fmt_in='rgb24', pix_fmt_out='yuv420p', macro_block_size=1)
            writer.send(None)
            frame = bytes([0, 0, 0]) * (64 * 64)
            for _ in range(10):
                writer.send(frame)
            writer.close()
            # 屏蔽 PATH 中的 ffprobe/ffmpeg：仍应通过 imageio_ffmpeg 自带 ffmpeg 读出时长。
            with patch('core.replica_director.shutil.which', return_value=None):
                self.assertGreater(probe_duration(str(path)), 0.0)
                for model, resolution in (('happywan-s-720', '720p'), ('PixVerse-V7', '720p')):
                    snapshot = happywan_catalog()
                    snapshot.update(docs_json_catalog())
                    image_path = Path(directory_path) / 'product.png'
                    from PyQt5.QtGui import QImage
                    image = QImage(32, 32, QImage.Format_RGB32)
                    image.fill(0xFFFFFFFF)
                    self.assertTrue(image.save(str(image_path)))
                    project = dict(model=model, prompt='复刻商品镜头', duration=8, ratio='9:16',
                                   resolution=resolution, reference_video_path=str(path),
                                   product_images=[str(image_path)])
                    caps = validate_project(project, snapshot, check_files=True)
                    self.assertTrue(caps['enabled'], caps['reason'])

    def test_imageio_ffmpeg_is_pinned_and_collected_by_packaging(self):
        root = Path(__file__).resolve().parent.parent
        requirements = (root / 'requirements.txt').read_text(encoding='utf-8')
        self.assertRegex(requirements, r'(?m)^imageio-ffmpeg==\d+\.\d+\.\d+$')
        for name in ('packaging/build_release.py', 'packaging/build_macos.py'):
            text = (root / name).read_text(encoding='utf-8')
            self.assertIn("'--collect-all', 'imageio_ffmpeg'", text, name)

    def test_duration_failure_message_distinguishes_missing_probe_component(self):
        from unittest.mock import patch
        from core.replica_director import duration_failure_message
        snapshot = happywan_catalog()
        project = dict(model='happywan-s-720', prompt='复刻商品镜头', duration=8, ratio='9:16',
                       resolution='720p', reference_video_path='local-reference.mp4',
                       product_images=['local-product.png'])
        with patch('core.replica_director._ffprobe_binary', return_value=None), \
                patch('core.replica_director._ffmpeg_binary', return_value=None), \
                patch('core.replica_director.probe_duration', return_value=0.0):
            self.assertIn('缺少视频时长检测组件', duration_failure_message())
            self.assertIn('ffmpeg/ffprobe', duration_failure_message())
            with self.assertRaisesRegex(ValueError, '本机缺少视频时长检测组件'):
                validate_project(project, snapshot, check_files=True)


if __name__ == '__main__':
    unittest.main()
