"""Capability metadata from docs.kkone.vip merged into the /v1/models catalog."""
import json
import os
import re
import time
import unicodedata
from pathlib import Path

from .model_catalog import DOCS_VIDEO_FAMILY

DOCS_MODELS_URL = 'https://docs.kkone.vip/api/models'
DOCS_CACHE_NAME = 'docs_models_cache.json'


def docs_key(name):
    return unicodedata.normalize('NFKC', str(name or '')).strip().casefold()


def fetch_docs_live(timeout=20):
    import requests
    response = requests.get(DOCS_MODELS_URL, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get('data'), list):
        raise ValueError('能力文档结构无效')
    return payload['data']


def _docs_protocol(row):
    """Parse the wire protocol from docs notes instead of model names."""
    notes = str(row.get('notes') or '')
    if 'POST /v1/video/generations' in notes:
        return 'video-generations'
    fields = ('duration', 'ratio', 'resolution', 'images', 'videos', 'audios')
    if 'POST /v1/videos' in notes and all(re.search(r'\b%s\b' % field, notes) for field in fields):
        return 'videos-json'
    return ''


def _prompt_limit(row):
    match = re.search(r'提示词最多\s*(\d+)\s*字', str(row.get('notes') or ''))
    return int(match.group(1)) if match else None


def parse_docs(rows):
    result = {}
    for row in rows or []:
        if not isinstance(row, dict) or not isinstance(row.get('model_name'), str):
            continue
        item = {}
        ratios = row.get('supported_ratios')
        if isinstance(ratios, list) and ratios:
            item['ratios'] = [str(v) for v in ratios]
        res = row.get('supported_resolutions')
        if isinstance(res, list) and res:
            item['resolutions'] = [str(v) for v in res]
        duration = row.get('duration') or {}
        low, high = duration.get('min_seconds'), duration.get('max_seconds')
        if type(low) is int and type(high) is int and 0 < low <= high:
            item['durations'] = list(range(low, high + 1))
        limits = row.get('reference_limits') or {}
        for kind, field in (('images', 'max_images'), ('videos', 'max_videos'), ('audios', 'max_audios')):
            value = (limits.get(kind) or {}).get('max') if isinstance(limits.get(kind), dict) else None
            if type(value) is int and value >= 0:
                item[field] = value
        modes = row.get('modes') or {}
        if isinstance(modes, dict) and isinstance(modes.get('video_reference'), bool):
            item['video_reference'] = modes['video_reference']
        limit = _prompt_limit(row)
        if limit:
            item['prompt_limit'] = limit
        protocol = _docs_protocol(row)
        if protocol:
            item['protocol'] = protocol
        result[docs_key(row['model_name'])] = item
    return result


def load_docs(directory, fetcher=None, log=None):
    """Fetch and cache docs capabilities; on failure keep the previous cache."""
    path = Path(directory) / DOCS_CACHE_NAME
    if fetcher is not None:
        try:
            parsed = parse_docs(fetcher())
            if parsed:
                temp = path.with_suffix('.tmp')
                temp.write_text(json.dumps({'fetched_at': time.time(), 'models': parsed},
                                           ensure_ascii=False), encoding='utf-8')
                os.replace(temp, path)
                return parsed
        except Exception as error:
            if log:
                log(f'能力文档同步失败，保留旧缓存：{type(error).__name__}', 'warning')
    try:
        models = json.loads(path.read_text(encoding='utf-8')).get('models')
        return models if isinstance(models, dict) else {}
    except Exception:
        return {}


def merge_docs(models, docs):
    """Overlay documented capabilities onto models that /v1/models actually offers."""
    for model_id, record in models.items():
        item = docs.get(docs_key(model_id)) or docs.get(docs_key(re.sub(r'-pack$', '', model_id)))
        if not item:
            continue
        confirmed = set(record.get('capability_fields') or [])
        for field in ('ratios', 'resolutions', 'durations', 'max_images', 'max_videos', 'max_audios'):
            if field in item:
                record[field] = item[field]
                confirmed.add(field)
        record['capability_fields'] = sorted(confirmed)
        if 'video_reference' in item:
            record['video_reference'] = item['video_reference']
            record['video_reference_status'] = 'confirmed'
        if item.get('prompt_limit'):
            record['prompt_limit'] = item['prompt_limit']
        if item.get('protocol'):
            record['protocol'] = item['protocol']
            # Docs-confirmed wire protocol: unknown-name video models join the
            # shared JSON /v1/videos family instead of needing a name rule.
            if item['protocol'] == 'videos-json' and record.get('kind') == 'video':
                if not record.get('family'):
                    record['family'] = DOCS_VIDEO_FAMILY
                record['protocol_known'] = True
        record['capability_source'] = 'docs'
    return models
