"""Shot-level strategy selection for replica submission.

Pure decision helper: given per-shot flags, decide which media-composition
strategy should be used, which upload channels are needed, and which
optional per-shot fields are required (raising when missing).
"""
from __future__ import annotations


def decide_shot_strategy(shot, product_changed=True, video_reference=True,
                          is_end_card=False, is_static=False):
    """Decide the shot strategy and its channel/requirement contract.

    Priority (first match wins):
      1. is_end_card          -> 'local-composite'
      2. not product_changed  -> 'reuse-media-cut'
      3. is_static             -> 'first-frame-only'
      4. video_reference       -> 'cut-then-videos'
      5. otherwise              -> 'cut-then-frames'

    Returns a dict: {'strategy': str, 'channels': list[str], 'required': list[str]}.
    For 'cut-then-frames', both 'firstFrame' and 'lastFrame' must be present
    on ``shot`` (dict-like, via ``.get``) or a ``ValueError`` is raised.
    """
    if is_end_card:
        strategy = 'local-composite'
    elif not product_changed:
        strategy = 'reuse-media-cut'
    elif is_static:
        strategy = 'first-frame-only'
    elif video_reference:
        strategy = 'cut-then-videos'
    else:
        strategy = 'cut-then-frames'

    if strategy == 'cut-then-videos':
        channels = ['videos', 'images']
        required = []
    elif strategy == 'cut-then-frames':
        channels = ['images']
        required = ['firstFrame', 'lastFrame']
        source = shot if isinstance(shot, dict) else {}
        first_frame = source.get('firstFrame') if isinstance(shot, dict) else getattr(shot, 'firstFrame', None)
        last_frame = source.get('lastFrame') if isinstance(shot, dict) else getattr(shot, 'lastFrame', None)
        if not first_frame or not last_frame:
            raise ValueError('FIRST_LAST_FRAME_REQUIRED')
    elif strategy == 'first-frame-only':
        channels = ['images']
        required = ['firstFrame']
    else:
        # local-composite / reuse-media-cut
        channels = []
        required = []

    return dict(strategy=strategy, channels=channels, required=required)
