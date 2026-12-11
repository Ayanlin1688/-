# WorkBuddy 执行提示词（后端补齐 · 复制即用）· 2026-12-11 16:50

> 用法：把下面整个代码块复制给 WorkBuddy。它是自包含的——包含约束、逐文件代码、验收与红线。
> 不要包含任何真实 API Key；运行时用本地环境变量 `KKONE_KEY` 或设置页填写。

````text
【任务】补齐「爆款复刻」与「图片/视频反推」的后端代码，并修两个功能级缺陷。
【仓库】D:\bendihua（PyQt5 + QFluentWidgets，v4.0.0）
【硬约束】
1. 只改 core/ 与 packaging/ 与 tests/；**ui/ 任何文件都不许改**（前端界面与现有功能保持原样）。
2. 反推默认使用上游 Gemini 系列模型：DEFAULT_ANALYSIS_MODEL = 'gemini-4-neon'。
3. 中转站：https://api.kkone.vip/v1 ，上传 https://video.kkone.vip/api/uploads 。
   Key 放本地配置或环境变量 KKONE_KEY，**禁止写进代码、仓库、日志、提交信息**。
4. 禁止照抄逆向包（temp/zhangyuge/）：它有 12 处还原错误，照抄会把正确实现改坏。
5. 完成后必须证明“前端零改动”：git status --short -- ui/ 输出为 0 行。

────────────────────────────────────────
【P0-1】core/ecommerce/analysis.py —— 反推模型：Gemini 优先 + 核心层自动回退
────────────────────────────────────────
(a) 常量区替换（原 DEFAULT_ANALYSIS_MODEL 一行）：

DEFAULT_ANALYSIS_MODEL = 'gemini-4-neon'
ANALYSIS_TIMEOUT_SECONDS = 180
DEFAULT_ANALYSIS_TIMEOUT = (15, ANALYSIS_TIMEOUT_SECONDS)

VISION_FALLBACK = (
    'gemini-4-neon', 'gemini-4-carbon', 'gemini-4-hydrogen',
    'gemini-4-pro', 'gemini-3.8-flash',
    'claude-sonnet-5', 'gpt-6.2-sol', 'grok-4.7',
)
MODEL_UNAVAILABLE_MARKERS = (
    '分组已停用', 'model_not_found', 'No available channel',
    'model not found', 'does not exist',
)

(b) 常量之后新增：

def _model_unavailable(status_code, body):
    if status_code not in (403, 404, 503):
        return False
    text = str(body or '').casefold()
    return any(marker.casefold() in text for marker in MODEL_UNAVAILABLE_MARKERS)


def model_candidates(requested, candidates=None):
    ordered = []
    for name in (requested, *(candidates or VISION_FALLBACK)):
        name = str(name or '').strip()
        if name and name not in ordered:
            ordered.append(name)
    return ordered

(c) 把现有 analyze_stream 的**函数体原样改名**为 _analyze_once（签名去掉 candidates）：

def _analyze_once(base_url, api_key, model, system_prompt, user_prompt, *,
                  timeout=DEFAULT_ANALYSIS_TIMEOUT, on_content=None, on_reasoning=None,
                  thinking=False, reference_paths=None, style_image_paths=None):
    # —— 原 analyze_stream 的完整实现，逐行照搬，不做其它修改 ——
    ...

(d) 新增对外 analyze_stream（UI 调用签名兼容，只多一个可选参数）：

def analyze_stream(base_url, api_key, model, system_prompt, user_prompt, *,
                   timeout=DEFAULT_ANALYSIS_TIMEOUT, on_content=None, on_reasoning=None,
                   thinking=False, reference_paths=None, style_image_paths=None,
                   candidates=None):
    emitted = False
    last_error = None
    for attempt_model in model_candidates(model, candidates):
        def _track(text, _s={'v': False}):
            nonlocal emitted
            emitted = True
            if on_content:
                on_content(text)
        try:
            return _analyze_once(
                base_url, api_key, attempt_model, system_prompt, user_prompt,
                timeout=timeout, on_content=(_track if on_content else None),
                on_reasoning=on_reasoning, thinking=thinking,
                reference_paths=reference_paths, style_image_paths=style_image_paths)
        except EcommerceAnalysisError as exc:
            body = str(getattr(exc, 'body', '') or exc)
            if emitted or not _model_unavailable(getattr(exc, 'status_code', None), body):
                raise
            last_error = exc
            logging.getLogger('storyboard').warning(
                '模型 %s 在本线路不可用，自动切换下一个候选：%s', attempt_model, body[:120])
            continue
    raise EcommerceAnalysisError(
        '当前线路没有可用的视觉分析模型（Gemini 分组可能已停用），'
        f'最后错误：{last_error}') from last_error

(e) 原生 Gemini 分支删掉与“不要输出 JSON”矛盾的参数：

- 'generationConfig': {'temperature': 0.7, 'responseMimeType': 'application/json'},
+ 'generationConfig': {'temperature': 0.7},

────────────────────────────────────────
【P0-2】core/prompt_converter.py —— 写入平台强制口径
────────────────────────────────────────
在 h3_to_v2 组装 block 处，'【强制声明】' 后追加 _V2_REQUIRED（该常量已存在但从未被使用）：

block = ['【分镜】', '', f'人物站位：\n{stand}', '', *shot_blocks, '',
         f'环境音：{sound}', '', '【禁止项】', _V2_FORBIDDEN,
         '', '【强制声明】', _V2_REQUIRED,
         f'原始概要：{summary}',
         f'主体保留：{retention}',
         f'配乐要求：{music}']

保留 '【分镜】' 后那个空行，不要删。

────────────────────────────────────────
【P0-3】packaging/build/YanlinMatrix.spec —— 安装包补 skills/
────────────────────────────────────────
datas = [('D:/bendihua/assets/app.ico', 'assets'), ...,
         ('D:/bendihua/skills', 'skills')]

（ui/ 不动：_ensure_default_skill 的静默 except 保留，由打包补齐解决。）

────────────────────────────────────────
【P1】core/replica_capabilities.py —— 两个模型别名
────────────────────────────────────────
    'video-v3-特价版': 'v3-special',
    'muse(按条计费)': 'muse-clip',
+   'v3-special': 'v3-special',
+   'muse-clip': 'muse-clip',

────────────────────────────────────────
【P1】core/replica_strategy.py —— 默认不自动付费
────────────────────────────────────────
-def decide_shot_strategy(shot, product_changed=True, video_reference=True,
-                         is_end_card=False, is_static=False):
+def decide_shot_strategy(shot, product_changed=True, video_reference=True,
+                         is_end_card=True, is_static=False):
（内部调用都显式传参，现有行为不变。）

────────────────────────────────────────
【P2】兼容层（只加默认值/属性，不改逻辑）
────────────────────────────────────────
core/replica_prompt.py:6
def validate_prompt(prompt, model=None, catalog=None): ...

core/replica_prompt.py:16
def compose_prompt(prompt, image_count, model=None): ...

core/replica_director.py:127
def submission_fingerprint(project_id=None, model=None, prompt=None,
                           image_urls=None, video_url=None, shot_index=0): ...

core/replica_repository.py:76
def __init__(self, path=None, projects_root=None):
    if path is None:
        path = Path(os.getenv('APPDATA', '.')) / 'Yanlin' / 'replica_projects.sqlite3'
    self.path = Path(path)

core/replica_submission.py:27
class ReplicaError(RuntimeError):
    def __init__(self, message):
        super().__init__(message)
        self.message = message

core/replica_submission.py:196（只在开头加两个兼容参数）
def submit(self, project_id, check_cancel=None, on_progress=None,
           shot_index=None, start=None):
    if shot_index is not None:
        return self.submit_shots(project_id, check_cancel, on_progress)
    ...  # 原实现不变

core/media_transcode.py:41
def compress_reference_video(src, *, target_bytes=TARGET_REFERENCE_BYTES, cancel_event=None): ...

────────────────────────────────────────
【测试】新增/追加（tests/，不动 ui/）
────────────────────────────────────────
tests/test_analysis_model_fallback.py
def test_model_candidates_prefers_gemini():
    from core.ecommerce.analysis import model_candidates, DEFAULT_ANALYSIS_MODEL
    assert DEFAULT_ANALYSIS_MODEL.startswith('gemini')
    assert model_candidates('gemini-4-neon')[0] == 'gemini-4-neon'

def test_unavailable_markers():
    from core.ecommerce.analysis import _model_unavailable
    assert _model_unavailable(403, 'API Key 所属分组已停用')
    assert not _model_unavailable(400, 'invalid_duration')

tests/test_prompt_converter.py 追加
def test_h3_to_v2_contains_required_clause():
    from core.prompt_converter import h3_to_v2
    assert '画面禁字幕' in h3_to_v2(H3_SAMPLE)

tests/test_replica_capabilities.py 追加
def test_special_aliases_enabled():
    from core.replica_capabilities import capabilities_for
    assert capabilities_for('v3-special')['enabled'] is True

────────────────────────────────────────
【验收】全部零付费
────────────────────────────────────────
$env:QT_QPA_PLATFORM='offscreen'
python -X utf8 -m pytest tests/test_analysis_model_fallback.py tests/test_prompt_converter.py `
    tests/test_replica_capabilities.py tests/test_replica_submission.py tests/test_media_transcode.py -q
python -X utf8 temp/verify_unverified_400.py        # 期望 9 PASS
python -X utf8 scripts/ui_symmetry_check.py         # 期望 0 条
git status --short -- ui/ | Measure-Object | % Count  # 期望 0

【打包验证（可选，6–10 分钟）】
python -X utf8 packaging\build_release.py --installer
Test-Path packaging\dist\YanlinMatrix\_internal\skills\visual-analysis\SKILL.md   # 期望 True

────────────────────────────────────────
【红线】
────────────────────────────────────────
1. 不改 ui/ 任何文件；不改现有的界面对话框、布局、文案、交互。
2. 不改断点数值、不改 auto 缩放公式与 test_interface_scaling.py 的 15 条断言。
3. 不改安装器 AppId {{5E8A2C41-9F3B-4D7E-A6C2-7B1D3E5F8A90}} 与四页。
4. 不把测试口径改松来让断言通过；不删控件掩盖问题。
5. 不提交任何 Key/Toke/日志/截图/大文件；提交信息用中文，走 scripts/sync_github.py。
6. 逆向包 temp/zhangyuge 只作参考，禁止照抄其 RECONSTRUCTED/*.py（已知 12 处还原错误）。

────────────────────────────────────────
【反推 Gemini 的现状说明（写给执行者，不用改代码）】
────────────────────────────────────────
当前测试 Key 下 gemini-4-carbon/hydrogen/neon 三者调用均返回 403「API Key 所属分组已停用」；
gemini-3.8-flash / gemini-4-argon 不在该站模型表（503 model_not_found）。
因此默认模型保持 gemini-4-neon（按要求），实际运行由上面的核心层自动回退到 claude-sonnet-5 等可用视觉模型；
中转站开通 Gemini-4 分组后无需改代码即自动走 Gemini。
````
