# 核验与工单 · 2026-12-05 16:00

> 核验人：lead（审核）
> 被审对象：WorkBuddy「设计总编排」本轮产出（§4 评审完成、声称"未改任何代码"）
> 基线：`main` @ `fb32748`（= `85910c2` 的代码内容 + 三个 Revert + 文档）
> 判定：**退回**。评审文档合格可入库；**整壳代码 0 行改动，UI 未重设计**。

---

## 一、核验结论（先给证据，不给形容词）

| 核验项 | 证据 | 结论 |
|---|---|---|
| 代码是否被重写 | `git diff --stat 85910c2 -- ui/ core/ tests/ scripts/` → **空** | 一行没改 |
| 工作区改动 | `git status --short` → 仅 `M docs/review/shell-review-20261205.md` | 只动了评审文档 |
| 评审文档 | 21,905 B / 218 行；Critical C1–C8、Improvements I1–I8，六节齐全 | **合格，可入库** |
| 基线测试 | `temp/pytest_baseline_20261205.txt`：20 failed / 2147 passed / 1 skipped / 5483 subtests，4696.78s | 见第三节定性 |

**一句话**：WorkBuddy 交的是"评审文档"，不是"重设计的界面"。评审这步按总指令 §4 是做对了，
但它把"先评审后改码"当成了终点——`ui/` 里 33,098 行只有 400 行（1.2%）是新壳，其余全是旧轨。

---

## 二、还没有重新设计的部分（逐项带数字，这就是要一并下达的清单）

| # | 区域 | 现状证据 | 要求（做成什么样） |
|---|---|---|---|
| 1 | **窗口标题层** | `ui/main_window.py:221` `title_label.hide()`；顶部 48px 仍是原生 Fluent titleBar；壳标题栏的折叠按钮孤零零浮在顶部中间 | 原生条只留窗口按钮+拖动，文本清空；页面标题进内容区头部（W2） |
| 2 | **侧栏导航项** | `ui/shell/sidebar.py:24` 原生 `QToolButton`，`styleSheet=''`，Fusion 画成方块；选中态=按下方块 | 自绘三态 + 选中字重 600 + 焦点环（W1.1，R09/R14） |
| 3 | **选中胶囊** | `sidebar.py:148` `capsule.lower()` → z 序 index 0/12 被不透明按钮盖住；首次点击前不显示 | 项背景透明 + 胶囊 8px 内缩 + 启动即选中（W1.1/D6） |
| 4 | **侧栏品牌区** | 顶部空白；logo/头像仍在隐藏旧导航 `main_window.py:768-773` | h=56 品牌行：logo24 + 短名 + 折叠箭头（W1.7） |
| 5 | **侧栏六种交互** | EP07-03/04/05/06 **完全没实现**（手风琴/浮出/可调宽/拖拽）；折叠是 `setFixedWidth` 瞬跳 | 260ms OutCubic 宽度动画 + 四种交互（W1.2–W1.6） |
| 6 | **底部悬浮岛** | `content_host.py:39-46` 无条件创建、固定 56px、全仓 0 处 `add_action()` | 默认 `hide()`，`set_actions()` 有动作才占位（W3/G09） |
| 7 | **玻璃材质** | `ui/materials.py` 无 `bg.aura`；`GlassSurface` 是静态 alpha 填充，无采样偏移折射 | EP11 四步：双光斑背景 + 相对光斑采样偏移 + 上缘高光 + `glass=False` alpha=255（W3） |
| 8 | **页面层 8 页** | 页面合计 16,213 行（settings 2653 / ecommerce 2400 / batch 2337 / video 1930 / replica 1887 / workspace 1764 / history 1304 / image 1002 / media 936）；**只有 2 页**接了 `GlassSurface`（media_reverse 4 处、replica 1 处） | 页头组件 + `surface.card` token + 统计卡语义色 + 空态四件套 + 列表表格（W4.1–W4.5） |
| 9 | **设置页** | `settings_page.py` 仍有 `SettingCardGroup` ×3、`addSettingCard` ×16 的"一行一个白条" | 左子导航 + 右 PaneStack，恢复上次窗格（W4.6 / G12） |
| 10 | **旧轨** | `navigationInterface` 30 处调用、`_setup_navigation_chrome`→`_harden_titlebar_drag` 共 440 行仍在启动/resize/主题/切页路径上跑 | 先迁 12 个测试文件断言，再整块删除（W5 / G17） |
| 11 | **响应式数值** | 断点 `main_window.py:1380` = **1160**（R04 要 1200/1400 三段）；页变 **120ms**（R18 要 180ms） | 断点集中进 `ui/shell/tokens.py`；页变取 `SHELL_MOTION['page']`（W5.6/5.7） |
| 12 | **i18n 接线** | `test_i18n_ratchet`：ui 层中文硬编码 **529 > 516 基线**（新壳 +13 处没走 `tr()`）；`test_language_switch`：切英文后 8 个导航项仍是中文 | 所有文案走 `tr()` + `i18n_catalog` 补词条；切语言后侧栏/标题行全量重翻（W1/W2 必须带） |

> 判据来自：HIG `sidebars.md › Desktop (macOS)` / `accessibility.md › Vision` / `toolbars.md › Titles` /
> `settings.md › Platform considerations › Desktop (macOS)`；EP07-01…06、EP12-01…05、EP11 四步；
> 项目裁定 `DESIGN_EXTRACT.md` R01–R18 与 D1–D6。

---

## 三、基线 20 failed 的定性（G16「不低于基线」必须先把这 20 条归类，否则基线无意义）

### A 组 · 新壳引入，**必须修**（5 条）

| 断言 | 归属 | 要求 |
|---|---|---|
| `529 not less than or equal to 516 : ui 层未接线中文字面量增加` | `ui/shell/*` 新增中文未走 `tr()` | 新壳文案全部 `tr()`，必要时补 `core/i18n_catalog.py`，基线数回落 ≤516 |
| `Lists differ: ['工作台', …] != ['Workspace', …]` | `ShellNavItem` 未接语言总线 | 切语言后 8 项全量重翻（`_retranslate_shell_chrome` 要真的生效） |
| `2 not less than or equal to 1` / `0 not greater than 0`（`test_content_host_has_isolated_glass_island`） | 空玻璃岛 + 玻璃面计数 | G09/G11：无动作时可见玻璃面 = 1，有动作 ≤3 |
| `9 != 0 : batchBodyScroll (747 vs 756)` ×2（1.75×1024） | ecommerce 批量页横向溢出 9px | W4.5：列表/表格按 `lists-and-tables.md` 收敛，`horizontalScrollBar().maximum()==0` |

### B 组 · 旧断言过期，**迁移测试**（3 条）

| 断言 | 原因 | 处理 |
|---|---|---|
| `QSize(1000, 680) != QSize(800, 560)` ×2（`test_window_resize`、`test_window_geometry`） | 8f97932 起最小窗口 = 1000×680（R04），旧断言还写 800×560 | 迁移到 `minimumSize()`，保留"最小窗口下动作可达"的原意 |
| `'1 已匹配' not found in '已匹配 1 · 未匹配 0'` | 文案格式已改 | 断言改按结构/字段，不锁字符串 |

### C 组 · 需复现定性（其余 subfail）

`'compact' != 'stacked'`（设置页窄档）、`True is not false`、`0 != 11`、`15 != 627`（工作台统计）、
`window_backdrop` 拖动项。要求 WorkBuddy 逐条给"复现命令 + 根因 + 归属"，**不许直接 skip**。

> 历史口径是「1256 通过 / 1 跳过」，现在 2147 passed / 20 failed，说明这半年新增用例很多且壳改动
> 没跑全量。这 20 条必须在 W1 之前定性完毕，之后每包回归不得高于本包开工时的失败集合。

---

## 四、工单（发给 WorkBuddy，按包提交，一包一 commit 一推送）

### W1 侧栏（P0，本轮必须先出结果）

**W1.1 可见性与选中态**
- `ShellNavItem`：`setAttribute(Qt.WA_TranslucentBackground, True)`，QSS `QToolButton{background:transparent;border:0;}`；
  hover 120ms / press 100ms 自绘；选中 `QFont.DemiBold`；`StrongFocus` + 可见焦点环（虚线 1px accent）。
- `ShellCapsule`：`lower()` 改为**留在项之下**（项透明即可见），`alpha` dark 84 / light 96；
  `_sync_capsule` 左右内缩 8px（`x=px(8)`, `w=rows.width()-px(16)`）。
- 启动即选中：`_build_shell_navigation` 末尾 `set_current(current_page.objectName(), animate=False)`。
- 断言：`capsule.isVisible()` 且几何 == 目标项矩形；选中项字重 == DemiBold 且 != 未选中；z 序 index 0。

**W1.2 折叠动画**：`minimumWidth/maximumWidth` 双 `QPropertyAnimation` 260ms OutCubic；T+130ms 采样宽度 ∈ (64,240)；连点 20 次终态正确；`reduced_motion` 时 duration=0。

**W1.7 品牌区**：h=56，logo 24 + 短名「LIN AIGC」+ 折叠箭头（`‹`/`›` + tooltip 切换），热区 ≥28。

**W1.3–W1.6**（手风琴/浮出/可调宽/拖拽）：W1.1/W1.2/W1.7 通过后按 EP07-03…06 逐条做，可拆包。

### W2 标题归属
原生 titleBar 文本清空、仅留窗口按钮与拖动；`ShellTitleBar` 作为内容区头部行（h=40，24px 边距内），
承载「页面标题（subtitle 15/22 600）+ 全局状态」；标题文案走 `tr()`；G08 断言 chrome 带内只出现一处。

### W3 玻璃岛与材质
`GlassActionBar` 默认 `hide()` + `set_actions()`；`materials` 加 `aura_points()` 双光斑；
`GlassSurface` 按玻璃矩形相对光斑做采样偏移折射（几何变化实时重算，禁静态贴图）；
`glass=False` → alpha=255；全屏可见玻璃面 ≤3。

### W4 页面层（示范两页 → 全量）
先做 `workspace_page` 与 `settings_page`：页头组件（title 18/26 + caption 12/18）、
`surface.card`（16 圆角 / 1px 高光 / 无 blur）、统计卡改语义 token 并给对比度数字、
空态四件套、设置页左子导航 + PaneStack（删 `addSettingCard` 行式）。验收通过再推其余 6 页。

### W5 旧轨退役
先迁 12 个测试文件断言（`test_nav_expand_click`、`test_language_switch`、`test_interface_scaling`、
`test_responsive_layout`、`test_window_geometry`、`test_button_audit`、`test_global_responsive_layout`、
`test_i18n`、`test_navigation_layout`、`test_stage7_redesign`、`test_ui_interactions`、`test_ui_smoke`），
再删 440 行 chrome；门槛 `grep -rn "navigationInterface" ui/` 只剩基类。

---

## 五、放行条件（每包都按这个判）

1. `git diff --stat` 必须真有 `ui/` 改动，且行数与工单相符（不接受只改文档/注释）。
2. 定向测试 + 全量 `pytest`：失败集合 **不得多于** 本包开工时的失败集合（当前 20）。
3. 截图：`scripts/capture_shell_screens.py` 四档尺寸 × 明暗 × 侧栏双态，落 `screenshots/shell/`。
4. 对 G 门逐条勾选并附证据路径（G01/G02/G03/G09/G11/G14/G16 为本轮必过）。
5. 三段式审核意见回填：What / Why（`references/hig/<页>.md › Heading`）/ Fix（类名 + px + 期望比值）。

**禁止**：硬编码色值/字号/间距；卡片内叠玻璃；关测试或加 `skip` 掩盖；未迁测试先删旧轨；
提交 `config.json`/截图/日志/`temp/`。

---

## 六、给 WorkBuddy 的一句话

评审收下了，**代码这轮一行没动**——按 W1.1 → W1.2 → W1.7 → W2 → W3 顺序开始写，
每包一提交一推送，别再交文档交差。
