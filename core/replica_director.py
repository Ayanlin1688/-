"""Native replica planning, prompt compilation and idempotency helpers.

Ports the useful engineering semantics from the reference teardown: split a
reference clip into bounded shots, compile a per-shot replacement instruction,
and derive a stable local receipt for paid submissions. It does not copy any
hidden relay, third-party upload, telemetry or device-binding behavior.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

from .i18n import tr
from .replica_prompt import validate_prompt
from .video_prompt_limits import prompt_limit_for

DEFAULT_MAX_SHOT_SECONDS = 5
DEFAULT_MIN_SHOT_SECONDS = 2


def plan_shots(duration, max_seconds=DEFAULT_MAX_SHOT_SECONDS,
               min_seconds=DEFAULT_MIN_SHOT_SECONDS):
    """Return ``[{index, start, duration}]`` covering ``duration`` exactly."""
    try:
        total = float(duration)
    except (TypeError, ValueError):
        raise ValueError('参考视频时长无效') from None
    if not math.isfinite(total) or total <= 0:
        raise ValueError('参考视频时长无效')
    maximum = max(1.0, float(max_seconds))
    minimum = max(0.5, float(min_seconds))
    count = max(1, int(math.ceil(total / maximum)))
    while count > 1 and total / count < minimum:
        count -= 1
    result, start, remaining = [], 0.0, total
    for index in range(count):
        value = remaining if index == count - 1 else min(round(total / count, 3), remaining)
        result.append(dict(index=index + 1, start=round(start, 3), duration=round(value, 3)))
        start += value
        remaining = max(0.0, remaining - value)
    return result


def _ffprobe_binary():
    return shutil.which('ffprobe')


def _ffmpeg_binary():
    try:
        import imageio_ffmpeg
        executable = imageio_ffmpeg.get_ffmpeg_exe()
        if executable and Path(executable).is_file():
            return str(executable)
    except (ImportError, OSError, RuntimeError):
        pass
    return shutil.which('ffmpeg')


DURATION_UNREADABLE_CODE = 'DURATION_UNREADABLE'
DURATION_PROBE_MISSING_CODE = 'DURATION_PROBE_MISSING'
DURATION_UNREADABLE = '无法读取参考视频时长，未能校验时长限制，请更换参考视频后重试'
DURATION_PROBE_MISSING = '本机缺少视频时长检测组件（ffmpeg/ffprobe），请安装后重试或更换参考视频'


def duration_probe_available():
    """True when ffprobe or ffmpeg (bundled imageio-ffmpeg or PATH) is usable."""
    return bool(_ffprobe_binary() or _ffmpeg_binary())


def duration_failure():
    """Return ``(code, localized_message)`` for an unreadable reference duration."""
    if not duration_probe_available():
        return DURATION_PROBE_MISSING_CODE, tr(DURATION_PROBE_MISSING)
    return DURATION_UNREADABLE_CODE, tr(DURATION_UNREADABLE)


def duration_failure_message():
    return duration_failure()[1]


def duration_failure_text():
    code, message = duration_failure()
    return f'{code}: {message}'


def probe_duration(path):
    """Return media duration in seconds, or 0 when no local probe is available."""
    source = Path(str(path or ''))
    if not source.is_file():
        return 0.0
    probe = _ffprobe_binary()
    try:
        if probe:
            result = subprocess.run(
                [probe, '-v', 'error', '-show_entries', 'format=duration',
                 '-of', 'default=noprint_wrappers=1:nokey=1', str(source)],
                capture_output=True, text=True, timeout=20, check=False)
            value = (result.stdout or '').strip()
            if value:
                return max(0.0, float(value))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    ffmpeg = _ffmpeg_binary()
    if not ffmpeg:
        return 0.0
    try:
        result = subprocess.run([ffmpeg, '-hide_banner', '-i', str(source)],
                                capture_output=True, text=True, timeout=20, check=False)
        match = re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', result.stderr or '')
        if match:
            hours, minutes, seconds = match.groups()
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return 0.0


def compile_prompt(prompt, image_count, model, shot=None, shot_count=1, skill_text=''):
    """Append replica constraints while preserving the user's exact text.

    ``skill_text`` is counted inside the model's prompt budget so the skill
    instructions cannot push the final prompt over the upstream limit.
    """
    prompt = validate_prompt(prompt, model)
    if type(image_count) is not int or not 1 <= image_count <= 6:
        raise ValueError('请添加 1–6 张商品图')
    limit = prompt_limit_for(model)
    image_lines = [f'@图片{index} 为商品参考，保持外观、比例、Logo、结构与配色。'
                   for index in range(1, image_count + 1)]
    if shot:
        timing = (f'当前处理第 {shot.get("index", 1)}/{shot_count} 段，'
                  f'参考视频 {shot.get("start", 0):.2f}s 起，时长 {shot.get("duration", 0):.2f}s。')
    else:
        timing = '当前处理整段参考视频。'
    block = [
        '【复刻执行约束】', timing,
        '@视频1 为动作、镜头、节奏与声音参考。', *image_lines,
        '只替换原视频中的商品；保持人物身份、动作、镜头运动、节奏、场景与声音不变。',
        '禁止原商品再次出现，禁止新增商品，禁止改变构图、尾帧与遮挡关系。',
    ]
    suffix = ('\n\n' + skill_text) if skill_text else ''
    text = prompt + '\n\n' + '\n'.join(block) + suffix
    if len(text) > limit:
        short = [
            '【复刻约束】' + timing,
            '@视频1 仅作动作/镜头/节奏/声音参考。', *image_lines,
            '只替换原商品，保持人物、动作、场景与声音不变。',
        ]
        text = prompt + '\n\n' + '\n'.join(short) + suffix
    if len(text) > limit:
        if skill_text:
            raise ValueError(f'加入技能指令后，{model} 提示词不能超过{limit}字，请缩短复刻要求或停用技能')
        raise ValueError(f'加入参考素材说明后，{model} 提示词不能超过{limit}字，请缩短复刻要求')
    return text


def submission_fingerprint(project_id=None, model=None, prompt=None,
                           image_urls=None, video_url=None, shot_index=0):
    """Canonical local receipt key; identical retries share the same key."""
    payload = {
        'project': str(project_id or ''), 'model': str(model or ''),
        'prompt': str(prompt or ''),
        'images': [str(item) for item in image_urls or ()],
        'video': str(video_url or ''), 'shot': int(shot_index or 0),
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def extract_frame(video_path, timestamp, output_path):
    """Extract one reference frame for per-shot visual review (best effort)."""
    executable = _ffmpeg_binary()
    if not executable:
        return False
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [executable, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
               '-ss', f'{max(0.0, float(timestamp)):.3f}', '-i', str(video_path),
               '-frames:v', '1', '-q:v', '2', str(output)]
    try:
        subprocess.run(command, capture_output=True, timeout=30, check=True)
        return output.is_file() and output.stat().st_size > 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
