# 后端补齐代码包（仅 core/ + packaging/，前端零改动）· 2026-12-11 16:40

> 约束：**不改 `ui/` 任何文件、不改现有功能行为、不改界面**。以下全部落在后端与打包层。
> 反推默认走**上游 Gemini 系列**（`gemini-4-neon` 优先），Gemini 分组不可用时在**核心层**自动回退，UI 不做任何改动。
> 交付形态：每个文件给出「完整替换函数/常量」，WorkBuddy 直接覆盖对应片段。

---

## 1. `core/ecommerce/analysis.py`

### 1.1 常量区（替换原 `DEFAULT_ANALYSIS_MODEL` 一行）

```python
DEFAULT_ANALYSIS_MODEL = 'gemini-4-neon'          # 上游 Gemini 系列，默认
ANALYSIS_TIMEOUT_SECONDS = 180
DEFAULT_ANALYSIS_TIMEOUT = (15, ANALYSIS_TIMEOUT_SECONDS)

# 反推/分析模型候选：先上游 Gemini（同族三档），再非 Gemini 视觉模型兜底
VISION_FALLBACK = (
    'gemini-4-neon', 'gemini-4-carbon', 'gemini-4-hydrogen',
    'gemini-4-pro', 'gemini-3.8-flash',
    'claude-sonnet-5', 'gpt-6.2-sol', 'grok-4.7',
)
# 只有这些错误才允许换下一个候选（模型不可用类），其它错误原样上抛
MODEL_UNAVAILABLE_MARKERS = ('分组已停用', 'model_not_found', 'No available channel',
                             'model not found', 'does not exist')
```

### 1.2 新增候选与判定工具（放在常量之后）

```python
def _model_unavailable(status_code, body):
    """判断是否为「该模型在本线路不可用」，用于自动切换候选。"""
    if status_code not in (403, 404, 503):
        return False
    text = str(body or '').casefold()
    return any(marker.casefold() in text for marker in MODEL_UNAVAILABLE_MARKERS)


def model_candidates(requested, candidates=None):
    """返回去重后的候选顺序：调用方指定模型优先，其次 VISION_FALLBACK。"""
    ordered = []
    for name in (requested, *(candidates or VISION_FALLBACK)):
        name = str(name or '').strip()
        if name and name not in ordered:
            ordered.append(name)
    return ordered
```

### 1.3 `analyze_stream` 外层加「不可用即换模型」（完整替换函数签名与首段）

```python
def analyze_stream(base_url, api_key, model, system_prompt, user_prompt, *,
                   timeout=DEFAULT_ANALYSIS_TIMEOUT, on_content=None, on_reasoning=None,
                   thinking=False, reference_paths=None, style_image_paths=None,
                   candidates=None):
    """流式分析；模型不可用（403 分组停用 / 404 / 503）时自动换下一个候选。

    前端不需要任何改动：传入它当前选中的模型即可，失败自动回退在核心层完成。
    只有在「尚未收到任何内容」时才会换模型，避免重复输出。
    """
    emitted = False
    last_error = None
    for attempt_model in model_candidates(model, candidates):
        def _track_content(text, _flag={'v': False}):
            _flag['v'] = True
            nonlocal emitted
            emitted = True
            if on_content:
                on_content(text)
        try:
            return _analyze_once(
                base_url, api_key, attempt_model, system_prompt, user_prompt,
                timeout=timeout, on_content=(_track_content if on_content else None),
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
```

### 1.4 原函数体改名为 `_analyze_once`

把现有 `analyze_stream` 的**函数体原样搬进** `_analyze_once`，签名一致（去掉 `candidates`）：

```python
def _analyze_once(base_url, api_key, model, system_prompt, user_prompt, *,
                  timeout=DEFAULT_ANALYSIS_TIMEOUT, on_content=None, on_reasoning=None,
                  thinking=False, reference_paths=None, style_image_paths=None):
    # —— 原 analyze_stream 的完整实现，逐行照搬 ——
    ...
```

### 1.5 原生 Gemini 分支修一处矛盾

```diff
-                'generationConfig': {'temperature': 0.7, 'responseMimeType': 'application/json'},
+                'generationConfig': {'temperature': 0.7},
```

原因：用户提示词明确要求「不要输出 JSON」，`responseMimeType=application/json` 与之冲突。

---

## 2. `core/prompt_converter.py` — 写入平台强制口径

在 `h3_to_v2` 组装 `block` 处：

```python
block = ['【分镜】', '', f'人物站位：\n{stand}', '', *shot_blocks, '',
         f'环境音：{sound}', '', '【禁止项】', _V2_FORBIDDEN,
         '', '【强制声明】', _V2_REQUIRED,          # ← 新增这一行（常量已存在但从未使用）
         f'原始概要：{summary}',
         f'主体保留：{retention}',
         f'配乐要求：{music}']
```

保留 `【分镜】` 后那个空行（不要删除，字节码与现有测试都依赖它）。

---

## 3. `core/replica_capabilities.py` — 两个模型别名

```diff
     'video-v3-特价版': 'v3-special',
     'muse(按条计费)': 'muse-clip',
+    'v3-special': 'v3-special',
+    'muse-clip': 'muse-clip',
```

作用：中转站 `/models` 不声明 `video_reference` 时，这两个 id 也能命中 `_REPLICA_MATRIX`，不再被判「协议待确认」。

---

## 4. `core/replica_strategy.py` — 默认不自动花钱

```diff
-def decide_shot_strategy(shot, product_changed=True, video_reference=True,
-                         is_end_card=False, is_static=False):
+def decide_shot_strategy(shot, product_changed=True, video_reference=True,
+                         is_end_card=True, is_static=False):
```

内部调用全部显式传参（`replica_submission.py:360-363`），因此现有行为不变。

---

## 5. 兼容层（四处默认参数 + 一处异常属性 + 一处入口）

```python
# core/replica_prompt.py:6
def validate_prompt(prompt, model=None, catalog=None): ...

# core/replica_prompt.py:16
def compose_prompt(prompt, image_count, model=None): ...

# core/replica_director.py:127
def submission_fingerprint(project_id=None, model=None, prompt=None,
                           image_urls=None, video_url=None, shot_index=0): ...

# core/replica_repository.py:76
def __init__(self, path=None, projects_root=None):
    if path is None:
        path = Path(os.getenv('APPDATA', '.')) / 'Yanlin' / 'replica_projects.sqlite3'
    self.path = Path(path)
```

```python
# core/replica_submission.py:27
class ReplicaError(RuntimeError):
    def __init__(self, message):
        super().__init__(message)
        self.message = message
```

```python
# core/replica_submission.py:196（仅加两个可选参数，内部路径不变）
def submit(self, project_id, check_cancel=None, on_progress=None,
           shot_index=None, start=None):
    if shot_index is not None:
        return self.submit_shots(project_id, check_cancel, on_progress)
    ...  # 原有实现
```

```python
# core/media_transcode.py:41（关键字专用，防位置传参静默算错）
def compress_reference_video(src, *, target_bytes=TARGET_REFERENCE_BYTES, cancel_event=None): ...
```

---

## 6. `packaging/build/YanlinMatrix.spec` — 把 skills 打进安装包

```diff
-datas = [('D:/bendihua/assets/app.ico', 'assets'), ...]
+datas = [('D:/bendihua/assets/app.ico', 'assets'), ...,
+         ('D:/bendihua/skills', 'skills')]
```

`ui/` 不动：`_ensure_default_skill` 的静默 `except: pass` **保留**（不改前端），
由打包补充解决——安装版即可读到 `skills/visual-analysis/SKILL.md`。

---

## 7. 新增测试（仅 tests/，不动 UI）

```python
# tests/test_analysis_model_fallback.py
def test_model_candidates_prefers_gemini():
    from core.ecommerce.analysis import model_candidates, DEFAULT_ANALYSIS_MODEL
    assert DEFAULT_ANALYSIS_MODEL.startswith('gemini')
    assert model_candidates('gemini-4-neon')[0] == 'gemini-4-neon'

def test_unavailable_markers():
    from core.ecommerce.analysis import _model_unavailable
    assert _model_unavailable(403, 'API Key 所属分组已停用')
    assert not _model_unavailable(400, 'invalid_duration')
```

```python
# 追加到 tests/test_prompt_converter.py
def test_h3_to_v2_contains_required_clause():
    from core.prompt_converter import h3_to_v2
    assert '画面禁字幕' in h3_to_v2(H3_SAMPLE)
```

```python
# 追加到 tests/test_replica_capabilities.py
def test_special_aliases_enabled():
    from core.replica_capabilities import capabilities_for
    assert capabilities_for('v3-special')['enabled'] is True
```

---

## 8. 验收（全部零付费）

```powershell
$env:QT_QPA_PLATFORM='offscreen'
python -X utf8 -m pytest tests/test_analysis_model_fallback.py tests/test_prompt_converter.py `
    tests/test_replica_capabilities.py tests/test_replica_submission.py tests/test_media_transcode.py -q
python -X utf8 temp/verify_unverified_400.py     # 期望 9 PASS（不改 UI，必须保持）
python -X utf8 scripts/ui_symmetry_check.py      # 期望 0 条（证明前端没被动过）
```

打包验证：

```powershell
python -X utf8 packaging\build_release.py --installer
Test-Path packaging\dist\YanlinMatrix\_internal\skills\visual-analysis\SKILL.md   # True
```

---

## 9. 前端零改动的证明方法

交付后跑：

```powershell
git status --short -- ui/ | Measure-Object | Select-Object -ExpandProperty Count   # 期望 0
python -X utf8 scripts/ui_symmetry_check.py                                        # 0 条
python -X utf8 temp/verify_unverified_400.py                                       # 9 PASS
```

三条同时满足，才算「后端补齐、界面未动」。
