# DESIGN_EXTRACT · 整壳重建设计规范提炼

> 项目：Yanlin Smart-Creation Matrix（PyQt5 + QFluentWidgets，Windows 10 1909/22H2 + Windows 11）
> 基线：`origin/main = 71f1710a13a54d029c143351d7aa8bdb0aa6a5a1`
> 阶段：第 0 步（先读规范，后动代码）。本文件是第 1 步「整壳重建」的唯一设计输入。
> 硬约束：`core/` 一行不改（树指纹 `c6fd3e7ff93de8eb8b86e02ce596fccfcdb5ae98` 作为校验锚点）。

---

## 0. 规范来源与读取清单

### 0.1 上游技能仓库

| 项 | 内容 |
| --- | --- |
| 目标 | `https://github.com/dickwu/apple-design-skill.git` → `.design-rules/`（只读参考，**不参与打包、不提交**） |
| 实际落地 | `git clone` 在本机被 schannel / `http.sslBackend=openssl` 双向 TLS 握手失败（`SSL routines::unexpected eof while reading`，本机代理 `127.0.0.1:10886`）。按项目「网络改动必须有失败兜底」的兼容性基线，改用同一仓库 `main` 分支官方 zip 快照（`codeload.github.com/.../zip/refs/heads/main`，HTTP 200，534,518 bytes），解压 144 个文件到 `.design-rules/`，内容与 clone 等价。 |
| 排除提交 | 已在 `.gitignore` 追加 `.design-rules/`；`git check-ignore` 已验证命中。 |

**已逐份读完并做笔记的 9 份文件：**

| # | 文件 | 行数 | 提炼要点 |
| --- | --- | --- | --- |
| 1 | `.design-rules/SKILL.md` | 425 | 八项设计原则（Purpose / Agency / Responsibility / Familiarity / Flexibility / Simplicity / Craft / Delight）；「Read before you cite」；每次评审加载 8–12 页；桌面 = pointer + keyboard + 多窗口 + 原生菜单 |
| 2 | `references/hig/liquid-glass.md` | 138 | 两层模型（内容层 / 功能层）；regular 与 clear 变体；模糊 20–40px / 8–16px；填充 60–80% / 20–40%；饱和度 1.2–1.5×；35% 暗色遮光层；1px 发丝高光；热区 28×28pt 桌面默认下限；Reduce Transparency → 不透明兜底 |
| 3 | `references/hig/sidebars.md` | 66 | 侧栏最多两级层级；分组标题简洁；窗口变窄时自动收起；**关键控件/信息不得放在侧栏底部**；折叠态保留可识别图标入口 |
| 4 | `references/hig/settings.md` | 68 | 设置项数量最小化；桌面采用「工具栏 + 窗格（pane）」且始终指示激活项；**恢复上次查看的窗格**；设置属于不常改动的通用项 |
| 5 | `references/hig/materials.md` | 98 | 玻璃只用于浮动功能层，内容层用标准材质；玻璃不可堆叠；thicker = 更好文字对比；亮背景 clear 玻璃加 35% 暗遮光 |
| 6 | `references/hig/layout.md` | 110 | 按尺寸类（可用空间）而非设备类型决定布局；文字放大时横向相邻视图改上下堆叠；桌面避免把关键控件放窗口底部；内容延伸到侧栏/工具栏之下 |
| 7 | `references/hig/motion.md` | 55 | 动效必须有目的、简短精确、**可被取消/不必等待**；高频交互不加多余动效；减弱动效时以淡入淡出替代 x/y/z 位移，避免进出模糊 |
| 8 | `references/hig/accessibility.md` | 149 | 正文 ≤17pt → 4.5:1，18pt → 3:1，粗体 → 3:1；桌面默认控件 28×28pt、最小 20×20pt；带边框控件周边约 12pt padding、无边框约 24pt；文字支持 200% 放大；信息不得仅靠颜色传达；明暗双主题都要验对比度 |
| 9 | `references/cross-platform.md` | 45 | Apple 术语 → 桌面框架映射：semantic colors = design tokens；size classes = 宽高断点；Liquid Glass = 半透明功能层 + backdrop blur；桌面需原生窗口控件、hover/pointer 反馈、可调整窗口 |

### 0.2 三份本地提示词（用户显式引用）

| 文件 | 行数 | 提炼要点 |
| --- | --- | --- |
| `D:\EP07_6种高级侧边栏交互_AI界面优化提示词.md` | 133 | 01 滑动指示器：共享高亮跟随真实坐标与尺寸，220–320ms 自然加减速，快速连续点击/折叠/尺寸变化不闪断不错位，程序化路由切换同步更新，hover 与 active 明确区分；02 折叠：主内容区同步重排、图标视觉轴线稳定、折叠态提供可访问文字提示；03–06 手风琴/浮出/可调宽度/拖拽排序；统一要求：常规状态切换 150–300ms、无重度回弹/全屏闪光/霓虹/抖动、支持 `prefers-reduced-motion`、窄屏不硬搬桌面动画 |
| `D:\EP11_液态玻璃卡片_提示词.md` | 6 | 有明暗/色彩/轮廓层次的背景；合理圆角 + 适量透明填充 + 背景模糊；玻璃区域内对动态背景做**可观察的采样坐标偏移（折射）**且实时更新；细腻动态边缘高光 + 内侧反光 + 自然阴影 + 厚度线索、响应光源、**不用整圈霓虹描边**；真实按压/拖动/弹性回弹；不牺牲前景可读性；**不把二维近似宣称为完整物理仿真**；必须给出兼容性与合理降级方案 |
| `D:\EP12_五种高级底部导航_提示词.md` | 27 | 01 选中背景作为独立滑块沿轨道连续滑动，禁止突然消失/重现，页面柔和联动过渡；02 选中项弹性展开为图标+文字、其余收缩为图标且外壳宽度不变；03 悬浮式毛玻璃导航：抬升为独立悬浮玻璃组件、固定、内容从下方滚动经过、边缘柔和高光、统一线性图标、**禁止粗重黑阴影/彩色描边/多余选中亮线**；04 展开式快捷操作沿原路径返回；05 场景感知收缩保持选中项与热区位置 |

---

## 1. 硬性规则（18 条，全部带具体数值与验收方式）

> 标记：**[U]** 用户硬要求 · **[H]** Apple HIG · **[P]** 本地提示词 · **[D]** 项目决策（跨规范冲突时的裁定，见第 4 节）

### A. 几何与布局

| ID | 规则 | 数值 | 依据 | 验收 |
| --- | --- | --- | --- | --- |
| R01 | 侧边栏双态宽度；宽度动画时主内容区**同步重排**，图标视觉轴线不动 | 展开 **240px** / 收起 **64px**；宽度动画 **260ms OutCubic** | [U] + EP07-02 | 1024/1280/1680 三档截图 + resize 事件无横向滚动条 |
| R02 | 卡片统一圆角与描边 | 卡片 **16px** 圆角 + **1px** 高光描边 + 半透明填充 + 柔和环境阴影；悬浮操作条为**独立玻璃岛**（radius **20px**），不与卡片共面 | [U] + EP12-03 | `test_settings_card_layout` / `test_design_tokens` |
| R03 | 8px 基准间距栅格 | **4 / 8 / 12 / 16 / 20 / 24 / 32 / 40**；卡片内边距 **20px**、卡片间距 **16px**、分组间距 **24px**、区块间距 **32px** | [D] + HIG accessibility(12/24pt padding) | 像素断言 + 截图 |
| R04 | 最小窗口与响应式断点（**显式假设**：阈值按「可用内容宽度」而非设备类型，符合 HIG layout） | 最小窗口 **1000×680**；窗口宽 **< 1200px → 侧栏强制收起 64px**；**1200–1400px → 保持用户偏好、默认收起**；**> 1400px → 展开 240px**。故 1024 / 1280 收起、1680 展开。卡片列数 **≥1600 → 3 列 / 1200–1599 → 2 列 / <1200 → 1 列**；设置页 **< 1200px 改上下堆叠** | [U] + [H] layout size classes | 四档尺寸实测；三档缩放实测。**v3.8.4 复核（以实测为准）**：断点比较为严格不等——`lw < 1200` 折叠、`lw > 1400` 展开，因此 **1199 / 1200 / 1399 / 1400 均折叠，1401 起展开**；1400 落在滞回带内保持当前状态（默认折叠）。代码不动，仅回写本表。 |
| R05 | 无横向滚动条、无重叠、无裁切 | 1000×680 下所有页面 `horizontalScrollBar` 不可见；子控件 right ≤ parent right；关键控件不落在窗口/侧栏底部 | [U] + [H] layout/sidebars | offscreen 几何遍历断言 |
| R06 | 字体阶梯（100% 缩放基准），最小字号与行高 | display **24/32**、title **18/26**、subtitle **15/22**、body **13/20（行高 1.54）**、caption **12/18**、overline **11/16（字重 600）**；正文行高倍率 **1.45–1.55**；任何文字 **≥ 11px**，绝不 < 10px | [H] accessibility(macOS 13pt 默认 / 10pt 最小) + [D] | 100/125/150% 三档缩放无重叠断言 |

### B. 可达性

| ID | 规则 | 数值 | 依据 | 验收 |
| --- | --- | --- | --- | --- |
| R07 | 所有可点击控件最小热区 | **≥ 28×28px（100% 基准，`px()` 随缩放同步放大）**；推荐实现值 **32×32**；侧栏导航项高 **40px**；四色圆球直径 **32px** | [U] + [H] accessibility(桌面 28×28 默认) | 遍历 `QAbstractButton` 几何断言 |
| R08 | 正文对比度（明暗双主题分别计算，按 hex 计算而非目测） | 主文本 **≥ 7:1**、次级正文 **≥ 4.5:1**、禁用/纯装饰 **≥ 3:1**（不承载信息）；≤17pt 一律 **≥ 4.5:1** | [U] + [H] accessibility | token 对比度计算断言 |
| R09 | 状态不得仅靠颜色 | 主题选中 = 主色描边 **2px** + **角标**（形状/图标）；强调色选中 = 外环 + 勾形角标；导航选中 = 滑动胶囊 + 图标/文字字重变化 | [H] accessibility + [U] | 截图 + objectName/property 断言 |
| R10 | 减弱动效 / 玻璃开关 / 缩放三档可达 | `reduce_motion=True` → 所有位移动画 **0ms**，仅保留 ≤120ms 淡变；`glass=False` → 所有玻璃层切换为**不透明兜底**填充（无模糊、无透明）；缩放 **100/125/150%** 三档字号与热区同步，布局不重叠 | [U] + [H] liquid-glass Reduce Transparency / Increase Contrast / Reduce Motion | 三档缩放 + 开关组合的 offscreen 测试 |
| R11 | 折叠态可访问性 | 收起 64px 时每个导航项 `setToolTip(中文全名)`、`setAccessibleName(中文全名)`；折叠按钮自身状态明确（箭头方向 + tooltip 在「展开侧栏/收起侧栏」间切换） | [U] + EP07-02 | 属性断言 |

### C. 材质与层级

| ID | 规则 | 数值 | 依据 | 验收 |
| --- | --- | --- | --- | --- |
| R12 | 玻璃层参数（Qt 二维近似，见第 4 节偏离登记） | regular 玻璃：模糊半径 **24px**（允许 20–40）、半透明填充 **dark 6% / light 62% 白**、饱和度 **1.3×**、1px 发丝高光；悬浮岛：模糊 **32px**、填充 **dark 88% / light 92%**；阴影 `shadow.ambient = 0 8px 24px`、`shadow.floating = 0 16px 40px`；亮背景 clear 玻璃叠加 **35% 黑遮光** | [H] liquid-glass 跨平台章节 + [U] + EP11 | token 数值断言 |
| R13 | 玻璃节制与层级纪律 | 全屏同时可见玻璃面 **≤ 3**（侧栏 / 悬浮操作条 / 至多 1 个强调卡）；**禁止玻璃叠玻璃**；强调色只用于**主操作与状态**，每视图着色主按钮 **1–2 个**；禁止粗重黑阴影、整圈霓虹描边、多余选中亮线 | [H] liquid-glass checklist + EP12-03 + EP11 | 截图目视 + QSS 审查 |
| R14 | 悬停 / 按压反馈 | hover **120ms OutCubic** 提亮 + 1px 描边变化；pressed **≤ 100ms** 轻微下沉（缩放 ≤ 0.98）与填充加深；disabled 统一降透明度至 **0.45** 且 `setEnabled(False)`；focus 有独立可见焦点环 | [U] + EP11 + EP07 统一要求 | QSS 状态选择器 + 交互测试 |
| R15 | 空态与裸控件禁令 | 每个空态必须是「图形/图标 + 中文标题 + 中文说明 + 主操作按钮（≥ 32px 高、带文字）」的**卡片容器**；禁止纯文字空态、禁止无容器的裸控件；空态文案须指明下一步动作 | [U] + [H] writing/feedback | 六页 objectName 断言 + 截图 |

### D. 动效与导航

| ID | 规则 | 数值 | 依据 | 验收 |
| --- | --- | --- | --- | --- |
| R16 | 滑动胶囊指示器 | 独立 `QFrame` 绝对定位，跟随激活项的 **y 与 height**；时长 **240ms**（落在用户要求的 220–260ms 与 EP07 的 220–320ms 交集），**`QEasingCurve.OutCubic`**；胶囊圆角 **10px**、高 **40px**、与侧栏内边距 **8px** | [U] + EP07-01 + EP12-01 | 动画时长/缓动断言 + 快速连点测试 |
| R17 | 动画可中断、可取消、路由同步 | 快速连续点击时：`animation.stop()` 后**从当前插值位置**启动新动画（禁止跳回起点/闪断）；侧栏宽度变化、窗口 resize、程序化路由切换时指示器**立即按新几何重算目标**，不错位不闪断；`reduce_motion` 下直接 `setGeometry` 到位 | [U] + EP07-01 + [H] motion「let people cancel motion」 | 连点 / resize 组合 offscreen 测试 |
| R18 | 页面切换与设置窗格 | 页面切换 **180ms 淡变**（禁止突然消失/重现）；设置中心左圆角子导航（radius **12px**）始终指示激活项、**恢复上次查看的窗格**；主题三选一卡片选中态 = 主色 2px 描边 + 角标；四个强调色圆球；缩放、玻璃开关、语言、减弱动效齐备；**彻底删除「一行一个白条」行式结构** | [U] + [H] settings + EP12-01 | `test_settings_card_layout` 结构断言 + 截图 |

---

## 2. 材质 / 层级 Token 表

> 命名前缀对应拟建的 `ui/shell/tokens.py`。所有数值以 100% 缩放为基准，运行时经 `px()` 缩放。
> 颜色给出 dark / light 双值；`—` 表示与主题无关。

### 2.1 层级（由底至顶，严格不越层）

| Token | 层 | Dark | Light | 几何 / 效果 | 允许内容 |
| --- | --- | --- | --- | --- | --- |
| `bg.base` | L0 背景层 | `#0E1117` | `#F4F6FA` | 全窗口铺底，**不透明、无玻璃** | 窗口背景 |
| `bg.aura` | L0 背景晕染 | 主色 `rgba(64,158,255,0.10)` 双光斑（左上 + 右下） | 主色 `rgba(64,158,255,0.07)` | 径向渐变，为玻璃提供可折射的明暗/色彩层次（EP11 第一步） | 背景装饰 |
| `surface.card` | L1 卡片层 | `#171C25` @ **92%** | `#FFFFFF` @ **86%** | radius **16px**，`stroke.hairline` 1px，`shadow.ambient` | 内容大卡片、表单分组、结果卡 |
| `surface.card.subtle` | L1 次级卡片 | `#12161E` @ 88% | `#F8FAFD` @ 82% | radius **12px**，1px 描边，无独立阴影 | 子导航、内嵌块 |
| `surface.glass` | L2 玻璃层（功能层） | `rgba(255,255,255,0.06)` | `rgba(255,255,255,0.62)` | radius **16px**；blur **24px**；saturate **1.3×**；`stroke.highlight` 1px；内侧反光上缘 24px 渐变 | 侧栏、工具栏（regular 变体） |
| `surface.glass.clear` | L2 通透玻璃 | `rgba(255,255,255,0.03)` | `rgba(255,255,255,0.30)` | blur **12px**；**仅用于媒体/富视觉背景之上**；亮背景叠加 `dim.media = rgba(0,0,0,0.35)` | 视频/图片预览浮层 |
| `surface.floating` | L3 悬浮层（独立玻璃岛） | `rgba(30,36,48,0.88)` | `rgba(255,255,255,0.92)` | radius **20px**；blur **32px**；`shadow.floating`；距内容区底边 **24px** | 底部操作条、主操作按钮组 |
| `surface.glass.off` | 降级兜底 | `#171C25` **100% 不透明** | `#FFFFFF` **100% 不透明** | 保留 radius / 描边 / 阴影，**移除全部透明与模糊** | `glass=False` 或系统 Reduce Transparency |

### 2.2 描边 / 阴影 / 光

| Token | Dark | Light | 说明 |
| --- | --- | --- | --- |
| `stroke.hairline` | `rgba(255,255,255,0.10)` | `rgba(15,23,42,0.10)` | 1px 通用分隔描边 |
| `stroke.highlight` | 上缘 `rgba(255,255,255,0.22)` → 下缘 `rgba(255,255,255,0.04)` 线性渐变 | 上缘 `rgba(255,255,255,0.90)` → 下缘 `rgba(255,255,255,0.25)` | **1px 高光**，仅上/内缘，禁止整圈霓虹 |
| `stroke.accent` | 主色 `#409EFF` @ 100%，**2px** | 同 | 仅选中态（主题卡 / 强调色 / 焦点） |
| `shadow.ambient` | `0 8px 24px rgba(0,0,0,0.28)` | `0 8px 24px rgba(15,23,42,0.10)` | 柔和环境阴影，卡片层 |
| `shadow.floating` | `0 16px 40px rgba(0,0,0,0.42)` | `0 16px 40px rgba(15,23,42,0.18)` | 悬浮岛；**禁止粗重黑块** |
| `glow.inner` | `inset 0 1px 0 rgba(255,255,255,0.14)` | `inset 0 1px 0 rgba(255,255,255,0.85)` | 内侧反光 / 厚度线索 |
| `dim.media` | `rgba(0,0,0,0.35)` | 同 | 亮背景下 clear 玻璃的 35% 遮光（HIG 明确数值） |

### 2.3 文本 / 强调色

| Token | Dark | Light | 对比度目标（对本层背景） |
| --- | --- | --- | --- |
| `text.primary` | `#F2F5FA` | `#111827` | **≥ 7:1** |
| `text.secondary` | `#B9C2D0` | `#42506A` | **≥ 4.5:1**（正文级，必须达 4.5） |
| `text.tertiary` | `#8A94A6` | `#64748B` | ≥ 3:1，仅装饰/禁用，不承载唯一信息 |
| `text.onAccent` | `#FFFFFF` | `#FFFFFF` | 对主色 ≥ 4.5:1 |
| `accent.blue` | `#409EFF` | `#2B7FE0` | 强调色圆球 1（默认，与现有 `setThemeColor(QColor("#409eff"))` 对齐） |
| `accent.violet` | `#8B5CF6` | `#7439E8` | 强调色圆球 2 |
| `accent.green` | `#10B981` | `#0E9F6E` | 强调色圆球 3 |
| `accent.amber` | `#F59E0B` | `#D98706` | 强调色圆球 4 |

> 圆球选中态：`stroke.accent` 2px 外环 + 勾形角标（形状冗余，满足 R09）。四色具体值待与 `ui/palettes.py` 现有常量对齐后锁定，若已有定义则以现有为准并在 `test_design_tokens` 断言。

### 2.4 动效 Token

| Token | 值 | 缓动 | 用途 |
| --- | --- | --- | --- |
| `motion.indicator` | **240ms** | `QEasingCurve.OutCubic` | 侧栏滑动胶囊（R16） |
| `motion.sidebarWidth` | **260ms** | `OutCubic` | 240 ↔ 64 宽度与主内容区同步重排 |
| `motion.hover` | **120ms** | `OutCubic` | 悬停提亮 / 描边 |
| `motion.press` | **100ms** | `OutCubic` | 按压下沉（scale ≥ 0.98） |
| `motion.pageFade` | **180ms** | `OutCubic` | 页面淡变（EP12-01 柔和联动） |
| `motion.reduced` | **0ms**（位移）/ **≤120ms**（仅淡变） | `Linear` | `reduce_motion=True`；禁止 z 轴与进出模糊 |
| `motion.interruptible` | `stop()` → 从 `currentValue()` 续接 | — | R17；禁止跳回起点 |

---

## 3. 结构线框（文字 + ASCII，不用截图）

### 3.1 整壳 / 侧边栏

```
MainWindow  (min 1000×680)
┌──────────────────────────────────────────────────────────────────────────┐
│ TitleBar  h=48   [品牌图标 32] 品牌名 │ 全局状态 │ _  □  ✕              │  L3 非玻璃
├───────────────┬──────────────────────────────────────────────────────────┤
│ ShellSidebar  │ ContentHost (QStackedWidget)   margin 24 (窄屏 16)       │
│ surface.glass │  ┌ surface.card  radius=16 ───────────────────────────┐  │
│ 240 ↔ 64 px   │  │ 面包屑 / 页标题(title 18/26) / 描述(caption 12/18)│  │
│ 260ms OutCubic│  │ ──────────────────────────────────────────────────  │  │
│               │  │ 页面主体：卡片列数 3 / 2 / 1（R04）               │  │
│ [Logo 32] 品牌│  │ 空态 = 图标 + 标题 + 说明 + 主操作按钮（R15）      │  │
│ 名  [‹ 折叠]  │  └──────────────────────────────────────────────────────┘  │
│  h=56         │  ┌ surface.floating 独立玻璃岛 radius=20 ────────────┐  │
├───────────────┤  │ 距底 24px · shadow.floating · [次要] [主操作 →]    │  │
│ overline 创作 │  └──────────────────────────────────────────────────────┘  │
│ 11/16 600     │                                                          │
│ ┌───────────┐ │  侧栏内部（展开 240px）：                                 │
│ │ SlidingIn-│ │  · 分组标题 overline 11/16 600，高 28，左右 16         │
│ │ dicator   │ │  · 导航项 h=40，icon 18 + gap 12 + 文字 13/20          │
│ │ r=10 h=40 │ │  · 指示器独立 QFrame 绝对定位，左右内缩 8，             │
│ │ 240ms     │ │    跟随 active 项 y/height（R16/R17）                   │
│ │ OutCubic  │ │  · 项间距 4，分组间距 24                               │
│ └───────────┘ │                                                          │
│ [icon] 工作台 │  折叠 64px：                                             │
│ [icon] 爆款复刻│  · 仅 icon 居中，视觉轴线与展开态一致                   │
│ [icon] 媒体反推│  · 文字/分组标题隐藏，胶囊宽度收窄跟随                  │
│ [icon] 视频创作│  · 每项 tooltip + accessibleName = 中文全名（R11）       │
│ [icon] 图片生成│  · 折叠按钮箭头翻转 + tooltip 切换                       │
│ ───────────  │                                                          │
│ overline 管理 │  ⚠ HIG sidebars/layout：关键控件与信息不得放侧栏底部    │
│ [icon] 历史记录│     底部仅放非关键状态区（版本 / 同步状态），可裁切      │
│ [icon] 设置中心│                                                          │
└───────────────┴──────────────────────────────────────────────────────────┘
```

### 3.2 设置中心（左圆角子导航 + 右内容大卡片）

```
SettingsPage  ← 彻底删除旧 SettingSurface「一行一个白条」行式结构
┌ surface.card  radius=16  padding=20 ─────────────────────────────────────┐
│ 页标题「设置中心」 title 18/26   描述 caption 12/18                     │
├──────────────────────┬───────────────────────────────────────────────────┤
│ SettingsSubNav       │ SettingsPaneStack (QStackedWidget)                │
│ surface.card.subtle  │ 始终指示激活项 + 恢复上次窗格（R18）             │
│ radius=12  w=200     │                                                   │
│ ┌──────────────────┐ │ ┌ 分组卡 surface.card.subtle radius=12 ─────────┐ │
│ │ ● 外观与主题     │ │ │ 分组标题「外观」 overline 11/16 600           │ │
│ │ ○ 色彩与强调     │ │ │ ┌────────┐ ┌────────┐ ┌────────┐            │ │
│ │ ○ 显示与缩放     │ │ │ │  浅色  │ │  深色  │ │ 跟随系统│  主题三选一│ │
│ │ ○ 语言与地区     │ │ │ │ [预览] │ │ [预览] │ │ [预览] │  卡片       │ │
│ │ ○ 动效与可达性   │ │ │ └────────┘ └────────┘ └────────┘            │ │
│ └──────────────────┘ │ │ 选中 = stroke.accent 2px + 右上 ✓ 角标 (R09)│ │
│ 每项 h=40 ≥28×28     │ └──────────────────────────────────────────────┘ │
│ 选中项滑动胶囊跟随   │ ┌ 分组卡 ───────────────────────────────────────┐ │
│ (同 R16 语言)        │ │ 「强调色」  ● ● ● ●  四个圆球 ⌀32 + 外环角标│ │
│                      │ │ 「界面缩放」 100% / 125% / 150%  分段控件     │ │
│ 窄屏 <1200px：       │ │ 「视觉效果」 玻璃开关  [开/关]                │ │
│ 子导航由左列改为     │ │ 「语言」     中文 / English  下拉              │ │
│ **顶部横向标签条**， │ │ 「减弱动效」 [开/关]  → 位移 0ms，仅淡变      │ │
│ 内容区上下堆叠       │ └──────────────────────────────────────────────┘ │
│ (R04 / HIG layout)   │ 每个控件 h≥28，控件间距 12，分组间距 24 (R03)   │
└──────────────────────┴───────────────────────────────────────────────────┘
        └─ surface.floating 独立玻璃岛：[恢复默认]  [保存并应用 →]
```

### 3.3 层级叠放顺序（z-order，玻璃节制 R13）

```
 z3  surface.floating    独立玻璃岛（悬浮操作条）        ← 全屏最多 1 个
 z2  ShellSidebar        surface.glass（regular，侧栏）  ← 内容延伸到其下
 z1  surface.card        内容大卡片（L1，半透明但非玻璃）
 z0  bg.aura + bg.base   背景层（不透明，提供明暗/色彩/轮廓层次）
     ⛔ 禁止 z2 之上再叠 z2；禁止在 surface.card 内嵌套 surface.glass
```

---

## 4. 规范冲突与偏离登记（设计裁定，必须明示）

| # | 冲突 | 裁定 | 缓解措施 |
| --- | --- | --- | --- |
| D1 | [H] `liquid-glass.md` checklist 第 1 条明确「玻璃出现在卡片 / 内容容器上是缺陷」；[U] 明确要求「液态玻璃卡片 16px 圆角、半透明填充」 | **遵从用户**：本项目把「卡片」定义为 L1 内容层的**半透明提升面**（`surface.card` 92%/86% 不透明 + 高光描边 + 环境阴影），**不承担 backdrop blur**；真正的玻璃（带模糊/折射）只给 L2 功能层与 L3 悬浮岛。这样既满足视觉要求，又保留层级纪律 | 卡片不做 blur；玻璃面全屏 ≤3；`test_design_tokens` 断言卡片层无 blur 参数 |
| D2 | [P] EP11 要求「对真实动态背景做可观察的采样坐标偏移（折射）」；PyQt5/QtWidgets 无 `backdrop-filter`，Windows 10 1909 无系统 Mica/Acrylic 统一 API | 采用 **Qt 二维近似**：以 `bg.aura` 双光斑为采样源，按玻璃矩形相对光斑的坐标做**渐变偏移 + 上缘折射高光**，窗口/卡片几何变化时实时重算（非静态贴图）。**不宣称物理仿真** | 明确写进交付说明；`glass=False` / 高对比 / 无图形加速时降级为 `surface.glass.off` 不透明兜底；不引入 Win11 独占 API |
| D3 | [H] 桌面默认热区 28×28、最小 20×20；[U] 要求 ≥28×28 | **取更严者 28×28 为硬下限**，实现推荐 32×32 | 遍历断言按 28 判定 |
| D4 | [H] sidebars 建议最多两级层级；[U] 要求分组标题 | 保持**一级导航 + 分组标题**（≤2 级），不引入手风琴/浮出二级菜单作为必需项 | EP07 的 03–06 交互列为可选增强，不阻塞验收 |
| D5 | [U]「1024×700 / 1280×800 / 1680×1050：侧栏自动收起」未给阈值 | 按 HIG「按可用空间而非设备」设定 R04 阈值：<1200 强制收起，≥1400 展开，中间保持偏好。故 1024/1280 收起、1680 展开；三档均验证「跨越阈值自动切换且不打断指示器」 | 阈值集中定义在 `ui/shell/tokens.py`，便于单点调整 |

---

## 5. 规则 → 验收映射

| 规则组 | 对应测试模块 | 截图证据 |
| --- | --- | --- |
| R01/R04/R05/R17 侧栏与响应式 | `tests.test_navigation_layout` / `tests.test_ui_smoke` / `tests.test_global_responsive_layout` | 1024×700、1280×800、1680×1050 × 明暗 |
| R02/R03/R06/R12/R13 材质与 token | `tests.test_design_tokens` | 六页面双主题 |
| R07/R08/R09/R10/R11 可达性 | `tests.test_ui_smoke` / `tests.test_high_dpi` / `tests.test_interface_scaling` | 100/125/150% 缩放档 |
| R15 空态 | `tests.test_history_page` / `test_replica_page` / `test_media_reverse_page` / `test_video_creation_page` / `test_image_generation_page` | 六页面双主题 |
| R16/R18 动效与设置中心 | `tests.test_settings_card_layout` / `tests.test_visual_motion` | 设置中心双尺寸双主题 |

**全绿门槛（第 3 步，原文）**
```
python -X utf8 -m unittest tests.test_ui_smoke tests.test_navigation_layout tests.test_design_tokens tests.test_settings_card_layout tests.test_history_page tests.test_replica_page tests.test_media_reverse_page tests.test_video_creation_page tests.test_image_generation_page
```

---

*本文件由第 0 步规范精读产出；第 1 步开始前不得修改任何 UI 代码。*
