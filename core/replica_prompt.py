"""Prompt composition for product replication using ordered references."""

from .video_prompt_limits import prompt_limit_for


def validate_prompt(prompt, model=None, catalog=None):
    """Preserve the user's Unicode text and reject an invalid prompt."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError('复刻要求不能为空')
    limit = prompt_limit_for(model, catalog)
    if len(prompt) > limit:
        raise ValueError(f'{model} 提示词不能超过{limit}字')
    return prompt


def compose_prompt(prompt, image_count, model=None):
    """Append reference roles while retaining the user's exact wording."""
    prompt = validate_prompt(prompt, model)
    if type(image_count) is not int or not 1 <= image_count <= 6:
        raise ValueError('请添加 1–6 张商品图')
    lines = ['参考素材说明']
    for index in range(1, image_count + 1):
        lines.append(f'@图片{index} 为待替换的商品参考，请保持商品外观与细节。')
    lines.append('@视频1 为动作、镜头与节奏参考，请按复刻要求替换其中的商品。')
    composed = prompt + '\n\n' + '\n'.join(lines)
    try:
        validate_prompt(composed, model)
    except ValueError as error:
        raise ValueError(f'加入参考素材说明后，{error}，请缩短复刻要求') from None
    return composed
