# v3.8.7 复核 + 模型名/字符/旧 UI 残留审计 · 2026-12-10 12:55

> 核验人：lead｜基线：`819bff4`，Release v3.8.7
> 方法：自算哈希、`temp/probe_models.py`、`temp/probe_elide.py`（qfluentwidgets ComboBox = QPushButton 派生，非 QComboBox）

## 一、发布核验：通过

| 资产 | 大小 | SHA256（本地 = 远端 digest） |
|---|---|---|
| `YanlinMatrix-Setup-3.8.7.exe` | 74,929,952 B | `4659185092ee67390…5877839` |
| `YanlinMatrix-v3.8.7-win64-portable.zip` | 103,899,358 B | `21e2e1e13c04a033…ce0e40e6f` |

Release `v3.8.7` 非草稿；`installer.iss` 与四页未改。

## 二、模型名显示：闭合态不截断，但**发现一处真截断**

| 场景 | 实测 | 判定 |
|---|---|---|
| 图片页 模型/版本 | 文本需 160px，控件宽 794px | ✅ |
| 视频页 视频模型 | 最宽项 `grok-imagine-1.5-video` 需 160px，控件宽 816px | ✅ |
| 视频页 画面/尺寸 | 需 27/63px，宽 391px | ✅ |
| **工作台任务筛选下拉** | **控件宽 72px，可用 32px**；「等待中/生成中/上传中/提交中/下载中/重试中/等待冷却/已暂停/已完成/提交待确认/已跳过/已取消」需 42–70px | ❌ **选中任意状态都会被省略号截断**（1024 与 1280 都存在） |

> 说明：qfluentwidgets 的 `ComboBox` 不是 `QComboBox`（是 QPushButton 派生），offscreen 下无公开 `showPopup`，
> 弹层宽度无法在离屏会话里测量——**需要真机点开模型下拉截一张图**作为补充证据。

## 三、字符与旧 UI 残留

| 项 | 实测 | 判定 |
|---|---|---|
| 可疑字符（� / □ / None / null / undefined / %s / ??） | 8 页 × 3 档 **0** | ✅ |
| `hifidelity` 引用 | **0** | ✅ |
| `SettingCardGroup(` 引用 | **0** | ✅ |
| 大面积白底容器（>200×100 且 `background-color: white`） | **0** | ✅ |
| 文字溢出 / 重复文案 | 0 / 0（8 页 × 3 档） | ✅ |
| `navigationInterface` | 仍存在（8 处），但已 `removeWidget` + `hide()`，作回滚保留 | ⚠️ 代码级遗留，无视觉残留 |

## 四、下一步指令（v3.8.8 微修）

```text
基线 819bff4（v3.8.7 已发布）。

【F3 工作台筛选下拉截断（必修）】
工作台任务队列筛选下拉当前宽 72px、可用 32px，选中「等待中/生成中/已暂停/提交待确认」等会被省略。
改法：setMinimumWidth 按最宽项 + 24px 内边距（约 96–104），或 setSizeAdjustPolicy(AdjustToContents)；
断言：四档（1024/1280/1440/1920）遍历所有 ComboBox 的每个 item，elidedText(item) == item（0 截断）。

【F4 下拉弹层真机取证】
qfluentwidgets ComboBox 无公开 showPopup，offscreen 测不到弹层宽度；请在真机上点开：
图片页「模型」「模型版本」、视频页「视频模型」、设置「模型池」，各截一张弹层图，
确认最长 id（grok-imagine-1.5-video / gpt-image-2.5-sunburst）完整显示；若弹层窄于内容则同 F3 一并修。

【F5 旧 nav 实例清理（P2，可选）】
main_window.py 仍有 8 处 navigationInterface 引用（已 hide + 从布局移除，仅回滚用）。
若确认不再回滚：删除实例与引用，保留 1 条测试契约或注释说明；改动前跑全量确认无回归。

【验收与发版】
F3 断言 0 截断 + F4 四张弹层截图 + 全量门禁 + click_sweep 仍 PASS → 3.8.8 → Inno 四页不变 + 便携 zip
→ gh release create v3.8.8 双资产 + 双 SHA256（沿用未签名/Win11 待补声明）。
```
