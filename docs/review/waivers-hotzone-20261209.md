# 热区豁免登记：qfluentwidgets 库内部件 · 2026-12-09（v3.8.3 / V21）

> 适用测试：`tests/test_u8_a11y.py::U8A11yTests::test_interactive_hotzones_at_least_28`
> 现行豁免集合：`WAIVE = {'SwitchButton', 'Indicator', 'ArrowButton'}`（`tests/test_u8_a11y.py:27`）
> 断言：`waived >= 4`（`tests/test_u8_a11y.py:108`），即下面第 1–3 类合计 4 个实例。
> 实测环境：`QT_QPA_PLATFORM=offscreen` / `py -3.12` / MainWindow 1400×900
> + `DeleteHistoryDialog` + `PlatformPreviewDialog`（与测试同一构造路径）。

## 一、登记表

| 类名 | 实测尺寸 | 宿主与有效热区 | 指针命中 | 键盘可达 | 焦点环 | 结论 |
|---|---|---|---|---|---|---|
| `SwitchButton` | 70×22（带文字；无文字 56×22） | 整个 `SwitchButton` 宿主矩形。库内 `eventFilter` 监听自身 `MouseButtonPress/Release`，在宿主任意位置按下抬起即 `indicator.toggle()` | 整行可点，有效热区 ≥70×22，不要求指示器本身 ≥28 | `indicator` 是可勾选 `ToolButton`，`focusPolicy=TabFocus(1)`；Tab 聚焦后 Space 切换（实测 `True → False`）。必须保持 `isChecked()/setChecked()/checkedChanged` 可用 | `indicator` 的 `:focus` 绘制焦点环，须可见 | **豁免**（有效热区 = 宿主矩形） |
| `Indicator` | 42×22 | 同上，`SwitchButton` 内部指示器；自身也响应点击 | 42×22 可见，宿主内任意点命中 | 同上：Tab + Space，checked 态可读 | 同上 | **豁免** |
| `ArrowButton` | 10×10 | `SmoothScrollBar#ScrollBarGroove` 内上下箭头；有效热区 = 滚动条槽 / 所属 `ScrollArea` | 点击槽区即可滚动，10×10 只是视觉箭头 | 所属 `ScrollArea` 可 Tab 进入，方向键 / PageUp / PageDown 滚动 | 滚动条槽焦点态须可见 | **豁免**（库内部件） |
| `SpinBox` 的 `upButton/downButton` | 实测 36×36（qfluentwidgets 默认） | `SpinBox` 编辑区 | 36×36 已 ≥28，本版不触发 | Tab 进入输入框 + 方向键 / 滚轮改值 | 输入框 `:focus` | 不触发；若皮肤或缩放下出现 10×10，按 `ArrowButton` 同口径豁免 |

**关于「SpinBox 箭头 10×10」的口径说明**：执行令登记为 SpinBox 箭头 10×10，但本版实测
qfluentwidgets `SpinBox` 上下按钮固定为 36×36，未触发 28px 下限；当前审计命中的 10×10
`ArrowButton` 实际来自 `SmoothScrollBar`（侧栏 / 设置页 / 历史表 / 日志等滚动区）。
豁免按**类名** `ArrowButton` 统一覆盖这两种宿主，避免以后皮肤变化时再破线。

## 二、豁免边界（只放宽什么）

0. **T6.3 断言改判（`tests/test_u8_a11y.py`）**：豁免不再按「类名在 `WAIVE` 里」直接放行，
   而是要求**有效热区 = 宿主矩形**——`effective_hotzone(widget)` 向上找第一个
   `≥28×28` 的祖先，找到才记入 `waived`（并同时记录宿主类名与尺寸），找不到就进
   `no_host` 并断言为空。这样「豁免」从一句名单变成一条可证伪的几何断言：
   库内部件可以小，但它必须落在一个够大的、真正接收指针事件的宿主里。

1. **只放宽指针命中尺寸判定**：仅 `test_interactive_hotzones_at_least_28` 中，上述类名
   小于 28×28 时记入 `waived`，不计入 `too_small`。
2. **不豁免可访问名**：`test_accessible_names_all_pages_and_titlebar` 仍要求所有可见
   `QAbstractButton` 具备非空 `accessibleName()`。
3. **不豁免键盘可达**：`SwitchButton` 必须 Tab 到 indicator 且 Space 改变 checked；
   `SpinBox` 必须 Tab 进入且方向键可改值；滚动条箭头必须能通过键盘滚动所属区域。
4. **不豁免焦点环**：`:focus` 样式 / indicator 焦点态必须可见。
5. **不适用于业务自绘控件**：新增或自绘按钮仍按 28×28 指针热区；确需豁免须在本文件
   单列条目，附实测尺寸、宿主矩形与键盘路径。

## 三、复核方式与实测证据

```bash
py -3.12 -m pytest tests/test_u8_a11y.py -q          # 4 passed
py -3.12 -m pytest tests/test_u4_u5_fixes.py::FlyoutTriggerTests -q
```

offscreen 探针（与测试同一遍历口径）在 MainWindow + 两个对话框内命中的 `<28px` 可见交互件：

```text
SMALL SwitchButton 70 22  parent=QWidget          # 宿主整行可点
SMALL Indicator    42 22  parent=SwitchButton     # 指示器
SMALL ArrowButton  10 10  parent=ScrollBarGroove  # 滚动条上箭头
SMALL ArrowButton  10 10  parent=ScrollBarGroove  # 滚动条下箭头
```

键盘复核：设置页 `SwitchButton` 的 `indicator` 取得焦点后按 Space，
`checked` 由 `True` 变为 `False`，证明豁免未把键盘路径一并放宽。

## 四、范围豁免：T5 两个「定位不符」文件（v3.8.4 / R2 补登）

T5 清尾按 `git diff --name-only 85910c2 -- ui/` 反查列出 12 个待改组件，其中两个经复核
**不是用户可见组件**，不适用「统一 surface / token / 三态」的整改口径，登记豁免、保持零 diff。

| 文件 | 实际内容 | 为什么不改 | 复核方式 |
|---|---|---|---|
| `ui/components/platform_profiles.py`（61 行） | 单个 `@dataclass(frozen=True) PlatformProfile` + 纯函数：`text()` 取 `labels`、`price()` 返回静态示例价、`all_profiles()` 组装列表。**全文零 Qt import、零 QWidget、零绘制** | 它是「平台档案的数据表」，没有可视表面，没有 hover/press 态，没有可套用的圆角/描边/间距。硬塞 `surface.card` 只会把数据层拖进 UI 依赖 | `grep -nE "QWidget\|QPainter\|setStyleSheet\|paintEvent" ui/components/platform_profiles.py` → 0 命中 |
| `ui/components/model_options.py`（56 行） | 单个函数 `apply_model_options(...)`：读取 `core.model_parameters.model_options()`，用 `QSignalBlocker` 重建传入的 `ComboBox` 选项并恢复 `itemData`。**自己不创建控件** | 它是「绑定函数」，外观完全由调用方传入的 `ComboBox` 决定。改它等于改 `control_skin` 已覆盖的下拉皮肤，属于重复实现 | `grep -nE "= *Q[A-Z]\|QWidget\(" ui/components/model_options.py` → **3 命中，全部是 `QSignalBlocker`**（:12 / :21 / :45，局部信号屏蔽器，不是控件）；无任何控件构造 |

**边界**：本条只豁免「不进入 T5 视觉整改清单」，**不豁免**这两个文件所在页面的可见控件——
`platform_profiles` 驱动的平台多选 chip 已在 `ui/components/platform_multi_select.py` 改过，
`model_options` 驱动的下拉已由 `ui/components/control_skin.py` 的 `ComboBox` 分支统一接管。

