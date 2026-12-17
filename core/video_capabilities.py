"""Verified relay video limits, shared by the form and submission validation.

These limits describe provider capabilities; they never add models to a catalog.
"""
import logging
import re
import unicodedata

from .model_catalog import DOCS_GENERATIONS_FAMILY, DOCS_VIDEO_FAMILY, family_for
from .model_parameters import BASE_RATIOS, H3_SIZES

_LOG = logging.getLogger(__name__)


def output_size(ratio, resolution):
    """Use an even integer long side, keeping the requested short side."""
    short = {'480p': 480, '768p': 768, '720p': 720, '1080p': 1080,
             '2K': 2560, '4K': 3840}[resolution]
    width, height = (int(value) for value in ratio.split(':'))
    # Round the long side up to an even integer (480p portrait = 480x854).
    import math
    long = math.ceil(short * max(width, height) / min(width, height) / 2) * 2
    return f'{long}x{short}' if width >= height else f'{short}x{long}'


def _normalized_model_name(model):
    return unicodedata.normalize('NFKC', str(model or '')).strip().casefold()


def _is_v3_model(model, family):
    if family == 'video-v3':
        return True
    name = _normalized_model_name(model)
    return bool(
        re.match(r'^video-v3(?:$|[-(])', name)
        or name in {'muse', 'muse(按秒计费)', 'wan-3.0', 'wan-3-480',
                    'seedance-2.5', 'seedance2.5', 'sd-2.5', 'sd2.5'}
    )


def _v3_duration_options(model):
    name = _normalized_model_name(model)
    if name == 'muse(按秒计费)':
        return tuple(range(10, 41)), 10, (10, 20, 30, 40)
    if name == 'muse(按条计费)':
        return (10,), 10, (10,)
    if name.startswith(('wan3.0-480', 'wan3.0-720')) or name == 'video-v3-特价版':
        return tuple(range(2, 31)), 30, (5, 10, 15, 30)
    if name.startswith('vidu-720'):
        return tuple(range(2, 17)), 5, (5, 10, 15)
    if name in {'video-v3', 'wan-3-480'} or name.startswith('wan3-720'):
        return tuple(range(5, 31)), 30, (5, 10, 15, 30)
    if name == 'muse':
        return tuple(range(4, 11)), 8, (4, 6, 8, 10)
    return tuple(range(4, 31)), 30, (5, 10, 15, 30)


# Conservative fallback used only when docs/catalog metadata is missing.
# (durations, max_images, max_videos, max_audios); None keeps the family value.
_EXACT_FALLBACK = {
    'video-v2': (range(4, 16), None, None, None),
    'video-v2-特价版': (range(2, 16), None, None, None),
    'video-v3': (range(5, 31), None, None, None),
    'video-v3-特价版': (range(2, 31), None, None, None),
    'muse(按秒计费)': (range(10, 41), 4, 0, 0),
    'muse(按条计费)': ((10,), 10, 10, 10),
    'magi2-1080': (range(5, 31), 10, 3, 3),
}
_PREFIX_FALLBACK = (
    ('video-v2-fast', (range(4, 16), None, None, None)),
    ('wan-3-480', (range(5, 31), 10, 5, 5)),
    ('wan3.0-480', (range(2, 31), 10, 5, 5)),
    ('wan3.0-720', (range(2, 31), 10, 5, 5)),
    ('wan3-720', (range(5, 31), 10, 5, 5)),
    ('vidu-720', (range(2, 17), 10, 0, 3)),
)
_DOCS_FIELDS = ('durations', 'ratios', 'resolutions', 'max_images', 'max_videos', 'max_audios')


def fallback_limits(model):
    name = _normalized_model_name(model)
    value = _EXACT_FALLBACK.get(name)
    if value is None:
        value = next((item for prefix, item in _PREFIX_FALLBACK if name.startswith(prefix)), None)
    if value is None:
        return None
    durations, images, videos, audios = value
    return dict(durations=tuple(durations), max_images=images, max_videos=videos, max_audios=audios)


def docs_driven(model):
    name = _normalized_model_name(model)
    return bool(re.match(r'^(?:video-v3|wan-?3|muse|vidu|happywan)(?:$|[-_.(0-9])', name))


def _refresh_defaults(result, previous_default):
    durations = tuple(result['durations'])
    if previous_default in durations:
        result['default_duration'] = previous_default
    else:
        result['default_duration'] = durations[0] if len(durations) == 1 else min(
            (value for value in durations if value >= 5), default=durations[0])
    if durations == tuple(range(10, 41)):
        result['quick_presets'] = (10, 20, 30, 40)
        return
    result['quick_presets'] = tuple(value for value in (5, 10, 15, 30) if value in durations) or durations[:1]


def apply_catalog_capabilities(model, record, result):
    """Docs/catalog fields first, conservative per-model fallback only when missing."""
    previous = result.get('default_duration')
    before = tuple(result.get('durations') or ())
    confirmed = record.get('capability_fields') if isinstance(record, dict) else None
    confirmed = set(confirmed) if isinstance(confirmed, (list, tuple, set)) else set()
    from_docs = isinstance(record, dict) and record.get('capability_source') == 'docs'
    fallback = fallback_limits(model)
    if fallback:
        for key, value in fallback.items():
            if value is not None and key not in confirmed:
                result[key] = value
    family = record.get('family') if isinstance(record, dict) else ''
    if from_docs and (docs_driven(model) or family in ('happywan', DOCS_VIDEO_FAMILY, DOCS_GENERATIONS_FAMILY)
                      or _normalized_model_name(model).startswith('video-v2')):
        for key in _DOCS_FIELDS:
            if key not in confirmed:
                continue
            value = record.get(key)
            if key.startswith('max_'):
                if type(value) is int and value >= 0:
                    result[key] = value
            elif isinstance(value, (list, tuple)) and value:
                result[key] = tuple(int(v) for v in value) if key == 'durations' else tuple(str(v) for v in value)
    if result.get('durations') and tuple(result['durations']) != before:
        _refresh_defaults(result, previous)
    return result


def _v3_resolution(model):
    name = _normalized_model_name(model)
    if name.startswith('wan') and '480' in name:
        return ('480p',)
    if name in {'wan-3-480', 'video-v3-480p', 'video-v3-flash-480p'} or 'video-v3-480p' in name:
        return ('480p',)
    if 'video-v3-1080p' in name or name.startswith('magi2-1080'):
        return ('1080p',)
    return ('720p',)


def capabilities(model, catalog=None):
    model = str(model or '')
    family = family_for(model, catalog)
    snapshot = catalog.snapshot() if hasattr(catalog, 'snapshot') else catalog
    record = snapshot.get(model, {}) if isinstance(snapshot, dict) else {}
    if not isinstance(record, dict):
        record = {}

    def cap_value(name, fallback):
        value = record.get(name)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else fallback
    lower = model.lower()
    source = 'upstream'
    durations, default, presets = tuple(range(4, 16)), 5, (5, 10, 15)
    ratios, resolutions = BASE_RATIOS, ('720p',)
    limits, audio, seed = (9, 3, 3), False, False
    if family == 'MiniMax-H3' or (not family and lower.startswith('minimax-h3')):
        ratios, resolutions = tuple(H3_SIZES), ('768p', '1080p', '2K', '4K')
    elif family == 'video-v2' or (not family and re.match(r'^video-v2(?:$|[^0-9])', lower)):
        durations = (5, 10, 15)
        ratios, audio = BASE_RATIOS + ('21:9',), True
        resolutions = (('480p',) if '480p' in lower else ('720p',)
                       if any(value in lower for value in ('720p', 'fast', '特价'))
                       else ('480p', '720p', '1080p'))
    elif _is_v3_model(model, family):
        # Current upstream behavior accepts 4-30 seconds; the published docs
        # still say 4-29 and have not been updated. V3 SKU duration and
        # resolution differences are selected by their provider model ID.
        durations, default, presets = _v3_duration_options(model)
        ratios = ('16:9', '9:16', '1:1')
        if _normalized_model_name(model).startswith('magi2'):
            ratios = ('16:9', '9:16', '4:3', '3:4', '1:1', '21:9')
        resolutions = _v3_resolution(model)
        limits, audio, seed = (30, 10, 10), True, True
    elif family in ('video-v1', 'grok-imagine-1.5-video'):
        # Preserve the existing, separately verified legacy protocols.
        from .model_parameters import legacy_model_options
        legacy = legacy_model_options(family)
        durations, ratios = legacy['durations'], legacy['ratios']
        resolutions = legacy['resolutions'] or ('720p',)
        limits = (legacy['max_images'], 0, 0)
    elif family in ('happywan', DOCS_VIDEO_FAMILY, DOCS_GENERATIONS_FAMILY):
        # docs 驱动的 JSON 视频家族：时长/比例/分辨率/素材上限全部来自
        # docs 合并后的 record；缺失字段保持为空，由 replica 侧判「待确认」，
        # 不在这里猜默认值。
        durations = tuple(record.get('durations') or ())
        ratios = tuple(record.get('ratios') or ())
        resolutions = tuple(record.get('resolutions') or ())
        limits = (cap_value('max_images', 0), cap_value('max_videos', 0), cap_value('max_audios', 0))
        audio, seed = False, False
        if durations:
            default = 5 if 5 in durations else durations[0]
            presets = tuple(value for value in (5, 10, 15, 30) if value in durations) or durations[:1]
    elif re.search(r'veo|gemini', lower):
        # Keep the separate Gemini route's catalog options; OpenAI fallback
        # must not replace dimensions supplied for that protocol.
        ratios = tuple(record.get('ratios') or BASE_RATIOS)
        resolutions = tuple(record.get('resolutions') or ('720p',))
        durations = tuple(record.get('durations') or range(4, 16))
        limits = (cap_value('max_images', 3), 0, 0)
    elif record and record.get('kind') == 'video':
        # Unrecognized SKUs, including Wan when present in a live catalog, are
        # driven by that route's directory snapshot instead of a built-in name.
        durations = tuple(record.get('durations') or range(4, 16))
        ratios = tuple(record.get('ratios') or BASE_RATIOS)
        resolutions = tuple(record.get('resolutions') or ('720p',))
        limits = (cap_value('max_images', 9), cap_value('max_videos', 3), cap_value('max_audios', 3))
        audio = bool(record.get('audio', False))
        seed = bool(record.get('seed', False))
    else:
        source = 'fallback'
        _LOG.warning('未识别的视频模型，使用保守能力：%s', model)
    audio = audio and record.get('audio', True) is not False
    seed = seed and record.get('seed', True) is not False
    sizes = {ratio: tuple(res if 'x' in res else output_size(ratio, res) for res in resolutions) for ratio in ratios}
    if family == 'MiniMax-H3' or (not family and lower.startswith('minimax-h3')):
        sizes = {ratio: (values[1], values[2], '2K', '4K') for ratio, values in H3_SIZES.items()}
    result = dict(durations=durations, default_duration=default, quick_presets=presets,
                  ratios=ratios, resolutions=resolutions, output_sizes=sizes,
                  max_images=limits[0], max_videos=limits[1], max_audios=limits[2],
                  supports_audio=audio, supports_seed=seed, source=source)
    if family in ('video-v2', 'video-v3', 'happywan', DOCS_VIDEO_FAMILY, DOCS_GENERATIONS_FAMILY):
        before = (result['ratios'], result['resolutions'])
        apply_catalog_capabilities(model, record, result)
        if (result['ratios'], result['resolutions']) != before:
            result['output_sizes'] = {ratio: tuple(res if 'x' in res else output_size(ratio, res)
                                                   for res in result['resolutions'])
                                      for ratio in result['ratios']}
        if record.get('capability_source') == 'docs':
            result['source'] = 'docs'
    return result


def validate_media_file(path, kind):
    """Validate local media before opening a connection (URLs are handled elsewhere)."""
    from pathlib import Path
    if kind not in ('videos', 'audios'):
        raise ValueError('参考素材类型不支持')
    path = Path(path)
    extensions, limit = ({'.mp4', '.webm', '.mov'}, 200) if kind == 'videos' else (
        {'.mp3', '.wav', '.m4a', '.aac', '.ogg'}, 50)
    name = '视频' if kind == 'videos' else '音频'
    if not path.is_file():
        raise ValueError(f'参考{name}文件不存在，请重新选择')
    if path.suffix.lower() not in extensions:
        raise ValueError(f'参考{name}格式不支持，请重新选择')
    if path.stat().st_size == 0:
        raise ValueError(f'参考{name}文件为空，请重新选择')
    if path.stat().st_size > limit * 1024 * 1024:
        raise ValueError(f'参考{name}不能超过 {limit}MB')
    return str(path)
