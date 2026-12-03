"""Pure helper for computing per-shot history/display flags."""
from __future__ import annotations


def infer_shot_flags(shot, product_image_count=0, frame_hash_before=None, frame_hash_after=None,
                      is_last=False, duration=0.0):
    product_changed = product_image_count > 0
    is_static = bool(frame_hash_before) and frame_hash_before == frame_hash_after
    is_end_card = bool(is_last) and duration <= 2.0
    return dict(
        index=shot.get("index", 0),
        product_changed=product_changed,
        is_static=is_static,
        is_end_card=is_end_card,
    )
