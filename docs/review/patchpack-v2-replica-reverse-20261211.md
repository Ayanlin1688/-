# WorkBuddy 补丁包 v2（复刻 + 反推）· 2026-12-11 16:05

> 合并三份证据：
> ① 对 `api.kkone.vip` 的**真实探测**（本机，用测试 Key，未入库）；
> ② `api-contract` 子智能体：从逆向包提取的接口契约；
> ③ `replica-diff` 子智能体：还原包 vs 4.0.0 的逐文件差异（含**还原包自身的 6 处重建错误**）。
> 任务性质：**补丁，不是重写**。以下每条都给到文件:行与可直接粘贴的代码。

---

## P1-A 反推：默认模型与候选链（本 Key 实测结论）

实测：`gemini-3.8-flash` 不在 `/v1/models`；`gemini-4-neon` 返回 `403 API Key 所属分组已停用`；
`claude-sonnet-5` / `gpt-6.2-sol` / `grok-4.7` 均 200，且 `claude-sonnet-5` 视觉实测可用。

`core/ecommerce/analysis.py:23`

```diff
-DEFAULT_ANALYSIS_MODEL = 'gemini-3.8-flash'
+DEFAULT_ANALYSIS_MODEL = 'claude-sonnet-5'
+
+# 视觉候选：按可用性从高到低；gemini-4 分组在部分中转站已停用，放后面
+VISION_FALLBACK = ('claude-sonnet-5', 'gpt-6.2-sol', 'grok-4.7',
+                   'gemini-4-neon', 'gemini-4-carbon', 'gemini-3.8-flash')
```

`core/ecommerce/analysis.py`（错误映射，放在 4xx 分支）

```python
if status == 403 and '分组已停用' in str(body):
    raise RequestError('当前线路的该模型分组已停用，请换用其他视觉模型',
                       status_code=403, body=body, retry_safe=False)
```

`ui/pages/media_reverse_page.py:60`

```diff
-_GEMINI_FALLBACK = ('gemini-4-argon', 'gemini-4-carbon', 'gemini-4-hydrogen',
-                    'gemini-4-neon', 'gemini-3.8-flash', 'gemini-3.1-pro-preview')
+_VISION_FALLBACK = ('claude-sonnet-5', 'gpt-6.2-sol', 'grok-4.7',
+                    'gemini-4-neon', 'gemini-4-carbon', 'gemini-3.8-flash')
```

保留 `:154` 处「GET /models 过滤」逻辑；候选全不可用时提示
「当前线路没有可用的视觉分析模型，请在设置中更换线路或联系维护者」。

---

## P1-B 复刻：补两个模型别名键（矩阵条目否则不可达）

`core/replica_capabilities.py`（`_MODEL_RULES` 内，`'muse(按条计费)'` 附近）

```diff
     'video-v3-特价版': 'v3-special',
     'muse(按条计费)': 'muse-clip',
+    'v3-special': 'v3-special',
+    'muse-clip': 'muse-clip',
```

原因：中转站 `/models` 一般不声明 `video_reference`，`_model_rule()` 取不到规则就落到
「该模型协议待确认」（`core/replica_capabilities.py:167-168`），`_REPLICA_MATRIX` 里
`v3-special`（2–30s / 10图5视频5音频）、`muse-clip`（10s / 10/10/10）两条因此永远不可达。

---

## P1-C 复刻：分段默认改为"本地合成、不自动花钱"

`core/replica_strategy.py:10-11`

```diff
-def decide_shot_strategy(shot, product_changed=True, video_reference=True,
-                         is_end_card=False, is_static=False):
+def decide_shot_strategy(shot, product_changed=True, video_reference=True,
+                         is_end_card=True, is_static=False):
```

影响：内部调用已显式传 `is_end_card`（`core/replica_submission.py:360-363`），行为不变；
只有"没传参"的调用方从「逐段提交付费任务」改为「本地合成」。这是**更安全的默认**。

---

## P2-A 四处函数默认参数（v3.8.9 调用方的兼容）

```python
# core/replica_prompt.py:6
def validate_prompt(prompt, model=None, catalog=None): ...

# core/replica_prompt.py:16
def compose_prompt(prompt, image_count, model=None): ...

# core/replica_director.py:127-128
def submission_fingerprint(project_id=None, model=None, prompt=None,
                           image_urls=None, video_url=None, shot_index=0): ...

# core/replica_repository.py:76
def __init__(self, path=None, projects_root=None):
    path = Path(path) if path else Path(os.getenv('APPDATA', '.')) / 'Yanlin' / 'replica_projects.sqlite3'
```

---

## P2-B 提示词块顺序：`@图片1..N` 连续段

`core/replica_director.py:108-113` 与 `:116-120`（两处）

```diff
- block = ['【复刻执行约束】', timing, '@视频1 为动作、镜头、节奏与声音参考。', *image_lines, ...]
+ block = ['【复刻执行约束】', timing, *image_lines, '@视频1 为动作、镜头、节奏与声音参考。', ...]
```

仅文案一致性（中转站不校验），但能让 `@图片1..N` 不被 `@视频1` 插断。

---

## P2-C `ReplicaError` 补回 `.message`

`core/replica_submission.py:27-29`

```diff
 class ReplicaError(RuntimeError):
-    pass
+    def __init__(self, message):
+        super().__init__(message)
+        self.message = message
```

保持 `RuntimeError` 基类不变（现有 `except` 不受影响），只补 v3.8.9 的属性契约。

---

## P3-A `submit()` 兼容分段入口（外部脚本用）

`core/replica_submission.py:196`

```python
def submit(self, project_id, check_cancel=None, on_progress=None,
           shot_index=None, start=None):
    if shot_index is not None:
        self.log('分段提交：转交 submit_shots'); 
        return self.submit_shots(project_id, check_cancel, on_progress)
    ...
```

---

## P3-B `video-v2` 比例字段双写（**需先跑测试再动**）

现状：普通视频链路发 `aspect_ratio`（`core/model_parameters.py:150`），复刻链路只发 `ratio`
（`core/replica_capabilities.py:304-307`）。同一端点同一模型两套字段名，必有一套被忽略。

```diff
- fields['ratio'] = ratio
+ fields['ratio'] = ratio
+ if family == 'video-v2':
+     fields['aspect_ratio'] = ratio   # v2 兼容双写；v3 官方体只用 ratio
```

先跑 `python -X utf8 -m pytest tests/test_replica_capabilities.py -q`，确认 body 断言无回归；
再用一次**只读**探测确认（不要用付费长任务）：

```powershell
curl -s https://api.kkone.vip/v1/video/generations -H "Authorization: Bearer $env:KKONE_KEY" -H "Content-Type: application/json" -d '{"model":"video-v2"}'
# 期望 400 invalid_prompt（证明参数体已通过字段校验），而不是 400 invalid_ratio
```

---

## 还原包**不可照抄**的 6 处（子智能体核对，务必遵守）

1. `extract(raw, 'task_id')` 应为 `extract(raw, ('task_id',))`；
2. `create_task` / `ApiClient.__init__` 参数顺序在还原包中是反的；
3. 400/422 判定少了 `not`；
4. `特价版/muse` 映射到 `conditional` 是重建误判；
5. `ReplicaDirector` 类与 `submit(shot_index=)` 只存在于还原者自撰 README；
6. `submit()` 函数体被截断（`raise NotImplementedError`）。

---

## 验收（合起来跑）

```powershell
$env:QT_QPA_PLATFORM='offscreen'
python -X utf8 -m pytest tests/test_replica_capabilities.py tests/test_replica_submission.py tests/test_replica_submission_shots.py tests/test_replica_strategy.py -q
python -X utf8 temp/verify_unverified_400.py      # 期望 9 PASS
python -X utf8 scripts/ui_symmetry_check.py       # 期望 0 条
```

新增 3 条断言（零成本）：

```python
assert capabilities_for('v3-special')['enabled'] is True
assert decide_shot_strategy({})['strategy'] == 'local-composite'
assert ReplicaError('x').message == 'x'
```

---

## 状态

- 反推（P1-A）来自**实网探测**，可信度最高；
- 复刻（P1-B/P1-C/P2/P3）来自还原包差异 + 反汇编交叉核对，**P3-B 需先测后改**；
- `reverse-diff` 子智能体的反推逐文件差异仍在跑，回来后若有新增项，合并进本文件再交 WorkBuddy。
