"""Prompt character limits shared by video forms and task validation."""

from .model_catalog import family_for


H3_PROMPT_LIMIT = 7000
DEFAULT_VIDEO_PROMPT_LIMIT = 20000


def prompt_limit_for(model):
    """Return the limit for Unicode characters, including spaces and newlines."""
    if family_for(model) == 'MiniMax-H3':
        return H3_PROMPT_LIMIT
    return DEFAULT_VIDEO_PROMPT_LIMIT
