"""Prompt character limits shared by video forms and task validation."""

from .model_catalog import family_for


H3_PROMPT_LIMIT = 7000
DEFAULT_VIDEO_PROMPT_LIMIT = 20000


WAN480_PROMPT_LIMIT = 5000


def prompt_limit_for(model, catalog=None):
    """Return the limit for Unicode characters, including spaces and newlines."""
    import unicodedata
    if family_for(model) == 'MiniMax-H3':
        return H3_PROMPT_LIMIT
    name = unicodedata.normalize('NFKC', str(model or '')).strip().casefold()
    if name.startswith('wan3.0-480'):
        return WAN480_PROMPT_LIMIT
    if name.startswith('wan3.0-720'):
        return DEFAULT_VIDEO_PROMPT_LIMIT
    snapshot = catalog.snapshot() if hasattr(catalog, 'snapshot') else catalog
    record = snapshot.get(model) if isinstance(snapshot, dict) else None
    if isinstance(record, dict) and type(record.get('prompt_limit')) is int:
        return record['prompt_limit']
    return DEFAULT_VIDEO_PROMPT_LIMIT
