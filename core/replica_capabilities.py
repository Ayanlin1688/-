"""Reference-video contracts used only by the native replica workflow.

Models are selected from the current line's catalog. These helpers never add
models to that catalog or change existing video-creation request contracts.
"""

import json
import math
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit

from .i18n import tr
from .model_catalog import DOCS_VIDEO_FAMILY, family_for
from .model_parameters import generation_fields
from .replica_director import compile_prompt, duration_failure_text
from .replica_prompt import compose_prompt, validate_prompt
from .video_capabilities import apply_catalog_capabilities, capabilities, output_size, validate_media_file


MAX_PRODUCT_IMAGES = 6
MAX_IMAGE_BYTES = 20 * 1024 * 1024
_FAMILIES = {'MiniMax-H3', 'video-v2', 'video-v3', 'happywan', DOCS_VIDEO_FAMILY}
_DOCS_JSON_FAMILIES = {'happywan', DOCS_VIDEO_FAMILY}
_IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}
_CONFIRMED_FIELDS = {'durations', 'ratios', 'resolutions', 'max_images', 'max_videos', 'max_audios'}
_MODEL_RULES = {
    'minimax-h3': 'h3',
    'video-v2': 'v2',
    'video-v2-480p(按秒计费)': 'v2',
    'video-v2-480p(按条计费)': 'v2',
    'video-v2-720p': 'v2',
    'video-v2-特价版': 'v2',
    'video-v2-fast': 'v2',
    'video-v3': 'v3',
    'video-v3-480p': 'v3',
    'video-v3-720p(按条计费)': 'v3',
    'video-v3-flash-480p': 'flash',
    'video-v3-flash-720p': 'flash',
    'wan-3-480': 'v3-wan480',
    'wan3-720': 'v3-wan',
    'wan3.0-480(按条计费)': 'v3-wan',
    'wan3.0-720(按条计费)': 'v3-wan',
    'magi2-1080': 'v3',
    'video-v3-特价版': 'v3-special',
    'muse(按条计费)': 'muse-clip',
    'v3-special': 'v3-special',
    'muse-clip': 'muse-clip',
    'seedance-2.5': 'conditional',
    'seedance2.5': 'conditional',
    'sd-2.5': 'conditional',
    'sd2.5': 'conditional',
}


# Docs-confirmed replica matrix: durations and image/video/audio limits.
_REPLICA_MATRIX = {
    'v2': dict(durations=tuple(range(4, 16))),
    'v2-special': dict(durations=tuple(range(2, 16))),
    'v3': dict(durations=tuple(range(5, 31))),
    'v3-special': dict(durations=tuple(range(2, 31)), max_images=10, max_videos=5, max_audios=5),
    'muse-clip': dict(durations=(10,), max_images=10, max_videos=10, max_audios=10),
}


def _model_rule(model):
    name = unicodedata.normalize('NFKC', str(model or '')).strip().casefold()
    rule = _MODEL_RULES.get(name, '')
    if not rule and re.match(r'^happywan(?:$|[-_(])', name):
        return 'happywan'
    return rule


def _complete_capability_fields(record):
    """Docs 六项能力字段是否齐全（HappyWan 等按 docs 自动入列的家族用）。"""
    detail = record.get('capabilities')
    detail = detail if isinstance(detail, dict) else {}
    fields = record.get('capability_fields') or ()
    confirmed = {key for key in fields if isinstance(key, str)} if isinstance(fields, (list, tuple, set)) else set()
    if not (_CONFIRMED_FIELDS.issubset(detail) or _CONFIRMED_FIELDS.issubset(confirmed)):
        return False
    values = dict(record, **detail)
    if any(not isinstance(values.get(key), (list, tuple)) or not values[key]
           for key in ('durations', 'ratios', 'resolutions')):
        return False
    if any(type(values.get(key)) is not int or values[key] < 0
           for key in ('max_images', 'max_videos', 'max_audios')):
        return False
    return True


def _confirmed_metadata(record):
    detail = record.get('capabilities')
    detail = detail if isinstance(detail, dict) else {}
    fields = record.get('capability_fields') or ()
    confirmed = {key for key in fields if isinstance(key, str)} if isinstance(fields, (list, tuple, set)) else set()
    explicit = _CONFIRMED_FIELDS.issubset(detail)
    if not explicit and not _CONFIRMED_FIELDS.issubset(confirmed):
        return None
    values = dict(record, **detail)
    if any(not isinstance(values.get(key), (list, tuple)) or not values[key]
           for key in ('durations', 'ratios', 'resolutions')):
        return None
    if any(type(value) is not int or value < 1 for value in values['durations']):
        return None
    if any(not isinstance(value, str) or value not in ('16:9', '9:16', '1:1')
           for value in values['ratios']):
        return None
    if any(value not in ('480p', '720p', '1080p', '2K', '4K') for value in values['resolutions']):
        return None
    if any(type(values.get(key)) is not int or values[key] < 0
           for key in ('max_images', 'max_videos', 'max_audios')):
        return None
    for key in ('audio', 'seed'):
        values[key] = (key in detail or key in confirmed) and values.get(key) is True
    return values


def _snapshot(catalog):
    value = catalog.snapshot() if hasattr(catalog, 'snapshot') else catalog
    return value if isinstance(value, dict) else {}


def capabilities_for(model, catalog=None):
    """Return verified form values and whether this model can use a video."""
    model = str(model or '')
    snapshot = _snapshot(catalog)
    record = snapshot.get(model, {})
    record = record if isinstance(record, dict) else {}
    rule = _model_rule(model)
    family = 'video-v3' if rule == 'v3-wan480' else family_for(model, snapshot)
    happywan_incomplete = False
    if rule == 'happywan' or (not rule and family in _DOCS_JSON_FAMILIES):
        # docs 驱动的 JSON /v1/videos 家族（HappyWan 与未知名称的新模型）：
        # 以 docs 的 video_reference === true 为入列判据；能力字段不齐时
        # 不猜参数，保留可见但禁用并给出待确认原因。
        if family not in _DOCS_JSON_FAMILIES or record.get('video_reference') is not True \
                or record.get('protocol_known') is False:
            rule = ''
        else:
            if not _complete_capability_fields(record):
                happywan_incomplete = True
            rule = 'happywan' if family == 'happywan' else 'docs-json'
    # Future documentation-backed video models enter the replica list from
    # the same confirmed video_reference signal instead of another name map.
    elif not rule and family in _FAMILIES and record.get('video_reference') is True \
            and record.get('protocol_known') is not False:
        rule = ('h3' if family == 'MiniMax-H3' else 'v2' if family == 'video-v2'
                else 'happywan' if family == 'happywan' else 'v3')
    if rule and family in _FAMILIES:
        result = capabilities(model, snapshot)
    else:
        result = dict(durations=(), default_duration=0, quick_presets=(), ratios=(),
                      resolutions=(), output_sizes={}, max_images=0, max_videos=0,
                      max_audios=0, supports_audio=False, supports_seed=False,
                      source='unconfirmed')
    result.update(family=family, endpoint='/videos' if family in ('MiniMax-H3', 'happywan', DOCS_VIDEO_FAMILY)
                  else '/video/generations', enabled=False, visible=bool(rule), reason='')
    detail = record.get('capabilities')
    detail = detail if isinstance(detail, dict) else {}
    no_video = (not happywan_incomplete) and any(
        item.get(flag) is False for item in (record, detail)
        for flag in ('supports_video_reference', 'supports_reference_video', 'video_reference'))
    if (not happywan_incomplete) and any(item.get('max_videos') == 0 for item in (record, detail)):
        no_video = True
    pending_reference = (record.get('video_reference_status') == 'pending'
                         and record.get('video_reference') is None and not no_video)
    matrix_key = rule
    if rule == 'v2' and '特价版' in model:
        matrix_key = 'v2-special'
    override = _REPLICA_MATRIX.get(matrix_key)
    if override:
        result.update(override)
        durations = result['durations']
        result['default_duration'] = durations[0] if len(durations) == 1 else min(
            (value for value in durations if value >= 5), default=durations[0])
        result['quick_presets'] = tuple(value for value in (5, 10, 15, 30) if value in durations) or durations[:1]
    if rule in ('flash', 'v3-wan480', 'v3-wan'):
        result.update(max_images=10, max_videos=5, max_audios=5)
    if rule == 'v3-wan480':
        result.update(durations=tuple(range(5, 31)), default_duration=30,
                      quick_presets=(5, 10, 15, 30), resolutions=('480p',),
                      ratios=('16:9', '9:16', '1:1'),
                      supports_audio=False, supports_seed=False)
    if rule in ('v3', 'v3-special', 'v3-wan', 'v3-wan480', 'muse-clip'):
        # Docs limits/durations win over the replica defaults above.
        apply_catalog_capabilities(model, record, result)
    metadata = _confirmed_metadata(record) if rule == 'conditional' else None
    if metadata:
        for key in _CONFIRMED_FIELDS:
            result[key] = tuple(metadata[key]) if key in ('durations', 'ratios', 'resolutions') else metadata[key]
        result.update(default_duration=result['durations'][0],
                      quick_presets=tuple(result['durations'][:4]),
                      supports_audio=metadata.get('audio') is True,
                      supports_seed=metadata.get('seed') is True,
                      source='upstream')
    if unicodedata.normalize('NFKC', model).strip().casefold() == 'wan-3.0':
        result['reason'] = '该模型已不再支持，请重新选择模型'
    elif catalog is not None and (model not in snapshot or not record.get('available', True)):
        result['reason'] = '该模型当前不可用，请同步模型目录后重选'
    elif no_video:
        result.update(visible=False, max_videos=0,
                      reason='该模型仅支持参考图，不能用于视频复刻')
    elif happywan_incomplete:
        result['reason'] = '该模型能力参数待确认，暂不能用于爆款复刻'
    elif pending_reference:
        result['reason'] = '该模型视频参考能力待确认，暂不能用于爆款复刻'
    elif not rule or family not in _FAMILIES or record.get('protocol_known') is False:
        result['reason'] = '该模型协议待确认，暂不能用于爆款复刻'
    elif record.get('kind', 'video') != 'video':
        result['reason'] = '请选择支持视频参考的视频模型'
    else:
        # Explicit directory restrictions take precedence over family defaults.
        for kind in ('images', 'videos', 'audios'):
            key = 'max_' + kind
            value = detail.get(key, record.get(key))
            if type(value) is int and value >= 0:
                result[key] = min(result[key], value)
        if result['max_videos'] < 1:
            result['max_videos'] = 0
            result['visible'] = False
            result['reason'] = '该模型仅支持参考图，不能用于视频复刻'
        elif result['max_images'] < 1:
            result['visible'] = False
            result['reason'] = '该模型不支持商品参考图，不能用于视频复刻'
        elif rule == 'conditional' and metadata is None:
            result['reason'] = '该模型视频参考能力与参数协议待确认，暂不能用于爆款复刻'
        else:
            result['enabled'] = True
    if catalog is not None and (model not in snapshot or not record.get('available', True)
                                or record.get('kind', 'video') != 'video'):
        result['visible'] = False
    if '特价版' in model and not rule:
        result['reason'] = '该模型仅支持参考图，不能用于视频复刻'
    if rule != 'h3':
        result['output_sizes'] = {ratio: tuple(output_size(ratio, resolution)
                                              for resolution in result['resolutions'])
                                  for ratio in result['ratios']}
    result['max_product_images'] = min(MAX_PRODUCT_IMAGES, result['max_images'])
    # 参考视频规则与素材合计上限（docs 合并后的 record / capabilities 字段）：
    # 未知时保持 None / False，不阻塞提交。
    rules = {}
    for source in (record, detail):
        for key in ('max_total_reference_seconds', 'reference_sum_billing',
                    'max_total_media', 'reference_video_within_output'):
            if source.get(key) is not None:
                rules[key] = source[key]
    result.update(
        max_total_reference_seconds=rules.get('max_total_reference_seconds'),
        reference_sum_billing=rules.get('reference_sum_billing') is True,
        max_total_media=rules.get('max_total_media'),
        reference_video_within_output=rules.get('reference_video_within_output') is True,
    )
    return result


def replica_models(catalog):
    """List eligible IDs already returned by this line's model directory."""
    snapshot = _snapshot(catalog)
    return [model for model in snapshot if capabilities_for(model, snapshot)['enabled']]


def replica_model_records(catalog):
    """Keep unconfirmed directory entries visible with submission disabled."""
    records = {}
    for model, record in _snapshot(catalog).items():
        caps = capabilities_for(model, catalog)
        if not caps['visible']:
            continue
        entry = dict(record)
        entry.update(id=model, protocol_known=caps['enabled'],
                     resolutions=caps['resolutions'])
        if caps['reason']:
            entry['description'] = caps['reason']
        records[model] = entry
    return records


def _validate_parameters(model, params, caps):
    duration = params.get('duration')
    durations = caps['durations']
    if type(duration) is not int or duration not in durations:
        allowed = '、'.join(str(value) for value in durations)
        if durations and durations == tuple(range(durations[0], durations[-1] + 1)):
            allowed = f'{durations[0]}–{durations[-1]}'
        raise ValueError(f'{model} 时长必须是 {allowed} 秒的整数')
    if params.get('aspect_ratio') not in caps['ratios']:
        raise ValueError(f'{model} 比例必须为 {" / ".join(caps["ratios"])}')
    if params.get('resolution') not in caps['resolutions']:
        raise ValueError(f'{model} 分辨率必须为 {" / ".join(caps["resolutions"])}')


def _valid_urls(values, label, maximum):
    if not isinstance(values, (list, tuple)) or len(values) > maximum:
        raise ValueError(f'参考{label}数量超过模型上限（{maximum}）')
    urls = list(values)
    for value in urls:
        try:
            valid = isinstance(value, str) and urlsplit(value).scheme in ('http', 'https') and urlsplit(value).hostname
        except ValueError:
            valid = False
        if not valid:
            raise ValueError(f'参考{label}上传结果无效，请重新上传')
    return urls


def _check_media_total(model, caps, images, videos, audios):
    limit = caps.get('max_total_media')
    if type(limit) is not int or limit <= 0:
        return
    total = len(images) + len(videos) + len(audios)
    if total > limit:
        raise ValueError(tr('{model} 参考素材（图片+视频+音频）合计最多 {limit} 个，当前为 {total} 个').format(
            model=model, limit=limit, total=total))


def _positive_seconds(value):
    if type(value) not in (int, float) or isinstance(value, bool):
        return None
    try:
        if math.isfinite(value) and value > 0:
            return float(value)
    except (OverflowError, ValueError):
        return None
    return None


def _duration_rules_active(caps):
    total_limit = _positive_seconds(caps.get('max_total_reference_seconds'))
    within_output = bool(caps.get('reference_video_within_output'))
    return within_output or total_limit is not None, within_output, total_limit


def _check_reference_video_durations(model, caps, output_duration, video_durations, video_count=1):
    active, within_output, total_limit = _duration_rules_active(caps)
    if not active:
        return
    # 声明了时长规则的模型必须拿到与参考视频条数一致、有限且大于 0 的时长，
    # 否则无法完成校验：按 fail-closed 拒绝，而不是静默跳过。
    if not isinstance(video_durations, (list, tuple)) or len(video_durations) != video_count:
        raise ValueError(duration_failure_text())
    values = []
    for duration in video_durations:
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            raise ValueError(duration_failure_text())
        try:
            value = float(duration)
        except (OverflowError, ValueError):
            raise ValueError(duration_failure_text())
        if not math.isfinite(value) or value <= 0:
            raise ValueError(duration_failure_text())
        values.append(value)
    if within_output and type(output_duration) is int and output_duration > 0:
        for value in values:
            if value > output_duration + 1e-6:
                raise ValueError(tr(
                    '{model} 每段参考视频时长不能超过本次输出时长（{duration} 秒），'
                    '当前参考视频为 {seconds} 秒').format(
                        model=model, duration=output_duration, seconds=f'{value:g}'))
    if total_limit is not None:
        total = sum(values)
        if total > total_limit + 1e-6:
            raise ValueError(tr('参考视频合计时长不能超过 {limit} 秒（当前 {total} 秒）').format(
                limit=f'{total_limit:g}', total=f'{total:g}'))


def build_payload(model, prompt, image_urls, video_urls, params, catalog=None, audio_urls=None,
                  video_durations=None):
    """Validate the final prompt and return the endpoint plus HTTP JSON body."""
    caps = capabilities_for(model, catalog)
    if not caps['enabled']:
        raise ValueError(caps['reason'])
    prompt = validate_prompt(prompt, model)
    rule = _model_rule(model)
    image_limit = caps['max_images'] if rule == 'v3-wan480' else caps['max_product_images']
    images = _valid_urls(image_urls, '图片', image_limit)
    videos = _valid_urls(video_urls, '视频', caps['max_videos'])
    audios = _valid_urls(audio_urls or [], '音频', caps['max_audios'])
    if not images:
        raise ValueError('请至少添加 1 张商品图')
    if rule == 'v3-wan480' and not videos:
        raise ValueError('请添加 1–5 个参考视频')
    if rule != 'v3-wan480' and len(videos) != 1:
        raise ValueError('请添加 1 个参考视频')
    values = dict(params)
    values['aspect_ratio'] = values.get('aspect_ratio', values.get('ratio'))
    values.update(videos=videos, audios=audios)
    values.setdefault('generate_audio', False)
    _validate_parameters(model, values, caps)
    _check_media_total(model, caps, images, videos, audios)
    _check_reference_video_durations(model, caps, values['duration'], video_durations, len(videos))
    if rule in ('happywan', 'docs-json') or caps['family'] in _DOCS_JSON_FAMILIES:
        # docs 驱动的 JSON /v1/videos 协议：ratio/resolution/duration +
        # videos/audios，不注入 v3 的 bypass_face_check，也不做
        # aspect_ratio→ratio 改写。
        fields = generation_fields(model, values, len(images), catalog)
    elif rule == 'v3-wan480':
        return '/video/generations', dict(
            model=model, prompt=prompt, images=images, videos=videos, audios=audios,
            ratio=values['aspect_ratio'], duration=values['duration'],
            resolution=values['resolution'])
    elif rule == 'conditional':
        fields = dict(duration=values['duration'], ratio=values['aspect_ratio'],
                      resolution=values['resolution'], bypass_face_check=False,
                      videos=videos, audios=audios)
        if caps['supports_audio']:
            if type(values['generate_audio']) is not bool:
                raise ValueError(f'{model} generate_audio 必须是布尔值 true/false')
            fields['generate_audio'] = values['generate_audio']
        seed = values.get('seed', '')
        if caps['supports_seed'] and seed is not None and seed != '':
            if type(seed) is int:
                seed_value = seed
            elif isinstance(seed, str) and re.fullmatch(r'[0-9]+', seed.strip()):
                seed_value = int(seed.strip())
            else:
                raise ValueError(f'{model} seed 必须是 0–4294967295 的整数或留空')
            if not 0 <= seed_value <= 4294967295:
                raise ValueError(f'{model} seed 必须是 0–4294967295 的整数或留空')
            fields['seed'] = seed_value
    else:
        fields = generation_fields(model, values, len(images), catalog)
    if not caps['supports_audio']:
        fields.pop('generate_audio', None)
    if not caps['supports_seed']:
        fields.pop('seed', None)
    if caps['family'] in {'video-v2', 'video-v3'}:
        # This relay's reference-video endpoint uses ratio for both families.
        fields.pop('aspect_ratio', None)
        fields['ratio'] = values['aspect_ratio']
    payload = dict(model=model, prompt=prompt, images=images, **fields)
    return caps['endpoint'], payload


def product_images(project):
    """Accept repository records and stored JSON for local validation."""
    images = project.get('product_images')
    if images is None:
        try:
            images = json.loads(project.get('product_images_json') or '[]')
        except (TypeError, ValueError):
            images = None
    if not isinstance(images, (list, tuple)) or not all(isinstance(path, str) for path in images):
        raise ValueError('商品图记录无效，请重新添加')
    return list(images)


def validate_project(project, catalog=None, check_files=True, video_durations=None):
    """Validate local inputs before any upload or billable create request."""
    model = str(project.get('model') or '')
    caps = capabilities_for(model, catalog)
    if not caps['enabled']:
        raise ValueError(caps['reason'])
    images = product_images(project)
    if not 1 <= len(images) <= caps['max_product_images']:
        raise ValueError(f'请添加 1–{caps["max_product_images"]} 张商品图')
    reference = project.get('reference_video_path')
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError('请添加 1 个参考视频')
    _check_media_total(model, caps, images, ['reference'], [])
    duration_rules, _, _ = _duration_rules_active(caps)
    if duration_rules and (video_durations is None
                           or (isinstance(video_durations, (list, tuple)) and not video_durations)):
        video_durations = None
        if check_files:
            from .replica_director import probe_duration
            probed = probe_duration(reference)
            if probed > 0:
                video_durations = [probed]
        if video_durations is None:
            # 声明了时长规则却读不到时长：不得静默放行（fail-closed）。
            raise ValueError(duration_failure_text())
    prompt = compile_prompt(project.get('prompt'), len(images), model)
    params = dict(duration=project.get('duration'), aspect_ratio=project.get('ratio'),
                  resolution=project.get('resolution'), generate_audio=False)
    build_payload(model, prompt, ['https://reference.invalid/image'] * len(images),
                  ['https://reference.invalid/video'], params, catalog,
                  video_durations=video_durations)
    if check_files:
        validate_media_file(reference, 'videos')
        from PyQt5.QtGui import QImageReader
        for value in images:
            path = Path(value)
            if not path.is_file():
                raise ValueError('商品图不存在，请重新添加')
            if path.suffix.casefold() not in _IMAGE_EXTENSIONS:
                raise ValueError('商品图格式不支持，请使用 PNG、JPG 或 WEBP')
            if not 0 < path.stat().st_size <= MAX_IMAGE_BYTES:
                raise ValueError('商品图不能为空且不能超过 20MB')
            if not QImageReader(str(path)).canRead():
                raise ValueError('商品图无法读取，请重新选择有效图片')
    return caps
