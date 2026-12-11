# 爆款复刻 / 图片视频反推：后端对接结论与 WorkBuddy 补丁包 · 2026-12-11 15:55

> 依据：逆向交付包 `temp/zhangyuge/`（同产品 v3.8.9 还原）+ **对 `https://api.kkone.vip/` 的真实探测**（用你给的测试 Key）。
> 结论先行：**后端链路不需要“替换”，仓库里已经齐了**；真正坏的是**反推的模型选择**（默认模型在该中转站不可用）与**视频时长边界**（实测与文档不一致）。
> ⚠ Key 只用于本次探测，**未写入仓库任何文件**；建议测完轮换（它已出现在聊天记录里）。

---

## 一、真实探测结果（2026-12-11 15:48，全部可复算）

| 探测 | 结果 |
|---|---|
| `GET /v1/models` | **200**，60 个模型；`video-v2`、`video-v3`、`gpt-image-2.5-sunburst`、`MAGI2-1080`、`MiniMax-H3` **均在列** |
| `POST /v1/chat/completions` · `grok-4.7` | **200**，正常回复 |
| `POST /v1/chat/completions` · `gpt-6.2-sol` | **200** |
| `POST /v1/chat/completions` · `claude-sonnet-5` | **200**，且**视觉可用**（发 1×1 PNG，正确答「蓝色」） |
| `POST /v1/chat/completions` · `gemini-4-neon` | **403 `API Key 所属分组已停用`** |
| `GET /v1/models` 里的 `gemini-3.8-flash` | **不存在**（仓库默认分析模型，必失败） |
| `POST /v1/video/generations` · `video-v2`（缺 prompt） | **400 `invalid_prompt`** → 端点与分组**可用** |
| `POST /v1/video/generations` · `video-v3` `duration=999` | **400 `invalid_duration: duration must be between 4 and 60 seconds`** → 实测边界 **4–60s**（文档写 5–30，以实测为准） |
| `POST /v1/images/generations` | 端点存在（假模型返回 503 `model_not_found`，分组列表含 `图片模型`） |

**关键结论**：该 Key 的分组包含 `图片模型 / 视频模型 / Grok / GPT / Gemini-4 / Claude`，但 **Gemini-4 分组对 chat 已停用**；视觉分析必须走 `claude-sonnet-5` / `gpt-6.2-sol` 这类可用模型。

---

## 二、仓库现状核对（后端已具备，不用替换）

| 能力 | 仓库实现 | 结论 |
|---|---|---|
| 视频创建（双端点） | `core/api_client.py:225` `/videos` vs `/video/generations`；`:318` 对应查询 | ✅ 已实现 |
| 幂等键 | `core/api_client.py:305` `Idempotency-Key` | ✅ |
| 查询绕缓存 | `core/api_client.py:319-321` 双 no-cache | ✅ |
| 状态归一 | `core/api_client.py:323-347` | ✅ |
| 上传（`files` + `X-Upload-Token`） | `core/image_uploader.py:210`、`:217` | ✅ |
| 分析（流式 chat） | `core/ecommerce/analysis.py:214` `/chat/completions`；`:217` gemini 原生回退 | ✅ |
| 分析默认模型 | `core/ecommerce/analysis.py:23` `DEFAULT_ANALYSIS_MODEL='gemini-3.8-flash'` | ❌ 该模型在此中转站不存在 |
| 反推候选链 | `ui/pages/media_reverse_page.py:60` 全是 `gemini-4-*`/`gemini-3.8-flash` | ❌ 本 Key 下 403 |

---

## 三、给 WorkBuddy 的补丁包（可直接执行）

### P1（必改）反推默认分析模型改为「可用视觉模型 + 动态挑选」

- 文件：`core/ecommerce/analysis.py`
- 改动：
  1. `DEFAULT_ANALYSIS_MODEL` 改为 `'claude-sonnet-5'`（本 Key 视觉实测通过），保留常量名不变；
  2. 新增 `VISION_FALLBACK = ('claude-sonnet-5', 'gpt-6.2-sol', 'grok-4.7', 'gemini-4-neon', 'gemini-3.8-flash')`，
     供上层在 4xx/403 时按序切换；
  3. 把 403 `API Key 所属分组已停用` 映射为中文分类短句：「当前线路的该模型分组已停用，请换用其他视觉模型」，并标记 `retry_safe=False`（不重复同模型）。

### P2（必改）反推页面候选链改为「先非 Gemini，再 Gemini」

- 文件：`ui/pages/media_reverse_page.py:60`
- 改动：`_GEMINI_FALLBACK` 改为
  `('claude-sonnet-5', 'gpt-6.2-sol', 'grok-4.7', 'gemini-4-neon', 'gemini-4-carbon', 'gemini-3.8-flash')`，
  并保留「按 `/v1/models` 实际存在性过滤」的既有逻辑（`:154` 已有 GET /models 探测）。
- 附带：候选全不可用时，工具栏给出中文提示「当前线路没有可用的视觉分析模型」。

### P3（必改）视频时长/分辨率边界以实测为准

- 文件：`core/model_catalog.py`（能力合并）与 `core/api_client.py`（提交前校验）
- 改动：
  1. `video-v3` 允许时长 **4–60**（实测），`video-v2` 保持 **4–15**（文档一致）；
  2. 若 docs 能力文档与实测冲突，**以 docs 为主、实测越界时做一次夹取并在日志说明**，不要直接抛给用户；
  3. 提交前对 `ratio/resolution` 做交集校验，非法值给中文短句而不是上游英文。

### P4（建议）把「模型可用性」做成可观测

- 在 `core/line_probe.py` 增加一次 `GET /models` 与「视觉候选可用性」检查，设置页「测试连通性」按钮输出：
  `模型列表 60 个；视觉可用：claude-sonnet-5、gpt-6.2-sol；Gemini-4 分组停用`。
- 好处：用户换 Key 后不需要猜为什么反推失败。

### 配置（本地，不入库）

```json
{
  "api": { "base_url": "https://api.kkone.vip/v1", "api_key": "<你的Key>",
           "upload_url": "https://video.kkone.vip/api/uploads", "upload_api_key": "<上传Token>" },
  "ecommerce": { "analysis_model": "claude-sonnet-5", "image_model": "gpt-image-2.5-sunburst" },
  "workspace": { "model": "video-v3", "resolution": "720p", "duration": 8 }
}
```

### 验收命令（可在本机跑，注意成本）

```powershell
# 1) 模型存在性
curl -s https://api.kkone.vip/v1/models -H "Authorization: Bearer $env:KKONE_KEY" | python -X utf8 -c "import sys,json;d=json.load(sys.stdin);ids={m['id'] for m in d['data']};print(len(ids));print([m for m in ('video-v2','video-v3','claude-sonnet-5','gpt-6.2-sol','gpt-image-2.5-sunburst') if m in ids])"

# 2) 视觉连通（不发真实生成）
curl -s https://api.kkone.vip/v1/chat/completions -H "Authorization: Bearer $env:KKONE_KEY" -H "Content-Type: application/json" -d '{"model":"claude-sonnet-5","max_tokens":16,"messages":[{"role":"user","content":"回两个字：可用"}]}'

# 3) 视频参数边界（不创建任务，只验证 400 语义）
curl -s https://api.kkone.vip/v1/video/generations -H "Authorization: Bearer $env:KKONE_KEY" -H "Content-Type: application/json" -d '{"model":"video-v3","prompt":"x","duration":999}'

# 4) 仓库侧
python -X utf8 temp/verify_unverified_400.py        # 期望 9 PASS
python -X utf8 scripts/ui_symmetry_check.py         # 期望 0 条
```

---

## 四、结论

1. **不需要替换后端**：双端点、幂等、轮询、下载、上传、流式分析，仓库都在。
2. **必须改三处**：反推默认模型（P1）、反推候选链（P2）、视频时长边界与中文报错（P3）。
3. **P4 是加分项**：把“哪个模型能用”暴露给用户，避免下次换 Key 又踩同一个坑。
4. 逆向包的价值是**契约核对**（双端点、`files` 字段、`X-Upload-Token`、轮询节奏），这部分与当前仓库一致，说明 4.0.0 后端没有退化。
