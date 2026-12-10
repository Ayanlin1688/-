# v3.8.11 交互与无障碍规范（spec-v3811-ux）· Phase 2 · 优希

> 来源：工单 `order-v3811-visual-20261211`（21 项）+ Phase1 `spec-v3811-visual`（数值已锁定）+ 基线 `baseline-v3811-20261211`。
> 职责边界：**本规范只补交互流程、信息架构、无障碍与断言口径，不改写 Phase1 任何数值/token/颜色。**
> 一切尺寸、颜色、alpha、栅格、字号均以 Phase1 为准；本文出现的数值仅为其引用与流程化，不新增、不放宽。
> 交付对象：Phase3（工程落地）、Phase4（取证门禁）。测试栈沿用项目现成的 `unittest.TestCase` + pytest + PyQt5 `offscreen`。

---

## 〇、编号与范围说明

- 断言表覆盖 Phase1 裁决表全部编号：A1–A5、B1、C1、D1–D2、E1–E3、F1–F2、G1–G2、H1–H2、I1–I5（裁决表标题口径：A–H 18 项 + I 全局 5 条）。工单概称「21 项」，本规范按裁决表编号逐条给口径，不遗漏。
- 每项「通过条件」中的实测值，一律以 Phase1 对应 token 为准；本文不重复定义数值，只说明**如何测、测什么、以何判定**。
- 高风险交互（B1 / C1 / D1 / E1 / H1 / E2）在第二章展开状态机；其余项在第五章给自动断言口径。

---

## 一、交互总则（5 条，对齐 Phase1 设计原则）

| # | 原则 | Nielsen 依据 | 在本轮的落点 |
|---|---|---|---|
| X1 | 状态可见 | #1 Visibility of system status | 选中数 n、删除 disabled、空态、焦点来源、overlay hover 都必须有可感知反馈，且对读屏可播报 |
| X2 | 防错优先、操作可逆 | #5 Error prevention / #9 Undo | 清空/删除走二次确认；确认默认焦点落在安全项「取消」；有输出文件的删除优先走回收站（项目既有 `recycle_file`） |
| X3 | 一致性 | #4 Consistency and standards | 顶部与底部「全选/清空选择/删除(n)」同源同文案同 enable（D1）；overlay 按钮全局一套行为（E1/I5） |
| X4 | 焦点归属可控、不打断 | #10 帮助用户识别诊断恢复 | 键盘/鼠标焦点语义分离（H1）；下拉展开-关闭后焦点回归且来源不残留 |
| X5 | 键盘等价 | #6 Flexibility / #7 Aesthetics minimalist | 所有新增鼠标入口（清空/全选/删除/overlay）均可 Tab 到达、Enter/Space 触发，不新增仅鼠标可达的控件 |

**返工红线继承**：禁止删控件消除重叠、禁止缩字号、禁止改断点/auto 缩放公式/`test_interface_scaling.py`/AppId/安装器四页。交互流程的增设不得违反上述红线。

---

## 二、高风险交互状态机与流程

### B1 选中态（复刻项目卡）——「加一层」状态机

**状态**：`UNSELECTED`（默认） ⇄ `SELECTED`。选中只叠加描边/浅底，**不改变操作按钮的任何属性**。

文字流程：

```
UNSELECTED --点击卡片/复选框(setChecked True)--> SELECTED --再次点击/取消(setChecked False)--> UNSELECTED
   任意状态下：下载/复制/删除 按钮始终 present、enabled、opacity=1.0、rect 不变
```

状态-属性矩阵（交互侧约束，数值引用 Phase1 `surface_selected` / `SELECT_BAR_W`）：

| 属性 | UNSELECTED | SELECTED | 是否允许变化 |
|---|---|---|---|
| 下载/复制/删除按钮 · 集合（数量+文本+objectName） | A | A（与 A 完全相等） | ❌ 不允许 |
| 上述按钮 · enabled | True | True | ❌ 不允许 |
| 上述按钮 · opacity | 1.0 | 1.0 | ❌ 不允许 |
| 上述按钮 · rect（x/y/w/h） | R | R（差 ≤1px） | ❌ 不允许 |
| 卡片描边 / 指示条 | 无 | 1px accent 描边 或 2px 主色条 | ✅ 仅此变化 |
| 卡片底色 | 常态 surface | `surface_selected` 浅底 | ✅ 仅此变化 |

**交互断言（必测）**：`setChecked(True)` 前后枚举子按钮 → 集合相等且 rect 差 ≤1px。口径见第五章 B1 行。

**高风险点**：历史缺陷是「选中后按钮消失」，本质是按钮容器被 visibility 切换或被选中态样式 `hide()`。Phase3 必须用稳定的按钮容器 objectName（沿用基线建议 `replicaCardActions`），使前后可枚举比对。

---

### C1 清空记录（图片/视频反推历史卡）——二次确认流程

**入口**：历史卡标题右侧「清空记录」文字按钮（视觉规格见 Phase1 C1：FONT.caption 12/text2、右内距 16、命中高 ≥CONTROL_H 32、hover→text1）。信息架构定位见第三章 C1 条。

文字流程（含误触防护与取消路径）：

```
点击「清空记录」
   ├─ 若历史为空 → 按钮 disabled（空态无记录可清，X2 防错）
   └─ 若非空 → 打开二次确认对话框
        ├─ 确认对话框：标题「清空历史记录？」
        │               正文「将删除全部 N 条历史记录。此操作不可撤销；
        │                      如有输出文件，可选择一并移入回收站或仅删除记录。」
        │               危险按钮「清空记录」（danger/语义红 DestructiveButton 样式）
        │               安全按钮「取消」（默认焦点在此，X2）
        ├─ 用户点「清空记录」→ 执行清空 → 历史区进入空态（ICON.lg 24 + caption/text3「暂无历史记录」，间距 12）
        └─ 取消路径（任一即中止，状态零改变）：
             点「取消」 / 按 Esc / 点对话框右上关闭 / 点遮罩外（若启用）
```

**误触防护要点**：
1. 默认焦点在「取消」，Enter 不直接触发清空（Phase3 需保证 `setDefault` 指向取消按钮）；Escape = 取消。
2. 危险按钮与取消按钮保留 ≥16px 间距，避免连点误触相邻的清空按钮。
3. 危险按钮文案用具体动作「清空记录」而非笼统「确定」，符合 Nielsen #10。
4. 有输出文件时，删除策略沿用项目既有 `recycle_file`/保留文件分支（见 `ui/history_cleanup.py` 与既有测试），清空记录 ≠ 永久删文件。

**降级接口**（自动化不可阻塞 `exec_()`，见第六章）：清空逻辑须接受可注入的 `confirm_fn`，生产默认调真实 Dialog，测试注入回调返回 `QDialog.Accepted`/`Rejected`。

---

### D1 顶部全选/删除 —— 顶↔底双向同步状态机

**控件**：顶部工具行右侧「全选本页 / 清空选择 / 删除(n)」（TOOLBAR_H 40、控件高 32、间距 8、右内距 16，数值见 Phase1 D1）与底部同功能按钮组。

**共享模型**：两者绑定同一个选择集 `selected_ids` 与同一个 `delete()` 槽；**不做两份状态**，只做两个视图。

计数 n 更新时机（状态转换表）：

| 触发事件 | `selected_ids` 变化 | 删除按钮 n | 删除 enabled | 顶部「全选本页」勾选态 |
|---|---|---|---|---|
| 勾选一行 | +id | n+1 | True | 依比例：全=Checked/部分=PartiallyChecked/无=Unchecked |
| 取消一行 | -id | n-1 | n>0 时 True，否则 False | 同上 |
| 点「全选本页」 | 置为当前页全部**可选**行 | n=可选行数 | 可选行数>0 时 True | Checked |
| 点「清空选择」 | 清空 | 0（文案回落到「删除」或「删除(0)」，与底部一致） | False | Unchecked |
| 勾选态变为不可选（如运行中任务，见既有 `DELETABLE_STATUSES` 规则） | 自动剔除 id | 相应 -1 | 依结果 | 依结果 |
| 翻页/筛选 | 仅清理不可见的选择（沿用既有筛选清除规则） | 相应变化 | 依结果 | 依结果 |

**双向同步断言**：任一操作后，顶部与底部三个按钮的 `text()` 与 `isEnabled()` 逐项相等；n 变化在**同一事件循环内**生效（不出现「顶部已更新、底部滞后一帧」的撕裂）。

**高风险点**：空选择时「删除」必须 disabled 且带 tooltip 说明原因（沿用项目 `start_button` disabled+tooltip 的既有范式）；禁止两个按钮组各自维护 `selected` 导致计数漂移。

---

### E1 / I5 overlay 按钮 —— hover 显现与命中区隔离

**行为**：删除/隐藏按钮置于缩略图右上角动作条（24×24，距框右/上 4，动作条高 32），默认 55% alpha、hover 100%（MOTION.fast 120ms 过渡），图标 text2→text1。图像内容区从 `frame.top()+32` 起，故按钮 rect 与图像 rect 不相交。数值见 Phase1 E1/I5。

文字流程：

```
鼠标进入按钮 → hover=True → 目标 alpha=1.0（120ms）→ 图标 text1
鼠标离开按钮 → hover=False → 目标 alpha≈0.55 → 图标 text2
点击按钮区域   → 命中 overlay 按钮 → 触发删除/隐藏（不被图像选择拦截）
点击图像区域   → 命中图像 widget → 触发图像选择（不被 overlay 的透明外框拦截）
键盘 Tab 到按钮 → 获得焦点，即使未 hover 也须可见（X5/focusVisible）：keyboard 焦点态 alpha 视同 hover=1.0
```

**命中区铁律**：可点击区 = 按钮自身 24×24，**不得**用覆盖整张缩略图的透明面板。`QApplication.widgetAt(图像中心点)` 必须命中图像 widget，`QApplication.widgetAt(按钮中心点)` 必须命中按钮。口径见第五章 E1/I5 行。

**高风险点 & 降级**：offscreen 截图下 hover 与 alpha 过渡不可靠（见第六章）。断言用**代码契约**：直接读按钮的 alpha 属性/style property（`overlayAlpha` 或 `property('hovered')`）与 `rect()`，而非像素取色。

---

### H1 焦点来源判定 —— 键盘环 / 鼠标清除

**目标**：键盘焦点 = 2px 主色环（`focus_keyboard`）；鼠标点击 = 1px 中性边框（`focus_neutral`）、0ms 清除主色环；禁用 widget 默认 focus 样式。数值与颜色见 Phase1 H1。

**事件判定方案（应用级事件过滤器，建议抽成共用件）**：

1. 在 `QApplication` 上安装单一事件过滤器，监听 `QEvent.MouseButtonPress` / `QEvent.MouseButtonDblClick` 与 `QEvent.FocusAboutToChange` / `QEvent.FocusIn`。
2. 维护来源标志位：`app.setProperty('lastFocusSource', 'mouse'|'keyboard')`。
   - 捕获 `MouseButtonPress`（含右键/中键按下）→ 置 `_mouse_press_active = True`，并用 `QTimer.singleShot(0, clear)` 在本轮事件派发后复位；避免长按/拖曳导致后续键盘焦点被误判为鼠标。
   - `FocusAboutToChange`/`FocusIn` 到达时：若 `_mouse_press_active` 为 True → 判为 `mouse`；否则判为 `keyboard`（Tab / 方向键 / 程序 `setFocus` 且非鼠标上下文）。
3. 焦点目标 widget 依据来源设置 `focusSource` 动态属性（`'keyboard'` / `'mouse'`）并 `polish()` 重绘样式：
   - `focusSource=keyboard` → 2px 主色环；
   - `focusSource=mouse` → 1px 中性边框，**样式表中不含主色**，确保 0ms 后无蓝像素残留。
4. 全局禁用 `QComboBox` 等 widget 的默认 focus rect（Phase1 要求），只走本过滤器统一绘制。

**下拉展开/关闭的焦点归属**（针对 H1「打开后残留蓝边」根因）：

| 场景 | 触发 | 焦点来源 | 期望环 |
|---|---|---|---|
| Tab 到下拉 | 键盘 | keyboard | 2px 主色环 |
| 鼠标点下拉箭头展开 | 鼠标 | mouse | 1px 中性，无蓝环 |
| popup 内方向键导航 | 键盘 | keyboard（popup 列表） | 列表项高亮，非下拉蓝环 |
| popup 关闭（选中/Esc） | 任意 | **继承打开前来源** | 回归 combo：若打开前为 mouse → 无蓝环；若 keyboard → 恢复 2px 环 |
| 鼠标点击 combo 后焦点仍在 combo | 鼠标 | mouse | 立即清除蓝环，仅留 1px 中性 |

> 关键：popup 关闭时必须把 `focusSource` 复位为「打开前记录的值」，防止焦点回归瞬间闪出主色环——这正是 3.8.10 的可见 bug。

**焦点环像素断言**：用 `QStyleOptionButton`/`QStyleOptionComboBox` + `style().subElementRect()` 取焦点矩形，或 `QImage` 抓 widget 后检查边框像素颜色是否等于 `focus_keyboard`/`focus_neutral`（口径见第五章 H1 行，沿用项目既有像素断言范式）。

---

### E2 复选框与开关 —— 拆行 vs 16px 分隔的可用性决策

**对象**：「全选失败」复选框（筛选/选择语义）与「图片自适应」开关（显示偏好语义）。二者同行重叠是缺陷；Phase1 允许「拆两行」或「同行 +16px 分隔」。

**决策：推荐拆成两行**（并给出可编码的响应式规则）。

| 维度 | 拆两行（推荐） | 同行 +16px 分隔 |
|---|---|---|
| 语义分组 | 两类语义分属独立行，扫描路径为单列，符合格式塔接近性 | 两类语义挤在一行，易被当成同一组控件 |
| 误触率 | 低：复选框与开关不相邻，无连点误切风险 | 中：两控件水平紧邻，快速连点易把筛选当偏好切换 |
| 扫描效率 | 单列垂直扫描，标签与控件一一对应，读屏顺序清晰 | 需左右扫视并区分两个标签，认知负荷略高 |
| 窄/小屏 | 天然适配，无二次重叠风险 | 宽度不足仍需回退换行，规则复杂 |
| 适用条件 | 通用默认 | 仅当结果条很宽且该区域已有稳定双列惯例时 |

**结论**：默认拆两行，第二行 top = 第一行底 + 8（Phase1 E2 换行口径）；窄屏同策略。仅当容器宽度足够容纳「两控件 rect 间隙 ≥16px」时，才允许同行方案。无论哪种，**两控件矩形不相交、控件不删**是硬断言（见第五章 E2 行）。

---

## 三、信息架构

### G1 设置页标题层级 —— 避免两次应用名

**现状**：chrome 左侧已有品牌「LIN AIGC 自动化客户端」，内容区顶部又出现一次，重复且不对称。

**决策**：采用 Phase1 G1 的**方案 B——页级标题「设置」**（而非纯删除留白）：

```
层级结构：
  [chrome/左侧栏]  品牌「LIN AIGC 自动化客户端」   ← 全局身份，唯一一次
     └─ [内容区]  页面标题「设置」 FONT.title 20/text1   ← 页级身份，表明当前位置
           └─ 设置分组卡片（padding 16，与左栏首项基线差 ≤2px）
```

理由：
- 用户需要「我在哪」的定位信息，完全删掉标题会让内容区失去页面级锚点（Nielsen #1/#4）；页级标题「设置」提供定位但**不复述应用名**，满足「文本计数=1（应用名）」断言。
- 品牌（全局）与页标题（局部）分层清晰，避免 chrome 与内容区各喊一次应用名。

**IA 断言**：内容区不含应用名字串（grep 可见文本节点计数为 0），页标题文本 == 「设置」，页面应用名总出现次数 == 1（仅 chrome）。口径见第五章 G1 行。

### C1 清空入口可发现性与一致性

- **位置**：历史卡标题**右侧**文字按钮，与标题同一 QHBoxLayout、Qt.AlignBaseline（基线差 ≤1px），符合「卡片操作放标题行右端」的通用模式。
- **可发现性**：默认 text2 可见（非 hover 才显），hover→text1 提供反馈；命中高 ≥CONTROL_H 32（≥触控下限），不因文字小而难点。
- **一致性**：文案「清空记录」与 C1 工单、确认对话框危险按钮「清空记录」一致；与同页其它文字按钮（如「清空选择」）同字体/同高/同右内距，形成统一的文字按钮族。
- **空态兜底**：无记录时按钮 disabled + tooltip「暂无记录可清空」，避免空点击与读屏困惑。

---

## 四、无障碍清单（a11y）

> 数值与对比度一律引用 Phase1，不在此重造。勾选式清单，Phase3/Phase4 逐条核对。

### 4.1 键盘可达性
- [ ] C1「清空记录」可 Tab 到达，Enter/Space 触发二次确认；空历史时 disabled 且不可聚焦（或被聚焦且有 tooltip 说明）。
- [ ] D1 顶部「全选本页/清空选择/删除(n)」三个按钮可 Tab 到达，Enter/Space 触发，与底部行为一致。
- [ ] E1/I5 overlay 删除/隐藏按钮可 Tab 到达；键盘焦点态下即使未 hover 也须可见（alpha 视同 hover=1.0），Enter/Space 触发删除/隐藏。
- [ ] 所有新增按钮的 Tab 顺序符合视觉阅读顺序（从左到右、从上到下），无跳序、无陷阱。
- [ ] 危险操作确认对话框：Tab 顺序为「取消 → 清空记录」，默认焦点在「取消」，Esc 关闭=取消。

### 4.2 焦点可见
- [ ] 键盘焦点环 = 2px 主色环（`focus_keyboard`），符合 Phase1 H1；鼠标点击后 0ms 内无主色像素残留，仅 1px 中性边框（`focus_neutral`）。
- [ ] 下拉 popup 关闭后焦点回归 combo 且不闪出蓝环（H1 焦点归属规则）。
- [ ] 选中的表格行/卡片单元格不额外绘制默认 focus frame（沿用既有 `State_HasFocus` 屏蔽测试）。
- [ ] overlay 按钮键盘聚焦态可见性不依赖 hover（键盘用户无法 hover）。

### 4.3 对比度（直接引用 Phase1 §2.2 WCAG 校验值，达标即可）
- [ ] 徽章：success 7.4:1(d)/4.6:1(l)、warning 7.8:1(d)/4.7:1(l)、error 5.2:1(d)/5.9:1(l) —— 均 ≥4.5:1。
- [ ] 选中底：`text1 on surface_selected` 12.4:1(d)/16:1(l)。
- [ ] 焦点环对邻面 5.7:1(d)/5.2:1(l)（非文字指示 ≥3:1）。
- [ ] `text3 on surface` 5.9:1(d)/6.4:1(l)（空态/说明文字）。
- [ ] overlay 图标 text2→text1 在 alpha 背景上的合成对比度不低于 Phase1 基准；测试复用既有 `_luminance/_contrast` helper 口径。

### 4.4 读屏/语义（accessibleName 与确认提示）
- [ ] 危险操作有明确 accessibleName：
  - C1「清空记录」→ `mediaReverseClearHistory` 的 accessibleName=`清空全部历史记录`（含范围「全部」，fe-history 已落地）。
  - D1/历史页批量删除 → `historyBatchDelete` 的 accessibleName=`删除已选中的 N 项`（n 变化时名称随之更新，读屏可播报最新计数；fe-history 已落地，新增 0→1 计数同步断言）。电商任务列表顶部删除(n)同理（fe-ecommerce）。
  - E1 overlay 按钮 → `删除第 X 张图片` / `隐藏第 X 张图片`（含对象定位，不只说「删除」）。
- [ ] 确认对话框标题与正文可被读屏完整播报；危险按钮与取消按钮有区分性名称，不都叫「确定」。
- [ ] disabled 的删除/清空按钮带 tooltip 说明原因（如「请先选择记录」/「暂无记录可清空」），读屏可感知。

### 4.5 状态可见（对读屏可感知）
- [ ] 选中数 n 变化通过按钮 accessibleName 或专用 live 区域播报，不只靠视觉数字变化。
- [ ] 删除按钮 disabled/enabled 状态变化可被读屏感知（非仅靠置灰）。
- [ ] 清空后空态文案「暂无历史记录」为可读文本节点（非纯绘制图片），读屏可读取。
- [ ] 焦点来源切换（键盘/鼠标）不改变控件可访问名称，只改变视觉样式。

---

## 五、可验证断言口径（Phase3/Phase4 直接用）

**统一测试基座**（沿用项目现成写法，所有断言在此上下文编写）：

```python
import os, tempfile, unittest
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from tests.qt_scale_support import flush_layout, reset_interface_scaling   # 布局沉降

class UxAssertions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    def _window(self):
        from core.config_manager import ConfigManager
        from ui.main_window import MainWindow
        temp = tempfile.TemporaryDirectory()
        mgr = ConfigManager(Path(temp.name) / 'config.json'); mgr.load_config()
        w = MainWindow(mgr, network_time=False, model_sync=False)
        w.resize(1400, 880); w.show(); QTest.qWait(300)
        flush_layout(w)          # 关键：政策行/卡片几何稳定后再测 rect
        return temp, w
```

**符号约定**：`rect 差 ≤1px` = 四边 `abs(a-b) ≤ 1`；`集合相等` = 子按钮 `(count, text, objectName, isEnabled, opacity)` 五元组序列相等；unittest 断言均可直接替换为 pytest assert。

**运行期取值口径（已与 fe-foundation 对齐）**：断言表中出现的度量 token 名（如 `DROPZONE_H`/`COMBO_MIN_W`/`FOCUS_RING_W`/`BADGE_H` 等）运行期一律用 `tokens.METRICS['NAME']` 取值——该字典已随 `set_interface_scale()` 缩放，**不要再套 `tokens.px()`**；`SPACE`/`RADIUS`/`FONT`/`MOTION` 用字典下标（如 `tokens.SPACE['lg']`、`tokens.MOTION['fast']`、`tokens.FONT['micro']`）；颜色用 `ui.materials.palette()['NAME']`（即 `ui.palettes.THEMES`），不硬编码 HEX。五件共用件从 `ui.components.ui_visual_common` 导入：`make_badge(kind,text)`、`apply_selected(widget,on)`、`apply_selected_row(widget,on)`（D2 行选中：浅底+2px 主色条）、`OverlayActionButton`、`FocusSourceFilter`。

| 项号 | 断言方式（测试代码口径） | 通过条件（数值引用 Phase1） |
|---|---|---|
| A1 | 取两 dropzone 容器 `dl`,`dr`：`assertLessEqual(abs(dl.y()-dr.y()),1)`；说明 label 矩形与卡片头部 header：`assertFalse(label.geometry().intersects(header.geometry()))`；`assertEqual(dl.height(), DROPZONE_H)` | 顶边 y 差 ≤1；说明与头部不相交；盒高 = DROPZONE_H(200)；水平间隙 ≥16 |
| A2 | 每 dropzone 内按 `text()` 计数按钮：`cnt = [b for b in zone.findChildren(QAbstractButton) if b.text()=='手动上传']`；`assertEqual(len(cnt),1)`，图片列同理；「导入」按行计=2 | 每个文案唯一入口=1（导入按行=2）；保留按钮 rect 不相交、距盒底 16、高 CONTROL_H(32) |
| A3 | URL 行 `url_row` 与 dropzone 比左右边：`assertLessEqual(abs(url_row.x()-dz.x()),2)`；导入按钮 `assertEqual(btn.width(), URL_BTN_W)`；两列 URL 行底边差 ≤1 | 与 dropzone 左右差 ≤2；按钮宽 = URL_BTN_W(72)；行底边差 ≤1 |
| A4 | 下拉探针宽：`assertGreaterEqual(model_combo.minimumWidth(), COMBO_MIN_W_MODEL)`、`version_combo ...≥ COMBO_MIN_W`；长 id 显示走 `QFontMetrics.elidedText` + tooltip 全文；`assertEqual(font.pointSize(), FONT.body)` | 模型 ≥160、版本 ≥140；id 完整/elide+tooltip；字号未下调 |
| A5 | 标题与说明同 QHBoxLayout 且 `assertLessEqual(abs(title.geometry().bottom()-desc.geometry().bottom()),1)`；说明右缘距卡右 16 | 基线差 ≤1(BASELINE_TOL)；右内距 16 |
| B1 | 枚举按钮容器 `replicaCardActions` 子按钮 五元组快照 `snap()`；`before=snap(); apply_selected(card, True); after=snap()`；`assertEqual(before, after)`；逐对 `assertLessEqual(abs(r1.left()-r2.left()),1)` 等；另断言 `card.property('selected')==True`、`card.property('v3811Selected')==True`（`apply_selected` 写入的锚点） | 前后集合完全相等、rect 差 ≤1、无 visibility 变化、enabled 恒 True、opacity 恒 1.0；选中层只写 widget 自身属性，不遍历子控件 |
| C1 | 入口 `findChild(QToolButton,'mediaReverseClearHistory')`：`assertEqual(btn.text(),'清空记录')`、`assertEqual(btn.accessibleName(),'清空全部历史记录')`、`assertEqual(btn.minimumHeight(),CONTROL_H)`；空历史 `assertFalse(btn.isEnabled())` 且 tooltip==「暂无记录可清空」。确认：`MediaReversePage.clear_history(record_count, confirm_fn=lambda n: QDialog.Accepted)`；确认框 builder `mediaReverseClearConfirmDialog` 标题「清空历史记录？」、危险按钮 `mediaReverseClearConfirmBtn`、取消按钮 `mediaReverseClearCancel` 且 `hasFocus()/isDefault()`、footer spacing==SPACE.lg(16)；确认后 `assertIn('暂无历史记录', page.empty_label.text())`（`empty_label`→`mediaReverseHistoryEmptyTitle`，可读 QLabel）；取消路径 confirm_fn 返回 Rejected 时记录数不变 | 确认弹窗出现且默认焦点在取消；确认后空态文案出现；取消/空历史时记录数与按钮状态零改变；命中高 =CONTROL_H(32) |
| D1 | **按 objectName 配对，不按显示文案查**（fe-ecommerce 定名）：`pairs=[('ecommerceTopSelectPage','ecommerceBottomSelectPage'),('ecommerceTopClearSelection','ecommerceBottomClearSelection'),('ecommerceTopDeleteSelected','ecommerceBottomDeleteSelected')]`；每类选择事件后逐对 `assertEqual(top.text(),bottom.text())`、`assertEqual(top.isEnabled(),bottom.isEnabled())`、`assertEqual(top.toolTip(),bottom.toolTip())`、`assertEqual(top.accessibleName(),bottom.accessibleName())`；显示文案按语义包含校验（`assertIn('全选',…)`、`assertIn('清空',…)`、`assertIn('删除',…)`），**不逐字锁死**；空选 `assertFalse(delete.isEnabled())` 且 tooltip 非空 | 顶/底 text、enable、tooltip、accessibleName 逐项相等、同帧生效；删除按钮 accessibleName 随 n 更新为「删除已选中的 N 项」、清空按钮 accessibleName=「清空选择」；空选删除 disabled+tooltip；不滚动即可见三按钮；命中高=CONTROL_H(32)、间距 8、右内距 16、工具行高 TOOLBAR_H(40) |
| D2 | 用 foundation `apply_selected_row(row, True)`：断言 `row.property('selected') is True`、`row.property('selectionBarWidth')==tokens.METRICS['SELECT_BAR_W']`；左条 `bar=row.property('selectionBar')`（或 `row.findChild(QWidget,'v3811SelectionBar')`），`assertEqual(bar.rect().width(), SELECT_BAR_W)`、`assertEqual(bar.rect().height(), row.height())`、`assertEqual(bar.x(), 0)`；截图 `QImage` 取行内像素统计高饱和占比 `assertLessEqual(s, 0.20)`；复选框颜色与按钮集合不变 | 行内高饱和像素 S≤20%；左条 =SELECT_BAR_W(2) 且等高、贴左缘 x=0；左条 `WA_TransparentForMouseEvents` 不拦点击；复选框仍 accent；底色 = surface_selected；按钮集合/geometry 不变 |
| E1 | `assertFalse(btn.geometry().intersects(image.geometry()))`；`QApplication.widgetAt(img.mapToGlobal(img.rect().center()))` 命中图像而非按钮；`widgetAt(btn 中心)` 命中按钮；alpha 属性断言（见第六章） | rect 不相交；点图像命中图像、点按钮命中按钮；alpha 0.55→1.0（120ms） |
| E2 | 两控件 `cb`,`sw`：`assertFalse(cb.geometry().intersects(sw.geometry()))`；同行时 `assertGreaterEqual(sw.x()-cb.geometry().right(), SPACE.lg)`；换行时 `assertGreaterEqual(sw.y()-cb.geometry().bottom(), 8)`；`assertEqual(控件数量, 原值)` | 矩形不相交；同行间隙 ≥16 或换行 top=底+8；控件未删 |
| E3 | 标题 `title` 与按钮组 `actions`：`assertGreaterEqual(actions.x()-title.geometry().right(), SPACE.md)`；长标题 `elidedText` + tooltip 全文；按钮 rect 完整可见 | 间隙 ≥12；elide 生效且 tooltip=全文；标题最多 2 行不压按钮 |
| F1 | 列宽 `assertGreaterEqual(header.sectionSize(类型列), COL_TYPE_MIN)`、产品列 ≥ COL_PRODUCT_MIN；任务名列 sizePolicy=Stretch；两两徽章 rect `assertFalse(intersects)`；任务名 tooltip=全名 | 类型 ≥96、产品 ≥120、任务名 Stretch(≥240)；徽章两两不相交；tooltip 全名 |
| F2 | 行高 `assertEqual(table.rowHeight(0), TABLE_ROW_H)`；徽章文字与时间 label 的 `geometry().bottom()` 差 ≤1；单元格 `alignment() & Qt.AlignVCenter` | 行高 40；基线差 ≤1；全部垂直居中；时间列右内距 16 |
| G1 | 遍历内容区文本节点：`assertNotIn('LIN AIGC 自动化客户端', content_texts)`；页标题 `assertEqual(title.text(),'设置')`；全页应用名出现次数=1 | 内容区无应用名；应用名文本计数=1；页标题「设置」FONT.title 20 |
| G2 | 内容卡 `m=card.contentsMargins()`：`assertEqual(m.left(),m.right())`、`abs(m.top()-16)<=2`；左栏首项与内容标题文字基线差 ≤2；起点 y 差 ≤2 | padding 左右差 ≤2(=16)；标题基线−首项基线 ≤2；顶部同一 y |
| H1 | 键盘：`QTest.keyClick(combo, Qt.Key_Tab)` → 读 `combo.property('focusSource')=='keyboard'` 且焦点环矩形框宽=2、像素色≈focus_keyboard；鼠标：`QTest.mouseClick(combo, Qt.LeftButton)` → `property('focusSource')=='mouse'`，边框宽 1、无主色像素；popup 关闭后重复断言 | Tab 后 2px 主色环；点击后 1px 中性、0ms 无蓝像素；popup 关闭后来源不残留 |
| H2 | 策略行 `assertEqual(row.height(), ROW_H)`；标题/开关/下拉 `assertLessEqual(abs(w.rect().center().y()-row.rect().center().y()),1)` | 行高 56；各控件中心 y 与行中心差 ≤1 |
| I1 | `scripts/ui_symmetry_check.py` 输出「同级控件左右留白差 >2px」清单；单测中 `assertEqual(len(report),0)` | 留白差清单为空；坐标落 8/16 栅格；微距仅 4/8/12/16/24 |
| I2 | 同父级徽章/文字/按钮两两 `intersects` 清单为空；徽章高 20、padding-x 8、FONT.micro 11、RADIUS.badge=4；对比度 helper ≥4.5:1 | 相交清单为空；徽章规格符合 Phase1；对比度达标 |
| I3 | 遍历所有 QComboBox：`assertGreaterEqual(cb.minimumWidth(), COMBO_MIN_W)`（模型 160）；弹出项高 ≥32 | 下拉宽 <140 清单为空；字号未下调；elide+tooltip |
| I4 | 复用 B1 快照法于选中行/卡：按钮集合变化清单为空；选中底高饱和占比 S≤20% | 按钮数量变化=0；仅 surface_selected+描边/2px 条 |
| I5 | 同 E1：overlay 按钮 rect 与图像内容 rect 不相交；`widgetAt` 命中测试；alpha 属性 0.55→1.0 | rect 不相交；点图像仍触发选择；命中区仅 24×24 |

> 说明：`QFontMetrics.elidedText`、`QStyleOptionButton`、`QImage.pixelColor`、`patch.object(...,'exec',...)` 均为项目既有测试已使用的 API，Phase3 可直接复用，无需引入新依赖。

---

## 六、高风险交互与降级方案

### 6.1 二次确认被跳过：`QDialog.exec_()` 阻塞 → 可测试回调接口

**问题**：`exec()`/`exec_()` 在 offscreen 自动化里会阻塞事件循环；项目既有测试用 `patch.object(DeleteHistoryDialog,'exec', confirm)` 把 `exec` 替换成回调（见 `tests/test_history_cleanup_ui.py`），依赖 patch 私有方法，脆弱。

**规范做法（Phase3 落地）**：把确认抽成**可注入依赖**，签名建议：

```python
# fe-history 已按此签名落地，可直接测：
def clear_history(self, record_count=None, confirm_fn=None, on_clear=None):
    """confirm_fn(count) -> QDialog.Accepted | QDialog.Rejected
       生产默认：mediaReverseClearConfirmDialog（内部构造对话框并 exec）；
       测试：注入 lambda count: QDialog.Accepted / Rejected。"""
    confirm_fn = confirm_fn or self._default_clear_confirm   # builder: mediaReverseClearConfirmDialog
    if confirm_fn(record_count) != QDialog.Accepted:
        return False            # 取消路径：状态零改变
    (on_clear or self._do_clear)()
    return True
```

- 生产：`confirm_fn=None` → 真实对话框 `mediaReverseClearConfirmDialog`（标题「清空历史记录？」、危险按钮 `mediaReverseClearConfirmBtn`「清空记录」、取消 `mediaReverseClearCancel` 且 `setDefault`+`setFocus`、footer spacing=SPACE.lg 16、Esc/取消/关闭均 reject）。
- 测试：注入回调，断言三条路径——确认执行、取消不执行、空历史按钮（`mediaReverseClearHistory` disabled 时）回调**不被调用**。
- 兼容：保留 `patch.object(...,'exec', confirm)` 作为过渡手段，但新代码优先注入接口，避免阻塞与私有 patch。

**确认后异步**：若清空涉及文件删除/线程（沿用 `cleanup_local_cache` 的后台模式），测试用既有 `wait_idle()`/`wait(condition)` 轮询，不看弹窗像素。

### 6.2 overlay hover 在 offscreen 不可见 → 代码契约断言替代像素断言

**问题**：offscreen 下 `QEvent.Enter`/`Leave` 与 120ms alpha 过渡截图不可靠，像素比对 flaky。

**规范做法**：断言**属性契约**而非像素。`ui.components.ui_visual_common.OverlayActionButton` 已暴露以下只读契约（无需另造属性名）：

- `btn.overlayAlpha()` 与 `btn.property('overlayAlpha')`：默认 0.55，`_hovered` 或键盘焦点时 =1.0；`btn.focusSource()` 与 `btn.property('focusSource')`：`keyboard`/`mouse`；`btn.property('transitionMs')`：= `tokens.MOTION['fast']`。
- hover 断言：`app.sendEvent(btn, QEvent(QEvent.Enter))` → `assertAlmostEqual(btn.overlayAlpha(), 1.0)`；`QEvent.Leave` → 回落 ≈0.55。
- 过渡时长断言：`assertEqual(btn.property('transitionMs'), tokens.MOTION['fast'])`，不在 offscreen 量测逐帧。
- 命中/几何断言用 `QApplication.widgetAt()` 与 `geometry().intersects()`（这两项 offscreen 稳定）。
- 键盘焦点兜底断言：Tab 聚焦 overlay 按钮且 `focusSource()=='keyboard'` → `overlayAlpha()==1.0`（键盘用户无法 hover 的兜底）；鼠标来源不触发此分支。
- 生命周期断言：`FocusSourceFilter.uninstall()` 后 `app.property('lastFocusSource')` 不再被刷新，供测试隔离。

**保留人工取证**：hover 的**视觉**正确性（图标 text2→text1、alpha 观感）仍按工单要求用带数据的 1449×876 实机截图（明暗各一张）人工比对；自动门禁只认代码契约，两者分工写入 Phase4 取证清单。

---

## 七、与 Phase1 / Phase3 / Phase4 的对齐说明

- 本规范所有数值均引自 `spec-v3811-visual`，未改写任何 token、颜色、alpha、字号、栅格、断点或缩放公式。
- Phase3：按第二章状态机实现交互依赖。**五件共用件 fe-foundation 已落地于 `ui/components/ui_visual_common.py`**（`make_badge`、`apply_selected`、`apply_selected_row`、`OverlayActionButton`、`FocusSourceFilter`），直接复用、勿另造；断言所需 objectName 一并落地（如 `replicaCardActions`；overlay 按钮已有稳定 objectName `v3811OverlayButton`）。焦点来源过滤器需在 MainWindow 初始化时创建一次并持有引用（`self.focus_source_filter = FocusSourceFilter(self)`），否则 H1 焦点环不生效。
- 已回填的确定 objectName：foundation 固定 `v3811OverlayButton`（overlay 按钮）、`v3811Badge`（徽章）；fe-history 已定名 C1 清空入口 `mediaReverseClearHistory`、确认框 `mediaReverseClearConfirmDialog`、危险按钮 `mediaReverseClearConfirmBtn`、取消按钮 `mediaReverseClearCancel`、空态 `mediaReverseHistoryEmptyTitle`（别名 `page.empty_label`）、批量删除 `historyBatchDelete`——第五章 C1 断言与 4.4 读屏清单已按此回填。
- Phase4：第五章断言表 = `scripts/ui_symmetry_check.py` 与新增 pytest 用例的验收清单；第六章降级方案用于消除 flaky；截图取证按工单口径（1449×876、明暗各一张、带真实数据）。
- 已回填 fe-ecommerce 命名：D1 顶/底六按钮 `ecommerceTop(SelectPage|ClearSelection|DeleteSelected)` / `ecommerceBottom(SelectPage|ClearSelection|DeleteSelected)`，共享 `self._selected` 与 `_sync_toolbar()` 同帧更新；D2 用 `apply_selected_row`（契约 `selectionBarWidth` / `v3811SelectionBar`）。第五章 D1/D2 断言已按此回填。
- **D1 显示文案兼容裁决（体验侧同意，留痕）**：规范示例文案「清空选择 / 删除(n)」为语义示意，非逐字硬约束。fe-ecommerce 实际显示「全选本页 / 清空 / 删除 {count} 个」，因 `test_ecommerce_task_list.py:531`、`test_ecommerce_page.py:1078` 对该文案逐字断言、改动会引入回归，故保留显示文案；读屏口径由 accessibleName 承担（清空→「清空选择」、删除→「删除已选中的 N 项」），与规范一致。**裁决：断言按 objectName 配对 + 语义包含校验，不逐字锁死显示文案**；此为可发现性等价、a11y 达标的合理兼容，不违反 Phase1 任何数值。
- 仍未决项（需 fe-replica 确认，不影响已定项）：B1 复刻卡数据 fixture 与按钮容器 objectName `replicaCardActions`；overlay 按钮 accessibleName 中「第 X 张」的序号来源。命名确定后按实际替换断言占位名即可，判定条件不变。
