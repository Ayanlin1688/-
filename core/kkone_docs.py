"""Capability metadata from docs.kkone.vip merged into the /v1/models catalog."""
import html
import json
import os
import re
import time
import unicodedata
from pathlib import Path

from .model_catalog import DOCS_GENERATIONS_FAMILY, DOCS_VIDEO_FAMILY, _base_family

DOCS_MODELS_URL = 'https://docs.kkone.vip/api/models'
DOCS_HTML_URL = 'https://docs.kkone.vip/docs.html'
DOCS_CACHE_NAME = 'docs_models_cache.json'
_GENERIC_SECTIONS = {'overview', 'codex-setup', 'common', 'flow', 'models',
                     'media', 'responses', 'errors'}
_CAPABILITY_EVIDENCE = ('durations', 'ratios', 'resolutions',
                        'max_images', 'max_videos', 'max_audios')


def docs_key(name):
    return unicodedata.normalize('NFKC', str(name or '')).strip().casefold()


def parse_docs_sections(html_text):
    """Return ``[(section_id, plain_text), ...]`` for docs.html ``<section>`` blocks."""
    sections = []
    pattern = re.compile(
        r'<section\b[^>]*\bid=["\']([^"\']+)["\'][^>]*>(.*?)</section>',
        re.S | re.I)
    for match in pattern.finditer(str(html_text or '')):
        section_id, body = match.groups()
        text = re.sub(r'<script\b.*?</script>', ' ', body, flags=re.S | re.I)
        text = re.sub(r'<style\b.*?</style>', ' ', text, flags=re.S | re.I)
        text = re.sub(r'<[^>]+>', ' ', text)
        text = re.sub(r'\s+', ' ', html.unescape(text)).strip()
        sections.append((section_id.strip().lower(), text))
    return sections


def _section_protocol(text):
    if re.search(r'POST\s+(?:https?://\S+)?/v1/videos(?:[\s`"\']|$)', text):
        return 'videos-json'
    if re.search(r'POST\s+(?:https?://\S+)?/v1/video/generations(?:[\s`"\']|$)', text):
        return 'video-generations'
    return ''


def apply_docs_html_protocols(rows, html_text):
    """Annotate rows with the wire protocol declared by their docs.html section.

    Notes may be trimmed to capability bullets; the per-model docs section keeps
    the authoritative ``POST /v1/videos`` / ``POST /v1/video/generations`` line.
    """
    sections = parse_docs_sections(html_text)
    model_sections = [(section_id, text) for section_id, text in sections
                      if section_id not in _GENERIC_SECTIONS]
    if not model_sections:
        raise ValueError('docs.html 未包含任何模型章节')
    annotated = []
    for row in rows or []:
        if not isinstance(row, dict):
            annotated.append(row)
            continue
        name = str(row.get('model_name') or '')
        key = docs_key(name)
        slug = re.sub(r'[^a-z0-9]+', '-', key).strip('-')
        protocol, section_text, exact = '', '', False
        for section_id, text in model_sections:
            if section_id == slug:
                protocol = _section_protocol(text)
                if protocol:
                    section_text, exact = text, True
                    break
        if not protocol and name:
            for section_id, text in model_sections:
                if key in unicodedata.normalize('NFKC', text).casefold():
                    protocol = _section_protocol(text)
                    if protocol:
                        section_text = text
                        break
        if protocol:
            row = dict(row)
            row['_docs_protocol'] = protocol
            if exact and section_text:
                # 单模型章节的总量限制可直接归到该模型；多模型章节各自上限不同，
                # 只信 notes 中逐模型的「合计最多 N 个」。
                total = re.search(r'合计最多\s*(\d+)\s*个', section_text)
                if total:
                    row['_docs_max_total_media'] = int(total.group(1))
        annotated.append(row)
    return annotated


def fetch_docs_live(timeout=20):
    import requests
    response = requests.get(DOCS_MODELS_URL, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get('data'), list):
        raise ValueError('能力文档结构无效')
    rows = payload['data']
    # docs.html 提供稳定的逐模型端点章节；页面无 charset 头时必须显式按 UTF-8 解码。
    # 获取/解析失败或页面不含任何模型章节时整次 fetch 失败，由 load_docs 保留旧缓存。
    page = requests.get(DOCS_HTML_URL, timeout=timeout)
    page.raise_for_status()
    page.encoding = 'utf-8'
    rows = apply_docs_html_protocols(rows, page.text)
    return rows


def _docs_protocol(row):
    """Parse the explicit wire protocol from docs.html sections or notes."""
    explicit = str(row.get('_docs_protocol') or '').strip()
    if explicit in ('video-generations', 'videos-json'):
        return explicit
    notes = str(row.get('notes') or '')
    if 'POST /v1/video/generations' in notes:
        return 'video-generations'
    fields = ('duration', 'ratio', 'resolution', 'images', 'videos', 'audios')
    if 'POST /v1/videos' in notes and all(re.search(r'\b%s\b' % field, notes) for field in fields):
        return 'videos-json'
    return ''


def _has_video_capability_evidence(item):
    """docs 是否给出了完整的视频能力字段（未知新模型受控兜底的前提）。"""
    if any(not item.get(key) for key in ('durations', 'ratios', 'resolutions')):
        return False
    return all(type(item.get(key)) is int and item[key] >= 0
               for key in ('max_images', 'max_videos', 'max_audios'))


def _prompt_limit(row):
    match = re.search(r'提示词最多\s*(\d+)\s*字', str(row.get('notes') or ''))
    return int(match.group(1)) if match else None


def parse_docs(rows, docs_html=None):
    if docs_html:
        rows = apply_docs_html_protocols(rows, docs_html)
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
        rules = row.get('reference_video_rules') or {}
        if isinstance(rules, dict):
            seconds = rules.get('max_total_reference_seconds')
            if type(seconds) is int and seconds > 0:
                item['max_total_reference_seconds'] = seconds
            billing = rules.get('sum_reference_durations')
            if isinstance(billing, bool):
                item['reference_sum_billing'] = billing
        notes = str(row.get('notes') or '')
        total = re.search(r'合计最多\s*(\d+)\s*个', notes)
        if total:
            item['max_total_media'] = int(total.group(1))
        elif type(row.get('_docs_max_total_media')) is int and row['_docs_max_total_media'] > 0:
            item['max_total_media'] = row['_docs_max_total_media']
        rule_notes = str(rules.get('notes') or '') if isinstance(rules, dict) else ''
        if '每段参考视频时长不得超过本次输出时长' in notes \
                or '每段参考视频时长不得超过本次输出时长' in rule_notes:
            item['reference_video_within_output'] = True
        protocol = _docs_protocol(row)
        if protocol:
            item['protocol'] = protocol
        elif str(row.get('model_type') or '').strip().lower() == 'video' \
                and _has_video_capability_evidence(item):
            # 受控兜底候选：仅当合并时记录没有已知 family 且 kind=='video' 才生效。
            item['protocol_fallback'] = 'video-generations'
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
        for field in ('max_total_reference_seconds', 'reference_sum_billing',
                      'max_total_media', 'reference_video_within_output'):
            if field in item:
                record[field] = item[field]
        known_family = bool(record.get('family') or _base_family(model_id))
        explicit_protocol = item.get('protocol') or ''
        if explicit_protocol and known_family:
            # 既有家族（MiniMax-H3 / video-v2* / video-v3* / happywan 等）的
            # 协议由家族自身决定，docs 只作信息留存，不覆盖 protocol/protocol_known。
            record['docs_protocol'] = explicit_protocol
        protocol = explicit_protocol or ('' if known_family else item.get('protocol_fallback') or '')
        if protocol and not known_family:
            record['protocol'] = protocol
            # Docs-confirmed wire protocol: unknown-name video models join the
            # shared JSON family instead of needing a name rule.
            if record.get('kind') == 'video':
                if not record.get('family'):
                    record['family'] = (DOCS_VIDEO_FAMILY if protocol == 'videos-json'
                                        else DOCS_GENERATIONS_FAMILY)
                record['protocol_known'] = True
        record['capability_source'] = 'docs'
    return models
