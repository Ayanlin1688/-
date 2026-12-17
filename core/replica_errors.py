"""Chinese-facing error catalogue and normalization helpers for replica tasks."""
from .i18n import tr


REPLICA_ERRORS = {
    'SUBMISSION_UNKNOWN': '提交结果待确认，请保留项目并核对任务',
    'REMOTE_UNKNOWN': '任务状态暂未确认，已保留任务编号，将继续查询',
    'RECEIPT_MISMATCH': '提交回执与远端不一致，请人工核对',
    'REFERENCE_UNRESOLVED': '参考素材无法解析，请更换文件',
    'REFERENCE_VISUAL_UNPROVEN': '参考画面未通过核对',
    'DELIVERY_VISUAL_UNPROVEN': '成片画面未通过核对，已保留分段',
    'AUDIO_MISSING': '成片缺少音频，已保留分段',
    'DURATION_UNREADABLE': '无法读取参考视频时长，未能校验时长限制，请更换参考视频后重试',
    'DURATION_PROBE_MISSING': '本机缺少视频时长检测组件（ffmpeg/ffprobe），请安装后重试或更换参考视频',
}

DEFAULT_MESSAGE = '复刻任务失败，请稍后重试'


def message_for(code):
    """Return the localized message for a known error code, default otherwise."""
    return tr(REPLICA_ERRORS.get(code, DEFAULT_MESSAGE))


def normalize(error):
    """Identify a known error code within ``error`` and return (code, message).

    ``error`` may be an exception instance or a plain string. If no known
    code can be found, returns (None, DEFAULT_MESSAGE).
    """
    text = error if isinstance(error, str) else str(error)
    for code in REPLICA_ERRORS:
        if code in text:
            return code, message_for(code)
    return None, DEFAULT_MESSAGE
