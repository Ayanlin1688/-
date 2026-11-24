"""Resolve configured API stations by capability without performing I/O."""
from __future__ import annotations

from copy import deepcopy
from urllib.parse import urlsplit, urlunsplit

from .builtin_relay import BUILTIN_RELAY


CAPABILITIES = ('video', 'chat', 'image')
_LINE_FIELDS = ('base_url', 'api_key', 'upload_url', 'upload_api_key')


def normalize_base_url(url):
    value = str(url or '').strip().rstrip('/')
    if not value:
        return ''
    parts = urlsplit(value)
    if parts.scheme and parts.netloc and parts.path in ('', '/'):
        return urlunsplit((parts.scheme, parts.netloc, '/v1', parts.query, parts.fragment))
    return value


def _active_line(config):
    api = config.get('api', {})
    line = deepcopy(api) if isinstance(api, dict) else {}
    for field in _LINE_FIELDS:
        line.setdefault(field, '')
    line['base_url'] = BUILTIN_RELAY['base_url']
    line['upload_url'] = BUILTIN_RELAY['upload_url']
    line['source'] = 'active'
    return line


def resolve_line(config, capability):
    """Return the active API or an enabled station selected for a capability."""
    config = config if isinstance(config, dict) else {}
    return _active_line(config)


def distinct_lines(config):
    """Return the current API and selected capability routes, deduplicated."""
    config = config if isinstance(config, dict) else {}
    current = _active_line(config)
    lines, seen = [], set()
    for line in (current, *(resolve_line(config, capability) for capability in CAPABILITIES)):
        identity = (line.get('base_url', ''), line.get('api_key', ''))
        if identity in seen:
            continue
        seen.add(identity)
        lines.append(line)
    return lines
