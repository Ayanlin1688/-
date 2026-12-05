# Design review: LIN AIGC 整壳

> 基线：`main` @ `85910c2`，v3.7.1，2026-12-05
> 实测环境：Windows 10 22H2 / 1400×900 / 缩放 100% / `QT_QPA_PLATFORM=offscreen` / 主题 dark（默认 `appearance.blur=false`）
> 探针：`temp/shell_probe_20261205.py`、`temp/shell_click_probe_20261205.py`
> 截图：`temp/shell_click_collapsed.png`、`temp/shell_click_expanded.png`
> 依据层：L1 `.design-rules/`（HIG，逐个读原文后引用）、L2 `D:\EP07/EP11/EP12`、L3 `DESIGN_EXTRACT.md` R01–R18 / D1–D5
> pytest 基线（2026-12-05 实测，`pytest tests -q --ignore=temp`）：**20 failed, 2147 passed, 1 skipped, 5483 subtests passed, 1 warning**（4696.78s）。测量时工作区含两处未提交改动（`ui/shell/sidebar.py` 自绘三态 + `ui/main_window.py` 启动选中，上一轮 C1/C2/C3 Fix 的越界实现）；20 个失败项分布在 i18n/language_switch/repository_sync/window_backdrop/window_geometry/window_resize/workspace_dashboard/resize_flicker/shell_skeleton(glass_island) 等，属基线既有欠账，非本评审引入。本评审全程未改任何代码；这些越界改动随后已被外部进程 revert 回 `85910c2` 基线（提交 `fb32748`）。失败清单见 `temp/pytest_baseline_20261205.txt`。

---

## Summary

整壳三件套（`ShellSideBar` / `ShellTitleBar` / `ShellContentHost`）已经接管窗口，路由、折叠压宽、胶囊几何计算都对，但**视觉上仍是 QFluentWidgets 默认 `QToolButton` 的堆叠**：每项画成带边框的方块、选中态是浅蓝实心块、启动时甚至没有任何选中项。最严重的问题是一条链：`ShellNavItem` 没有 QSS（背景不透明）＋ `ShellCapsule.lower()` 压到最底层（实测 z 序 index 0/12）＋ 首次进入不设 `set_current`，三者合起来让"滑动指示器"在最常见的启动路径上**完全不存在**（G01 直接失败），并且没有任何非颜色状态线索。总体判断：骨架方向正确（双态宽度、40px 行高、tooltip/accessibleName、对比度全部达标），但**壳层还差一次真正的外观重写**，现在属于"能跑但不像成品"。

---

## Critical

### C1 启动后没有任何选中项，胶囊停在默认几何（G01 失败）

**What**：`sidebar._items` 全为 `checked=False`；`_capsule.isVisible()` = `False`；几何停在 `(0, 0, 100, 30)`（未同步）。点击一次之后才出现，几何 `(4, 272, 56, 40)`，目标项 `(8, 272, 48, 40)`。

**Why**：`sidebars.md › Best practices`——“Extend visually rich content beneath the sidebar… To reinforce the separation…”（侧栏与内容的分层必须始终可读），而导航的位置指示是这一层唯一的空间锚点；`accessibility.md › Vision` 的对比度表（≤17pt → 4.5:1）隐含要求"当前位置"在任意时刻可见，不能等到用户点一下才出现。项目侧对应 R16/G01。

**Fix**：`main_window._build_shell_navigation()` 末尾补 `self._shell_sidebar.set_current(next(iter(self._shell_routes)))`；`ShellSideBar.set_current` 改为在 `showEvent` 后再同步一次（当前 `QTimer.singleShot(0, …)` 在窗口未 show 时会丢掉首帧）。

### C2 胶囊被压在最底层且被不透明按钮完全遮住

**What**：`ui/shell/sidebar.py:148` `self._capsule.lower()` → 实测 `rows` 子对象顺序 `['ShellCapsule', 'QVBoxLayout', 'QWidget', 'ShellNavItem', …]`，胶囊 index 0/12；点击后 `move_to()` 里的 `raise_()` 又把它抬到 index 12/12，**压到文字之上**，以 `alpha=74`（dark）在正文上盖一层 29% 主题色膜。

**Why**：`liquid-glass.md › Review checklist` 第 4 条“Labels stay monochrome over colorful content”——文字不允许被着色膜压住；`accessibility.md › Vision` 对比度按"文字与真实底色"计算，膜会改变有效底色。项目侧 R16（胶囊是**背景**，不是覆盖层）。

**Fix**（两处一起改才成立）：① `ShellNavItem` 加 `QToolButton{background:transparent;border:0;}` 且 `setAttribute(Qt.WA_TranslucentBackground, True)`；② 胶囊改为 `self._capsule.stackUnder(self._items[0])`（新增项时同样 `stackUnder`），即"项之下、rows 底色之上"，此时 `alpha` 可提到 `84`（dark）/`96`（light）而不必担心糊字。**这是对总指令 §W1.1「`lower()` → `raise_()`」的偏离，登记为 D6**（理由：`raise_()` 会把正文压在 29% 色膜下，违反上面的 HIG 引用）。

### C3 导航项没有任何 QSS，选中态只靠颜色（R09 / R14 失败）

**What**：三项实测 `item.styleSheet() == ''`，`font.pixelSize()==13`、`bold=False`（选中项也是 `bold=False`）；截图里每项是一个带 1px 描边的白底圆角方块，选中项是浅蓝实心块。`ShellNavItem` 的 `setCheckable(True)` 完全交给 Fluent 默认样式绘制。

**Why**：`accessibility.md › Vision`——"信息不得仅靠颜色传达"（本项目 R09 已把它写成硬门槛）；`motion.md › Providing feedback`“Aim for brevity and precision in feedback animations”（hover 120ms / press 100ms 必须是**自绘**的确定反馈，而不是 Fluent 默认的按下态）。

**Fix**：`ShellNavItem` 自绘三态：
- 常态 `background:transparent; border:0;`，文字 `palette()['text2']`（dark `#B8C0D4` / light `#475569`，实测 9.85:1 / 7.52:1）；
- hover：`QColor(ink, alpha 12)` 填充 + 1px `stroke.hairline`，120ms `OutCubic`（用 `QPropertyAnimation` 驱动 `hoverLevel`，与 `GlassSurface` 同构）；
- 选中：文字 `text1`（15.87:1 / 17.71:1）＋ **字重 600**（`QFont.setWeight(QFont.DemiBold)`），图标保持主色不变；
- pressed：`pressLevel` ≤100ms，`scale` 不实现（Qt 5 无 transform），改为填充加深 10%。

### C4 底部玻璃岛无条件显示，且 0 个动作

**What**：`action_bar.isVisible() == True`、`height() == 56`、`_action_layout.count() == 0`；`content_host.py:39-46` 无条件 `root.addWidget(self.action_bar)`。全仓 `add_action()` 调用点 0 处（`grep` 无命中）。

**Why**：`liquid-glass.md › Review checklist` 第 1 条“Glass appears only on floating controls and navigation… Glass on content containers is a defect”（无内容的玻璃面是缺陷）；第 2 条“Restraint… More than the few most important functional elements is a defect”。项目侧 R13「全屏玻璃面 ≤3」现在被一张 1280×56 的空白玻璃占掉一格。

**Fix**：`ShellContentHost.__init__` 里 `self.action_bar.hide()`；新增 `set_actions(list)`：非空才 `show()` 并 `setFixedHeight(px(56))`，为空 `hide()` 且不占位（`QSizePolicy` 改 `Fixed` 后 `hide()` 即不参与布局）；断言 `action_bar.isVisible() == bool(actions)`。

### C5 11 个可见控件热区 < 28×28（G14 失败）

**What**：`Indicator 42×22`、`PushButton 44×26 / 52×26 / 63×26 / 75×26 / 83×26`、`TransparentToolButton 28×24`×3、`ArrowButton 10×10`×2。

**Why**：`accessibility.md › Vision`（桌面命中区表格）：macOS 默认 **28×28 pt**、最小 **20×20 pt**；`liquid-glass.md › Review checklist` 第 7 条“Glass never shrinks hit regions below the platform minimum… 28 by 28 pt default”。项目 R07 取更严者 28。

**Fix**：`ui/shell/tokens.py` 已有 `HIT_MIN = 28`，把 `style_controls()` 里的全局 QSS 补一条 `QPushButton{min-height:%dpx;}`（`px(HIT_MIN)`），`ArrowButton` 改 `min-width/min-height px(28)` 且视觉箭头仍 10px（热区与图形解耦）；`Indicator` 高改 `px(24)` 并把宿主行高提到 `px(28)`。

### C6 断点与页变时长与设计文档不一致

**What**：`main_window.py:1380` `narrow = logical_width(self.width()) < 1160`（R04/D5 写 **1200 / 1400 三段**）；`main_window.py:105` `page_transition.animation.setDuration(120)`（R18 写 **180ms**）。

**Why**：`layout.md › Adaptability › Size classes`——按可用空间分档而不是单一阈值；`motion.md › Best practices`“Add motion purposefully… don't add motion for the sake of adding motion”，180ms 是本项目在"可感知 + 不等待"之间的裁定值，120ms 在 150% 缩放下近乎瞬切。

**Fix**：断点集中到 `ui/shell/tokens.py`：`BREAK_COLLAPSE = 1200`、`BREAK_EXPAND = 1400`，`_apply_responsive_window` 改三段；页变 `SHELL_MOTION['page']`（180）并保留 `reduced_motion()` → 0ms。

### C7 设置页仍是"一行一个白条"行式结构（G12 失败）

**What**：`settings_page.py` 仍有 `SettingCardGroup` 3 处、`addSettingCard` 16 处。

**Why**：`settings.md › Platform considerations › Desktop (macOS)`——“use a noncustomizable toolbar that remains visible and always indicates the active toolbar button… typically contains a toolbar that includes buttons for switching between views — called panes”；以及“**Restore the most recently viewed pane.**”。行式白条既没有 pane 概念，也没有"始终指示激活项"。

**Fix**：W4.6 单独立项：左 `SettingsSubNav`（`surface.card.subtle`，r=12，w=200，滑动指示器复用 R16 语言）+ 右 `PaneStack`；`<1200px` 改顶部横向标签条 + 内容上下堆叠（`layout.md`：文字放大/空间不足时横向相邻视图改上下堆叠）。

### C8 焦点环与键盘遍历覆盖不足（G14 部分失败）

**What**：全仓 `:focus` QSS 仅命中 `theme.py:138/143/145`（LineEdit/SpinBox）与 `replica_page.py:1886`（QPlainTextEdit）；`ShellNavItem` / `ShellCapsule` / 玻璃卡片 / 底部岛均无焦点样式。QTest 键序列（`Key_Tab`/`Key_Return`/`Key_Escape`/`Key_Down`）只出现在 `test_ecommerce_batch_page` 等 7 个业务组件测试，**无任何侧栏/顶栏/浮层的键盘遍历测试**。基线 `ShellNavItem.setFocusPolicy(Qt.StrongFocus)` 虽已设，但没有可见焦点环 = 键盘用户看不到停在哪。

**Why**：`accessibility.md › Mobility`——“**Keyboard-only use works on desktop**”；`accessibility.md › Vision`——“Nothing is conveyed by color alone. Every icon-only control has a text label for screen readers.”（焦点不能只靠内部状态，必须有可见反馈）。`liquid-glass.md › Review checklist` 第 7 条同样把桌面命中区纳入硬门槛。

**Fix**：在 `ui/shell/sidebar.py` 的 `ShellNavItem.paintEvent` 里，当 `hasFocus()` 时用 `QPainter.drawRoundedRect` 画 1px `palette()['accent']` 焦点环（虚线 pen，`Qt.DashLine`，`px(2)` 圆角），与选中胶囊解耦；补 `tests/test_shell_skeleton.py`：`QTest.keyClick(window, Qt.Key_Tab)` 逐项断言 `focusWidget()` 落在导航项、`Qt.Key_Return` 触发 `routeRequested`、`Qt.Key_Escape` 关闭浮层（W1.4 落地后）。焦点环用 `palette()` 取色，零硬编码。

---

## Improvements

### I1 侧栏没有品牌区，logo 还锁在隐藏的旧导航里

**What**：`sidebar._rows_layout.itemAt(0)` 是分组标题「主工作台」，不是品牌行；`main_window.py:768-773` 仍把 `brand_logo` / `user_avatar` 插进 `self.navigationInterface`（已 `hide()`）。

**Why**：`toolbars.md › Titles`——“Don't title windows with your app name”，品牌必须在**侧栏顶部**承担识别，而 48px 标题栏只放页面标题；`sidebars.md › Best practices` 要求内容延伸至侧栏之下，顶部留白应有内容。

**Fix**：`ShellSideBar` 加 `brand_row`（h=`px(56)`）：`logo_pixmap(32)` + 品牌名（展开态，`subtitle 15/22 600`）+ 折叠按钮（箭头 `‹`/`›` 随态翻转，tooltip 在「展开侧栏/收起侧栏」间切换）。「关于」迁到侧栏底部非关键区（`sidebars.md › Desktop (macOS)`“Avoid putting critical information or actions at the bottom of a sidebar”）。

### I2 页内硬编码与内外边距不统一

**What**：`workspace_page.py:153` `label(tr('工作台'), 22, '#F4F5F7', True)`；`ShellContentHost` 用 `lg=20` 外边距，而 R03 规定内容区 `24`（窄屏 `16`）；页内还有 `26/12/20` 的私有边距。

**Why**：R03 8px 栅格 + `layout.md › Visual hierarchy`（层级靠间距与字号，不靠各页各写一套）。

**Fix**：新建 `ui/shell/page_header.py`（title 18/26 + caption 12/18 + 可选面包屑/右侧操作），8 页统一替换；`#F4F5F7` 改 `materials.palette()['text1']`；宿主外边距 `px(24)`，`<1200` 时 `px(16)`。

### I3 分组标题与导航项层级不清

**What**：分组标题高 `28`、项高 `40`、间距 `4`，都是"一行"的观感；`overline 11/16 600` 已对，但缺上下留白区分。

**Why**：`sidebars.md › Best practices`——“If you need to include two levels of hierarchy… use succinct, descriptive labels to title each group”，分组的可读性来自**间距**而非字号差。

**Fix**：分组标题 `margin-top px(12)`、`margin-bottom px(4)`；项间距保持 `4`；`add_group()` 里 `label.setFixedHeight(px(28))` 不变但补 `setContentsMargins(0, px(8), 0, 0)`。

### I4 胶囊横向外扩 4px，与"内边距 8px"数值不一致

**What**：折叠态胶囊 `x=4, w=56`，目标项 `x=8, w=48`；展开态 `x=4, w=224`，侧栏 240。

**Why**：R16「胶囊圆角 10px、高 40px、与侧栏内边距 8px」。

**Fix**：`_sync_capsule` 的 `inset = px(SHELL_SPACE['xs'])`（8）直接作为左右内缩，宽度 `self._rows.width() - inset*2`，`x = inset`。

### I5 页面标题重复

**What**：内容卡片内页面自带 `22px` 大标题（截图「任务历史」），外壳标题栏又没有页面标题 → 用户看到的层级是"无页头 + 页内大标题 + 卡片再包一层"。

**Why**：`layout.md › Visual hierarchy`——一个视图只应有一个一级标题。

**Fix**：W2 + W4.1 合并处理：`ShellTitleBar` 承担「品牌名 · 页面标题」，页内改 `page_header`（title 18/26，不再 22）。

### I6 旧轨 440 行 chrome 仍在，30 处 `navigationInterface` 调用未清

**What**：`main_window.py` 内 `navigationInterface` 30 处；`_setup_navigation_chrome`(747) 到 `_harden_titlebar_drag`(1187) 为 **440 行**旧 chrome（总指令写 363 行 + 散点，实测 440）。

**Why**：非视觉项，但每一处都在 resize / 主题 / 切页路径上跑一遍（`resizeEvent` 里仍 `_update_nav_sliding_indicator`），是"假动画"与双指示器风险的来源。

**Fix**：W5 按"先迁测试、再删代码"的顺序清零，门槛 `grep -rn "navigationInterface" ui/` 只剩基类。

### I7 侧栏三种高级交互尚未实现（EP07-04/05/06，judgment）

**What**：基线 `85910c2` 的 `ui/shell/sidebar.py` 中，浮出菜单符号 `Popup`=0、`QDrag`=0、`mimeData`=0、`eventFilter`=0、`mouseMoveEvent`=0、可调宽 `nav_width`=0；仅 `setFixedWidth`=2（双态瞬跳）。即总指令 W1.4 浮出式菜单、W1.5 可调宽度、W1.6 拖拽排序**三项均未实现**，折叠态点分组项无二级浮出、展开态边界不可拖、项顺序不可持久化。

**Why**：`sidebars.md › Best practices`——“show no more than two levels of hierarchy in a sidebar”——决定了浮出二级菜单只能是**临时浮层**（不进层级树）；EP07-04/05/06 是本项目 L2 配方（总指令 §3.2 明确"侧栏直接照做"），此处判 High 而非 Critical，因为缺的是增强交互而非可用性阻断。**引用为 judgment**：HIG 无"可调宽/拖拽排序"条款，取总指令 L2 配方与 R04 断点语义。

**Fix**：W1.4 `QFrame(Qt.Popup|Qt.FramelessWindowHint)` 锚定图标右侧，进出 140ms 位移+透明度（`SHELL_MOTION['flyout']=140`），120ms 宽限防误关，`Esc`/焦点移出关闭；W1.5 展开态右侧 4px 手柄 `SplitHCursor`，`mouseMoveEvent` 按 `globalPos().x()` 实时 `setFixedWidth`，clamp `px(200)`–`px(320)` 写入 `appearance.nav_width`；W1.6 `QDrag` + 私有 mime（`application/x-shell-nav-key`），固定项工作台/设置 `setDragEnabled(False)`，落位写 `appearance.nav_order`。三者颜色/圆角走 `palette()` 与 `SHELL_RADIUS['subnav']=12`。

### I8 页面层统计卡四色、空态与列表表格未统一（W4.3/4/5）

**What**：`workspace_page.py:153` `label(tr('工作台'), 22, '#F4F5F7', True)`、168–170 行 `#9CA3AF`×5、569 行 `#A9770F`/`#D9A94E`——共 8 处硬编码色值；统计卡 `WorkspaceSummary` 仍用蓝/绿/橙/紫旧四色，非语义 token。空态仍以 `append_log('目录统计暂不可用…')` 等纯文字为主，无「图标+中文标题+中文说明+主操作按钮(≥32px)」四件（R15/G13）。列表表格 `workspace_task_table.py` 未见行高/hover/选中/斑马/6px 滚动条的统一规格。

**Why**：`color.md › Best practices`——“**Avoid hard-coding system color values in your app**”，且“semantic colors… adapt to light and dark”；`layout.md › Visual hierarchy` 要求层级靠间距与字号统一表达，而非每页各写一套；`accessibility.md › Vision` 要求正文 ≥4.5:1（统计卡旧四色需逐个给实算比值）。

**Fix**：W4.3 统计卡四色改语义 token `accent/success/warning/secondary`（从 `materials.palette()` 取），逐色给出对卡片底的对比度数字并断言 ≥4.5:1；W4.4 统一 `ui/shell/empty_state.py`（图标+中文标题+中文说明+`GlassPrimaryButton` 高 `px(32)`），六页 `objectName` 断言四件齐全；W4.5 `workspace_task_table.py` 对齐 `lists-and-tables.md`：行高 `px(40)`、hover `QColor(ink,12)`、选中胶囊同 R16、斑马 `palette()['surface']` 交替、滚动条 6px、横向滚动禁用；8 处硬编码全部改 `palette()`。

---

## Craft notes

**有没有观点？** 设计意图是清楚的：**一条极细的侧栏（240↔64）＋ 一整块内容卡 ＋ 一枚悬浮岛**，三层各司其职，玻璃只给功能层（R13/D1）。这是有主张的骨架，不是三种 AI 默认长相里的任何一种。

**现在的问题是没有签名元素。** 打开截图，能认出的只有"QFluentWidgets 默认按钮列表"：没有品牌区、没有胶囊、没有字重变化、没有分组留白。签名元素应当是——**胶囊 + 60ms 级的 hover 提亮 + 一项独有的"展开/收起"箭头语言**，这三样现在一个都没落地。删掉哪个配件？**先删底部那条 1280×56 的空白玻璃岛**（C4）：它现在是纯粹的面积浪费，也是"玻璃叠玻璃"风险的入口。

---

## What works

| 项 | 实测 |
| --- | --- |
| 双态宽度精确 | 折叠 64px（`minimumSizeHint` 覆盖生效）、展开 240px |
| 胶囊几何计算 | 与目标项 y/height 完全对齐：`(4,272,56,40)` vs 项 `(8,272,48,40)`，只差 I4 的 4px |
| 折叠态可访问性 | 每项 `tooltip` / `accessibleName` = 中文全名（R11 ✓） |
| 主题对比度 | 见下表，全部达标本项目 R08 |
| `reduced_motion` | 胶囊 `setDuration(0)` 直落，无位移 |
| `glass=False` 兜底 | `GlassSurface._base_fill()` 返回 `alpha=255`，实测可见玻璃面 2 个 |

**对比度实算（hex 计算，非目测）**

| 组合 | 实测 | 门槛 |
| --- | --- | --- |
| dark `text1 #EEF1F8` on 侧栏合成底 `(15,22,43)` | **15.87:1** | ≥7:1 ✓ |
| dark `text2 #B8C0D4` on 侧栏 | **9.85:1** | ≥4.5:1 ✓ |
| dark `text3 #8C95AE` on 侧栏 | 6.00:1 | ≥3:1 ✓ |
| light `text1 #0F172A` on 侧栏合成底 `(254,254,255)` | **17.71:1** | ≥7:1 ✓ |
| light `text2 #475569` on 侧栏 | **7.52:1** | ≥4.5:1 ✓ |
| dark `text1` on 选中胶囊合成底 `(45,58,87)` | **10.02:1** | ≥4.5:1 ✓ |
| light `text1` on 选中胶囊合成底 `(205,219,250)` | **12.84:1** | ≥4.5:1 ✓ |
| 主色 `#7893C4` 当文字 on 侧栏 | 5.79:1 | ≥4.5:1 ✓ |

> 结论：配色本身没有问题，**问题全在"画没画 / 画在哪一层 / 有没有非颜色线索"**。

---

## Platform notes

1. **macOS → Windows 翻译**：`sidebars.md` 的"用 show/hide button 折叠侧栏"在桌面 Windows 侧栏标题行落成 `‹/›` 折叠按钮；`toolbars.md › Titles` 的"窗口标题"落到原生 titleBar，**文本清空**（保留 window buttons 与拖动热区），页面标题改由 `ShellTitleBar` 承担，避免 48px 带内双标题重影（这正是 `85910c2` 修过的问题，本轮不能回退）。
2. **PyQt5 降级**：Qt5 无 `backdrop-filter`、无 `QGraphicsBlurEffect` 全窗性能可用方案；玻璃一律按 D2 的 Qt 二维近似（`bg.aura` 双光斑采样 + 上缘折射高光），并在 `glass=False` / 高对比 / 无图形加速时降级为不透明兜底。**不宣称物理仿真。**
3. **DPI**：`main_window.py:230` 的 `setContentsMargins(0, 48, 0, 0)` 是不随 `px()` 缩放的硬编码 48——Fluent titleBar 恒为 48，判定为**正确保留**（judgment），但须在 125/150/175% 截图复核不重叠。
4. **字体缺失环境**：offscreen 下 `QFontDatabase` 报 "Cannot find font directory"，截图为方框；这是测试环境缺陷，不影响判定，但**截图证据需在真机字体环境重拍**（W6）。

---

## 偏离登记（追加进 `DESIGN_EXTRACT.md` §4）

| # | 冲突 | 裁定 | 缓解 |
| --- | --- | --- | --- |
| **D6** | 总指令 §W1.1 要求胶囊 `lower()` → `raise_()`；HIG 要求文字保持单色、不被色膜压住 | **胶囊留在项之下**（`stackUnder`），同时把 `ShellNavItem` 背景改为全透明；`alpha` 提到 84/96 | 断言 `capsule.isVisible()` 且几何 ≈ 目标项；截图目视文字无膜 |
| **D7** | HIG 桌面最小热区 20×20；本项目 R07 取 28 | 全局 QSS `min-height: px(28)`，`ArrowButton` 图形仍 10px（热区与图形解耦） | `G14` 遍历断言按 28 判定，热区不改变视觉尺寸 |

---

## 施工顺序（与总指令 §5 对齐）

1. **W1.1 + C1/C2/C3**：侧栏可见性 + 选中态 + 字重（P0，先做，G01/G14 变绿）
2. **C4**：底部岛默认隐藏（独立提交，一行改动风险最低）
3. **C6**：断点三段 + 页变 180ms（与 W5.6/5.7 合并）
4. **W1.7/C5**：品牌区与热区
5. W1.2–W1.6 → W2 → W4 → W5 → W6
