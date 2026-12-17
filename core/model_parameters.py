"""Submission contract from https://image.kkone.vip/1/docs.html, checked 2026-09-11.

Only the existing text/image generation flows are exposed. No upload behavior lives here.
"""
import re
import unicodedata

from .model_catalog import (DOCS_GENERATIONS_FAMILY, DOCS_VIDEO_FAMILY, family_for,
                            options_for, _VIDEO_ENDPOINTS)

V3_MODELS = {
    'video-v3', 'video-v3-480p', 'video-v3-flash-480p', 'video-v3-flash-720p',
    'wan-3-480', 'video-v3-720P（按条计费）', 'video-v3-1080P（按条计费）',
    'muse', 'muse（按秒计费）', 'video-v3-480P（按条计费）',
    'video-v3-特价版', 'video-v3（限时低价渠道）', 'wan-3.0',
    'seedance-2.5', 'seedance2.5', 'sd-2.5', 'sd2.5',
}
GROK = 'grok-imagine-1.5-video'
H3 = 'MiniMax-H3'
MODELS = ['video-v1', 'video-v2', 'video-v2-fast', 'video-v3', H3, GROK]
H3_SIZES = {
    '16:9': ('864x480', '1376x768', '1920x1088'),
    '9:16': ('480x864', '768x1376', '1088x1920'),
    '1:1': ('640x640', '1024x1024', '1440x1440'),
    '2:3': ('544x800', '832x1248', '1184x1760'),
    '3:2': ('800x544', '1248x832', '1760x1184'),
    '3:4': ('576x736', '896x1184', '1248x1664'),
    '4:3': ('736x576', '1184x896', '1664x1248'),
    '21:9': ('992x416', '1568x672', '2208x960'),
}
H3_RESOLUTIONS = ('480p', '768p', '1080p', '2K', '4K')
BASE_RATIOS = ('16:9', '9:16', '1:1', '4:3', '3:4')


def _protocol_family(model, catalog=None):
    family = family_for(model, catalog)
    if family:
        return family
    name = unicodedata.normalize('NFKC', str(model or '')).strip().casefold()
    if (re.match(r'^video-v3(?:$|[-(])', name)
            or name in {'muse', 'muse(按秒计费)', 'wan-3.0', 'wan-3-480',
                        'seedance-2.5', 'seedance2.5', 'sd-2.5', 'sd2.5'}):
        return 'video-v3'
    return ''


def legacy_model_options(model):
    if model == 'video-v1':
        return dict(ratios=BASE_RATIOS, resolutions=(), durations=(5, 10, 15), audio=False, seed=False,
                    max_images=9, max_videos=0, max_audios=0)
    if model in {'video-v2', 'video-v2-fast'}:
        return dict(ratios=BASE_RATIOS + ('21:9',), resolutions=('480p', '720p', '1080p'), durations=(5, 10, 15), audio=True, seed=False,
                    max_images=9, max_videos=3, max_audios=3)
    if model in V3_MODELS:
        return dict(ratios=('16:9', '9:16', '1:1'), resolutions=('720p',), durations=tuple(range(4, 31)), audio=True, seed=True,
                    max_images=30, max_videos=10, max_audios=10)
    if model == H3:
        return dict(ratios=tuple(H3_SIZES), resolutions=H3_RESOLUTIONS, durations=tuple(range(4, 16)), audio=False, seed=False,
                    max_images=9, max_videos=3, max_audios=3)
    if model == GROK:
        return dict(ratios=BASE_RATIOS + ('2:3', '3:2'), resolutions=('480p', '720p', '1080p'), durations=tuple(range(1, 16)), audio=False, seed=False,
                    max_images=9, max_videos=0, max_audios=0)
    raise ValueError(f'不支持的模型：{model}')


def model_options(model, catalog=None):
    from .video_capabilities import capabilities
    family = _protocol_family(model, catalog)
    verified = family in ('MiniMax-H3', 'video-v2', 'video-v3', 'happywan', DOCS_VIDEO_FAMILY,
                          DOCS_GENERATIONS_FAMILY)
    if catalog is None:
        if not verified:
            return legacy_model_options(model)
        options = {}
    else:
        snapshot = catalog.snapshot() if hasattr(catalog, 'snapshot') else catalog
        options = options_for(model, snapshot)
        record = snapshot.get(model) if isinstance(snapshot, dict) else None
        options['available'] = bool(isinstance(record, dict) and record.get('available', True))
        options['kind'] = record.get('kind', 'unknown') if isinstance(record, dict) else 'unknown'
        endpoints = (record or {}).get('supported_endpoint_types') or ()
        advertised_protocol = family in ('video-v1', GROK) and bool(
            {str(item).strip().lower() for item in endpoints} & _VIDEO_ENDPOINTS)
        verified = verified or advertised_protocol
    if verified:
        caps = capabilities(model, catalog)
        options.update({key: caps[key] for key in ('ratios', 'resolutions', 'durations', 'max_images', 'max_videos', 'max_audios')})
        options.update(audio=caps['supports_audio'], seed=caps['supports_seed'], protocol_known=True)
    elif catalog is not None and not family and options.get('kind') == 'video':
        # Provider metadata may populate the visible parameter panel for an
        # unknown video model, but endpoint advertisement alone does not
        # establish a safe submission protocol.
        caps = capabilities(model, catalog)
        options.update({key: caps[key] for key in ('ratios', 'resolutions', 'durations', 'max_images', 'max_videos', 'max_audios')})
        options.update(audio=caps['supports_audio'], seed=caps['supports_seed'], protocol_known=False)
    return options


def h3_size(ratio, resolution):
    if ratio not in H3_SIZES or resolution not in H3_RESOLUTIONS:
        raise ValueError(f'H3 不支持比例/分辨率组合：{ratio} + {resolution}')
    return resolution if resolution in ('2K', '4K') else H3_SIZES[ratio][H3_RESOLUTIONS.index(resolution)]


def generation_fields(model, params, image_count, catalog=None):
    """Validate internal UI values and return only fields accepted by this model."""
    options = model_options(model, catalog)
    if options.get('available') is False:
        raise ValueError(f'模型 {model} 不在当前可用模型目录中')
    if options.get('kind') not in (None, 'video'):
        raise ValueError(f'模型 {model} 不是视频模型，无法提交视频任务')
    if options.get('protocol_known') is False:
        raise ValueError(f'模型 {model} 的提交协议尚未确认，无法安全提交')
    family = _protocol_family(model, catalog)
    duration = params.get('duration')
    ratio = params.get('aspect_ratio')
    resolution = params.get('resolution')
    if type(duration) is not int or duration not in options['durations']:
        durations = options['durations']
        if family in {'video-v1', 'video-v2'}:
            allowed = '5、10、15'
        elif len(durations) == 1:
            allowed = str(durations[0])
        elif durations == tuple(range(durations[0], durations[-1] + 1)):
            allowed = f'{durations[0]}–{durations[-1]}'
        else:
            allowed = '、'.join(str(value) for value in durations)
        raise ValueError(f'{model} duration/seconds 必须是 {allowed} 秒的整数，当前为 {duration!r}')
    if ratio not in options['ratios']:
        raise ValueError(f"{model} 比例必须为 {' / '.join(options['ratios'])}，当前为 {ratio!r}")
    if options['resolutions'] and resolution not in options['resolutions']:
        raise ValueError(f"{model} 分辨率必须为 {' / '.join(options['resolutions'])}，当前为 {resolution!r}")
    if image_count > options['max_images']:
        raise ValueError(f"{model} 最多支持 {options['max_images']} 张参考图，当前为 {image_count} 张")
    if family == GROK and image_count > 1 and resolution == '1080p':
        raise ValueError('Grok 多图仅支持 480p / 720p，请修改分辨率')
    if options['audio'] and type(params.get('generate_audio')) is not bool:
        raise ValueError(f'{model} generate_audio 必须是布尔值 true/false')
    media = {}
    for key, label in (('videos', '视频'), ('audios', '音频')):
        values = params.get(key) or []
        limit = options.get('max_' + key, 0)
        if not isinstance(values, (list, tuple)) or len(values) > limit:
            raise ValueError(f'{model} 参考{label}最多支持 {limit} 个，当前为 {len(values) if isinstance(values, (list, tuple)) else "无效"}')
        from urllib.parse import urlsplit
        if any(not isinstance(value, str) or urlsplit(value).scheme not in ('http', 'https') or not urlsplit(value).hostname for value in values):
            raise ValueError(f'参考{label}必须是有效的 HTTP/HTTPS 素材 URL')
        media[key] = list(values)
    if family == 'video-v1':
        return dict(duration=duration, aspect_ratio=ratio)
    if family == 'video-v2':
        fields = dict(duration=duration, aspect_ratio=ratio, resolution=resolution, **media)
        if options['audio']:
            fields['generate_audio'] = params['generate_audio']
        return fields
    if family in ('happywan', DOCS_VIDEO_FAMILY, DOCS_GENERATIONS_FAMILY):
        # docs 驱动的 JSON 视频协议字段：duration/ratio/resolution +
        # images/videos/audios，不注入 bypass_face_check / generate_audio / seed。
        return dict(duration=duration, ratio=ratio, resolution=resolution, **media)
    if family == 'video-v3':
        # The table marks bypass_face_check as required although the example omits it.
        # Send false explicitly; the application does not enable bypass behavior.
        fields = dict(duration=duration, ratio=ratio, resolution=resolution,
                      bypass_face_check=False, **media)
        if options['audio']:
            fields['generate_audio'] = params['generate_audio']
        seed = params.get('seed', '')
        if options['seed'] and seed is not None and seed != '':
            if type(seed) is int:
                value = seed
            elif isinstance(seed, str) and re.fullmatch(r'[0-9]+', seed.strip()):
                value = int(seed.strip())
            else:
                raise ValueError(f'{model} seed 必须是 0–4294967295 的整数或留空')
            if not 0 <= value <= 4294967295:
                raise ValueError(f'{model} seed 必须是 0–4294967295 的整数或留空')
            fields['seed'] = value
        return fields
    if family == H3:
        if not image_count and any(media.values()):
            raise ValueError('H3 参考视频/音频必须同时提供至少 1 张参考图')
        workflow = 'text-to-video'
        if image_count:
            # H3 uses a separate workflow for 2K/4K image references.  Keep
            # the aspect_ratio field below because the provider requires it
            # when size is expressed as 2K or 4K.
            workflow = 'cf-multi-reference' if resolution in ('2K', '4K') else 'multi-reference'
        fields = dict(workflow_id=workflow,
                      seconds=duration, size=h3_size(ratio, resolution))
        if media['videos']:
            fields['reference_videos'] = media['videos']
        if media['audios']:
            fields['reference_audios'] = media['audios']
        if resolution in ('2K', '4K'):
            fields['aspect_ratio'] = ratio
        return fields
    return dict(aspect_ratio=ratio, seconds=str(duration), resolution=resolution,
                **{key: value for key, value in media.items() if value})


def validate_task_parameters(model, prompt, params, image_count, catalog=None):
    try:
        fields = generation_fields(model, params, image_count, catalog)
        if not isinstance(prompt, str) or (not prompt.strip() and not (_protocol_family(model, catalog) == 'video-v1' and image_count)):
            raise ValueError('提示词必须是非空文本')
        return fields
    except ValueError as error:
        raise ValueError(f'参数校验失败：{error}') from error


def model_prompt(model, prompt, catalog=None):
    if _protocol_family(model, catalog) == 'video-v2':
        labels = {'图': 'Image', '视频': 'Video', '音频': 'Audio'}
        return re.sub(r'@参考(图|视频|音频)(\d+)', lambda match: '@' + labels[match[1]] + match[2], prompt)
    return prompt
