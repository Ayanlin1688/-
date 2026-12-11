# WorkBuddy 补丁包 v3（终版）· 2026-12-11 16:20

> 合并：实网探测（我）＋ `api-contract` ＋ `replica-diff` ＋ `reverse-diff` 三份子智能体报告。
> 三个关键结论已由我本机抽检确认（见每条「已复核」）。
> **总原则：4.0.0 的后端没有退化，不需要替换；要补的是 5 个链路外围缺口 + 2 个模型策略问题。**

---

## 零、已被我抽检确认的三条硬事实

| 事实 | 复核证据 |
|---|---|
| 打包没带 `skills/` → **安装版反推丢失技能层** | `packaging/build/YanlinMatrix.spec:5` datas 只有 assets；`packaging/dist/*/_internal/skills` 三个产物目录全部 `False` |
| 反推抽 6 帧但只发 4 张，提示词却说 6 帧 | `core/ecommerce/analysis.py:48` `return paths[:4]`；`ui/pages/media_reverse_page.py:113` `shots[:6]` |
| `_V2_REQUIRED` 是死常量（定义未使用） | `core/prompt_converter.py:33` 全文件仅此一处 |

---

## P0-1 打包补齐 `skills/`，并让缺失不再静默

**问题**：安装版 `skill_text` 恒为空（`_ensure_default_skill` 的 `except …: pass` 吞掉 OSError），
反推提示词少一层「十维度 + 禁编造」的硬约束；源码直跑才有。

`packaging/build/YanlinMatrix.spec:5`

```diff
-datas = [('D:/bendihua/assets/app.ico', 'assets'), ...]
+datas = [('D:/bendihua/assets/app.ico', 'assets'), ...,
+         ('D:/bendihua/skills', 'skills')]
```

`ui/pages/media_reverse_page.py` 的 `_ensure_default_skill`（约 :280-287）

```diff
-        except (OSError, SkillRegistryError, ValueError):
-            pass
+        except (OSError, SkillRegistryError, ValueError) as exc:
+            logging.getLogger('storyboard').warning('默认技能缺失，回退内置指令：%s', exc)
+            return _DEFAULT_VISUAL_SKILL
```

并在同文件加入内联兜底常量（内容取自 `skills/visual-analysis/SKILL.md` 正文），
保证「即使 skills 目录缺失，安装版也有技能层」。

**验收**

```powershell
python -X utf8 packaging\build_release.py --installer
Test-Path packaging\dist\YanlinMatrix\_internal\skills\visual-analysis\SKILL.md   # 期望 True
```

---

## P0-2 反推帧数：文案与实际发送数必须一致

现状：抽 6 帧 → `analysis.py` 截到 4 张 → 提示词仍写「已抽取 6 帧」。模型看到 4 张、你告诉它 6 张。

`ui/pages/media_reverse_page.py:120`（最小改动：按实际发送数写文案）

```diff
-                prompt = _USER + f'\n参考视频共 {len(shots)} 段，已抽取 {len(references)} 帧。'
+                sent = min(len(references), 4)   # 与 core/ecommerce/analysis.py:48 的 paths[:4] 对齐
+                prompt = _USER + f'\n参考视频共 {len(shots)} 段，已抽取 {sent} 帧。'
```

若要保留 6 帧，则改 `analysis.py` 增加 `reference_limit` 形参并由页面传 6（改 2 处，回归面更大）。
**建议先做文案对齐（1 行）**，把「提高到 6 帧」作为后续优化（需评估上游 token 成本）。

---

## P0-3 H3→V2 写入平台强制口径（`_V2_REQUIRED` 死常量）

`core/prompt_converter.py:179` `h3_to_v2`

```diff
-    block = ['【分镜】', '', f'人物站位：\n{...}', '', *shot_blocks, '', f'环境音：...', '', '【禁止项】', _V2_FORBIDDEN, '', '【强制声明】', ...]
+    block = ['【分镜】', '', f'人物站位：\n{...}', '', *shot_blocks, '', f'环境音：...', '', '【禁止项】', _V2_FORBIDDEN,
+             '', '【强制声明】', _V2_REQUIRED, ...]
```

`_parse_v2` 已允许强制声明多行（:211-212 只校验非空），无需改。
**验收**：`h3_to_v2(h3_sample)` 输出必须包含 `画面禁字幕`；`v2_to_h3(h3_to_v2(x))` 往返仍通过（现有测试覆盖）。

---

## P1 反推模型策略（实网探测结论）

```diff
# core/ecommerce/analysis.py:23
-DEFAULT_ANALYSIS_MODEL = 'gemini-3.8-flash'
+DEFAULT_ANALYSIS_MODEL = 'claude-sonnet-5'
+
+VISION_FALLBACK = ('claude-sonnet-5', 'gpt-6.2-sol', 'grok-4.7',
+                   'gemini-4-neon', 'gemini-4-carbon', 'gemini-3.8-flash')
```

```diff
# ui/pages/media_reverse_page.py:60
-_GEMINI_FALLBACK = ('gemini-4-argon', 'gemini-4-carbon', 'gemini-4-hydrogen',
-                    'gemini-4-neon', 'gemini-3.8-flash', 'gemini-3.1-pro-preview')
+_VISION_FALLBACK = ('claude-sonnet-5', 'gpt-6.2-sol', 'grok-4.7',
+                    'gemini-4-neon', 'gemini-4-carbon', 'gemini-3.8-flash')
```

403「分组已停用」→ 中文短句 + `retry_safe=False`（`analysis.py` 的 4xx 分支）。

---

## P1 复刻：两个模型别名 + 更安全默认

```diff
# core/replica_capabilities.py（_MODEL_RULES）
     'video-v3-特价版': 'v3-special',
     'muse(按条计费)': 'muse-clip',
+    'v3-special': 'v3-special',
+    'muse-clip': 'muse-clip',
```

```diff
# core/replica_strategy.py:10-11
-                         is_end_card=False, is_static=False):
+                         is_end_card=True, is_static=False):
```

---

## P2 兼容层与卫生（低成本，可选做）

| 文件:行 | 改动 |
|---|---|
| `core/replica_prompt.py:6,16` | 参数默认 `None` |
| `core/replica_director.py:127-128` | `submission_fingerprint(...)` 全默认 |
| `core/replica_repository.py:76` | `path=None` 回落到 `%APPDATA%\Yanlin\replica_projects.sqlite3` |
| `core/replica_director.py:108-113,116-120` | `*image_lines` 移到 `@视频1` 之前 |
| `core/replica_submission.py:27-29` | `ReplicaError.__init__` + `self.message` |
| `core/media_transcode.py:41` | 改为关键字专用：`(src, *, target_bytes=…, cancel_event=None)` |
| `core/ecommerce/analysis.py:222` | 原生 Gemini 分支删 `responseMimeType: 'application/json'`（与「不要输出 JSON」矛盾） |

---

## 禁止照抄还原包的 6 处（会把 4.0.0 改坏）

1. `_h3_shots` 的 Shot1 不做 cut-to 剥离/首字母大写（只对 Shot≥2）；
2. `_parse_v2` 环境音条件不是 `if shots or sound_lines`，而是 `if not shots or sound_lines`；
3. `v2_to_h3` 的 constraints 取 `source[start:]`（不是 `[:start()]`）；
4. `h3_to_v2` 的 `【分镜】` 后要保留空行；
5. `_update_queue_pills` 不需要 polish；`_failed` 不需要 `history_changed.emit()`；
6. `media_transcode` 的参数顺序与 finally 结构不要动。

---

## 验收（一次跑完，零付费）

```powershell
$env:QT_QPA_PLATFORM='offscreen'
python -X utf8 -m pytest tests/test_replica_capabilities.py tests/test_replica_submission.py `
    tests/test_replica_submission_shots.py tests/test_replica_strategy.py `
    tests/test_prompt_converter.py -q
python -X utf8 temp/verify_unverified_400.py     # 期望 9 PASS
python -X utf8 scripts/ui_symmetry_check.py      # 期望 0 条
```

新增断言（4 条，全部零成本）：

```python
assert capabilities_for('v3-special')['enabled'] is True
assert decide_shot_strategy({})['strategy'] == 'local-composite'
assert ReplicaError('x').message == 'x'
assert '画面禁字幕' in h3_to_v2(h3_sample)          # P0-3
```

打包验证（需要 6–10 分钟构建，不付费）：

```powershell
python -X utf8 packaging\build_release.py --installer
Test-Path packaging\dist\YanlinMatrix\_internal\skills\visual-analysis\SKILL.md
```
