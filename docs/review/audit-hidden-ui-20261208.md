# 深挖排查：未重构的隐藏面 + UI 缺陷清单 · 2026-12-08 21:45

> 核验人：lead（审核）｜方法：`git diff 85910c2` 反查"从未改动"的文件 + 运行期探针 + 实拍
> 取证：`temp/probe_hidden.py`、`temp/uicheck/dark_ecom_new.png`、`temp/uicheck/dark_settings_overview.png`

## 一、结论（先给数）

- **`ui/` 下仍有 25 个文件、约 7,000+ 行从未在整壳重构中改过**（清单见第二节），其中 12 个是用户直接看得到的对话框/面板/上传区/灯箱。
- **旧样式管线仍在跑**：`main_window` 里 `style_page()` ×2、`style_controls()` ×2 仍在给每个页面套旧 QSS；
  `theme.py`(414 行)、`motion.py`(407)、`scaling.py`(378)、`window_backdrop.py`(220) 全未动。
- 运行期仍有 **11 个可见控件热区 <28px**、**23 个可见按钮没有 accessibleName**；
  电商单制作视图有**文案重复**（「风格参考图（可选，最多 3 张）可选」）。
- 设计稿要求的"整壳全替换"目前是 **外壳 100% / 页面骨架 80% / 页面内组件 40% / 对话框 0%**。

## 二、从未改动的 UI 文件（按行数，全部可从 `git diff --name-only 85910c2 -- ui/` 反查）

### 用户直接可见（优先）
| 文件 | 行数 | 用户在哪看到 |
|---|---|---|
| `components/platform_preview_dialog.py` | 1044 | 点「平台预览」弹出的整窗预览 |
| `components/ecommerce_result_panel.py` | 570 | 电商图结果卡 |
| `components/ecommerce_submission_view.py` | 566 | 提交/轮询状态视图 |
| `components/image_upload_grid.py` | 525 | **上传区虚线加号框**（截图已证） |
| `components/image_lightbox.py` | 434 | 图片灯箱（滚轮缩放/拖拽） |
| `components/preview_selection_panel.py` | 432 | 预览选图面板 |
| `components/ecommerce_analysis_view.py` | 416 | AI 分析状态卡 |
| `components/model_selector.py` | 355 | 模型下拉选择器 |
| `components/match_dialog.py` | 327 | 工作台「匹配详情」对话框 |
| `widgets/task_queue_panel.py` | 323 | 工作台任务队列 + 空态（被裁切那个） |
| `components/submission_dialog.py` | 289 | 提交流程对话框 |
| `widgets/params_card.py` | 254 | 参数卡 |
| `widgets/workspace_log.py` | 256 | 工作台日志区 |
| `widgets/task_monitor_bar.py` | 191 | 任务监看带 |
| `widgets/log_drawer.py` | 162 | 日志抽屉 |

### 对话框（0 个接入新材质）
`DeleteHistoryDialog` / `PermanentDeleteDialog` / `ImageLightbox` / `_PickerDialogBase` / `MatchDialog` /
`PlatformPreviewDialog` / `_RecoveryDialogBase` / `_CustomPromptDialog` / `_ReferenceVideoDialog` /
`_CancelAllDialog` —— **均无 `GlassSurface` / `surface_card` / `SurfaceShadow` 引用**，仍是旧 `FramelessDialog` 自绘。

### 旧管线与基础设施
`theme.py`(414) / `motion.py`(407) / `scaling.py`(378) / `responsive.py`(273) / `i18n_helpers.py`(279) /
`model_catalog_controller.py`(275) / `window_backdrop.py`(220) / `palettes.py`(207)。
其中 `style_page()`、`style_controls()` 仍在每个页面生效（旧 QSS 与旧控件尺寸规则的来源）。

## 三、运行期 UI 缺陷（探针实测）

| # | 缺陷 | 证据 |
|---|---|---|
| D1 | 11 个可见控件 <28×28 | `Indicator 42×22`、5 个 `PushButton` 高 26、`TransparentToolButton 28×24`×3、`ArrowButton 10×10`×2 |
| D2 | 23 个可见按钮无 `accessibleName` | 含最小化/最大化/关闭、开始生成、暂停、匹配详情、跳过 |
| D3 | 电商单制作：**「可选」重复** | 标题「风格参考图（可选，最多 3 张）」+ 右侧又挂「可选」标签（`dark_ecom_new.png` y≈486） |
| D4 | 上传区仍是旧虚线框组件 | 同图 y≈310–415，虚线 + 加号，与 `surface.card` 语言不一致 |
| D5 | 工作台空态被裁切 | `dark2_workspace.png` 底部仅剩半个文件夹图标 |
| D6 | 统计卡深色 `ink(14)` 无填充 | `workspace_summary.py:175` |
| D7 | 设置中心总览旧主题 UI + 深色不可读 | `dark_settings_overview.png`：三卡标题与三段说明近不可见 |
| D8 | 侧栏 `≡` 触发器与导航项同尺寸同色 | 三组只有两个触发器，语义模糊 |
| D9 | 对话框材质与主界面不一致 | 旧 `FramelessDialog` 自绘，无玻璃/阴影/16 圆角语言 |

> 说明：`ui/` 十六进制色字面量我做过粗算 542 处，但 `test_design_tokens` 的预算口径是 160 且当前通过
> （5 passed），**不算违规**，真正的问题是"旧组件的绘制语言"而不是色值。

## 四、工单（接着 U4 往下）

### U4（已下，必须做）：删旧主题 UI
见 `docs/review/verdict-U2-20261208.md` 第五节：设置中心三卡/四球换成自绘、`hifidelity` 引用清零、
工作台空态改组件、统计卡填充、触发器统一。

### U7 隐藏面清理（分三批，按用户可见度）
**U7-a 对话框统一（12 个）**
- 全部改用新材质：`surface.floating`（r=20、blur 近似 32、`shadow.floating`）+ 16 圆角内容卡；
- 标题 18/26 粗、说明 12/18、按钮高 32、主次操作右对齐、底部 `shadow` 不越窗；
- 删掉 `studio_dialog` 里的旧自绘圆角/描边，与主界面共用 `materials` 双色对。
**U7-b 上传/灯箱/预览（image_upload_grid、image_lightbox、preview_selection_panel、platform_preview_dialog）**
- 上传格：虚线 → `surface.card.subtle` + 1px 描边 + hover 提亮，格 96×96、圆角 12、`+` 与「点击上传」垂直居中；
- 灯箱：遮罩不变，工具条改 `surface.floating`，左右箭头 44×44 热区；
- 平台预览：整窗外框改 `surface.floating`，内容仍是平台仿真（不动业务）。
**U7-c 数据面板（ecommerce_result_panel、submission_view、analysis_view、model_selector、params_card、task_queue_panel、workspace_log、task_monitor_bar、log_drawer）**
- 统一 `surface.card`/`card.subtle`、行高 38、徽章 20 高、滚动条 6px；
- 任务队列空态换 `EmptyStateWidget`。

### U8 可访问性与热区
- D1：11 个控件补到 ≥28（`Indicator` 高 24→28、`PushButton` 26→28、`ArrowButton` 视觉 10 但热区 28）；
- D2：23 个按钮补 `accessibleName`（窗口三键用系统名，主操作直接用文案）；
- 焦点环：Tab 遍历 8 页 + 对话框，`focusWidget()` 必须可见（1px 主色虚线）。

### U9 旧样式管线退役
- `style_page()` / `style_controls()` 收敛为只保留页面透明背景与字体族两件事，
  其余控件级 QSS 一律删除（这正是 26px 高按钮的来源）；
- `theme.py` 里 `_set_control_rules` 的旧按钮规则改走 `surface` token；
- 目标：`grep -c "style_controls(" ui/main_window.py` = 1（只保留一次），且控件尺寸由 token 决定。

## 五、验收

U4/U7 每批完成后：实拍该批 3 个代表界面（dark+light）；
U8：探针复跑，`<28px` 数量 0、缺 accName 数量 ≤ 窗口三键以外的 0；
U9：`pytest tests/test_design_tokens.py tests/test_button_audit.py` 全绿 + 全量失败 ⊆ 14 条白名单；
最后重打包 v3.8.2 并附 FAILED 原文。
