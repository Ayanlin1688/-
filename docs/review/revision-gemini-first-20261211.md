# 反推模型策略修订：默认 Gemini 优先 + 自动回退 · 2026-12-11 16:30

> 用户要求：反推默认使用**上游 Gemini 系列**。已按此修订补丁包。
> 但必须如实记录一条实测事实（见下），否则代码上线就会天天 403。

## 一、实测事实（同一测试 Key，刚复测）

| 模型 | `/v1/models` 是否列出 | 实际调用结果 |
|---|---|---|
| `gemini-4-carbon` | ✅ 在列 | **403 `API Key 所属分组已停用`** |
| `gemini-4-hydrogen` | ✅ 在列 | **403 同上** |
| `gemini-4-neon` | ✅ 在列 | **403 同上** |
| `gemini-3.8-flash` | ❌ 不在列 | 503 `model_not_found`（该站没有此模型） |
| `gemini-4-argon` | ❌ 不在列 | 503 `model_not_found` |

结论：**Gemini 系列在该中转站对当前 Key 的分组被停用**（模型表里有、但调用被拒）。
这不是代码问题，需要中转站侧开通「Gemini-4 分组」；代码侧能做的是「默认 Gemini + 失败自动回退 + 明确提示」。

## 二、修订后的模型策略（Gemini 优先，符合你的要求）

`core/ecommerce/analysis.py`

```diff
-DEFAULT_ANALYSIS_MODEL = 'gemini-3.8-flash'
+DEFAULT_ANALYSIS_MODEL = 'gemini-4-neon'          # 上游 Gemini 系列，按要求默认
+
+# 先 Gemini（同族多档），再非 Gemini 视觉模型兜底
+VISION_FALLBACK = ('gemini-4-neon', 'gemini-4-carbon', 'gemini-4-hydrogen',
+                   'claude-sonnet-5', 'gpt-6.2-sol', 'grok-4.7')
+
+# 仅当该错误出现时自动切下一个候选（分组停用 / 模型不存在）
+MODEL_UNAVAILABLE_MARKERS = ('分组已停用', 'model_not_found', 'No available channel')
```

`ui/pages/media_reverse_page.py:60`

```diff
-_GEMINI_FALLBACK = ('gemini-4-argon', 'gemini-4-carbon', 'gemini-4-hydrogen',
-                    'gemini-4-neon', 'gemini-3.8-flash', 'gemini-3.1-pro-preview')
+_MODEL_FALLBACK = ('gemini-4-neon', 'gemini-4-carbon', 'gemini-4-hydrogen',
+                   'claude-sonnet-5', 'gpt-6.2-sol', 'grok-4.7')
```

自动切换逻辑（`_AnalysisWorker.run` 外层）：

```python
for model in candidates:                       # 下拉选中优先，其次 _MODEL_FALLBACK
    try:
        content, _ = analyze_stream(..., model=model, ...)
        if model != requested:
            self.notice.emit(f'Gemini 分组不可用，已临时切换到 {model}')
        break
    except RequestError as exc:
        if not any(m in str(exc) for m in MODEL_UNAVAILABLE_MARKERS):
            raise
        continue                                # 只对「不可用」类错误换模型
else:
    raise ValueError('当前线路没有可用的视觉分析模型（Gemini 分组可能已停用）')
```

设置页（可选）：`ecommerce.analysis_model` 默认 `gemini-4-neon`；
「测试连通性」输出应包含每个候选的可用性，例如
`Gemini-4：分组停用；claude-sonnet-5：可用`。

## 三、为什么不是「直接用 claude」

你说默认要 Gemini，那就默认 Gemini —— 代码照做。
但**如果只写 Gemini**，这个 Key 下反推会 100% 失败（403），用户看到的是「分析失败」而不是「分组停用」。
自动回退 + 明确提示，是既遵守你的要求、又不让功能不可用的唯一做法。

## 四、验收

```powershell
# 1) 候选可用性（只读，零成本）
foreach($m in 'gemini-4-neon','gemini-4-carbon','gemini-4-hydrogen','claude-sonnet-5'){
  curl.exe -s -o NUL -w "$m HTTP:%{http_code}`n" https://api.kkone.vip/v1/chat/completions `
    -H "Authorization: Bearer $env:KKONE_KEY" -H 'Content-Type: application/json' `
    -d ('{"model":"'+$m+'","max_tokens":8,"messages":[{"role":"user","content":"ok"}]}')
}
# 期望（当前 Key）：gemini-* 全部 403；claude-sonnet-5 200

# 2) 单元测试
python -X utf8 -m pytest tests -k "analysis or reverse" -q
```

## 五、需要中转站侧确认的一件事

如果希望**真正用上 Gemini**（而不是回退到 Claude），需要让中转站管理员为你这个 Key 开通 `Gemini-4（独立分组）`。
开通后无需改代码——默认模型就是 `gemini-4-neon`。
