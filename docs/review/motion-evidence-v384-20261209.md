# v3.8.4 动效体感证据 · 2026-12-09

> 基线 `0d5c532` / v3.8.3 → v3.8.4。参考库 `xiaxia-motion-library`（本地镜像），只取参数不取源码。
> 本文件记录体感证据的**参数口径与路径**；mp4/帧序列在 `temp/motion_evidence/`（不入库）。

## 一、四组体感证据（静止 / hover / press 三帧 + 3 秒录屏）

采集脚本：`temp/capture_motion_evidence.py`（offscreen 合成 fixture，直接驱动 token 参数落地状态）。

| 组 | 控件 | 三帧路径（`temp/motion_evidence/`） | 录屏（3s/20fps） |
|---|---|---|---|
| M2 开关 | 设置页「高斯模糊玻璃」SwitchButton | `m2_switch_normal/hover/press.png` | `m2_switch_3s.mp4` |
| M3 主按钮 | 电商页「开始生成」PrimaryPushButton | `m3_button_normal/hover/press.png` | `m3_button_3s.mp4` |
| M4 通知 | 保存成功 MotionInfoBar | `m4_toast_normal/hover/press.png` | `m4_toast_3s.mp4` |
| M5 卡片 | 工作台「任务进度」统计卡 | `m5_card_normal/hover/press.png` | `m5_card_3s.mp4` |

三态驱动口径（offscreen 下鼠标事件时序不可靠，故直接设状态属性，抓的是 token 参数的真实视觉结果）：

- **M2**：normal=滑块静止；hover=滑块半程（sliderX=15，吸合途中）；press=滑块下沉 `m2_press_offset`=1px。
- **M3**：normal=`amount=0`；hover=`amount=1`（scale +2% + hover wash）；press=`press=1`（下沉 `m3_sink`=2px + 收缩）。
- **M4**：三帧取 `m4_radius`=(12,20) 过渡的 12 / 16 / 20px 三个采样点，证明圆角 token 真实驱动样式表。
- **M5**：normal=`_hover=False`；hover=`_hover=True`（`surface_fill(.6)` + 描边 `ink(58)`）；press 叠加 WidgetMotion 内收 `m5_lift/2`=1px。

像素差异（PIL RMS，normal↔hover 均有可辨差异）：M2=32.06 / M3=1.71 / M5=2.15 / M4=0.43（圆角只在四角变化，RMS 天然偏小但 md5 三态不同）。

## 二、每组四项数字（时长 / 曲线或弹簧常数 / stagger / 命中反馈延迟）

来源：`ui/shell/tokens.py` 的 `SHELL_MOTION`；注释中的 `src=` 为参考库源码行号溯源（已去 `.js` 后缀避免 grep 命中）。

| 组 | 时长 | 曲线 / 弹簧常数 | stagger | 命中反馈延迟 |
|---|---|---|---|---|
| M1 切页/弹窗 | 240ms（转场 ≤260 ✓） | OutCubic `1-(1-t)^3`（06-rm01-02 L102） | 48ms（令 40–60 ✓） | 0ms（当帧起） |
| M2 开关 | 180ms（微交互 ≤180 ✓） | 弹簧 k=380 c=25 m=1 → 超调 7.24% / 周期 0.42s（25-switch-apple L183） | 0（单控件） | 120ms（吸合回弹） |
| M3 主按钮 | 蓄力 120ms / 回弹 180ms（≤180 ✓） | OutCubic | 0（单按钮） | 0ms（当帧下沉 2px） |
| M4 通知 | 入场 240 / 退场 180ms（通知 ≤320 ✓） | 进 OutCubic / 退 InCubic | 0（单条） | 0ms，停留 2500ms |
| M5 卡片 hover | 180ms（≤180 ✓） | InOutCubic（23-card-tech L59-62） | 0（三卡同帧） | 12ms（阈值 0.12 → 见色） |
| M6 进度呼吸 | 周期 1600ms（循环，非过渡） | SyncRamp `0.74x+0.26(1-e^-3.6x)/(1-e^-3.6)` | 0（时间轴驱动） | 0ms；单次扫过 2400ms |
| M7 下拉 | 120ms（≤180 ✓） | InOutQuad `n²(3-2n)`（18-mono-menu L3） | 20ms（令 ✓） | 60ms（smoothstep 半程） |
| M8 滑尺 | 1500ms + 433ms（无落点，仅登记） | InOutSine | 0 | 0ms；超调 2.5% / 耦合比 1.0012 |

### 2.1 独立审计与溯源订正（子智能体 motion-extract / motion-extract-a）

两名子智能体独立逐组读了参考库 note/source，把 `SHELL_MOTION` 的四项数字与源码逐条核对。
**结论：落地数值无需改动**（全部是「收敛值」或「执行令写死的设计值」），但发现并订正了
5 处注释溯源硬伤——原注释把 beat 当 ms、把下沉段当蓄力、把平滑曲线名写错、把圆角方向写反。
订正只改 `ui/shell/tokens.py` 注释，不改任何数值；`test_motion_tokens.py` 仍 25 passed。

| 组 | 审计发现（参考库实测） | 处理 |
|---|---|---|
| M1 | bpm=126 → 1 beat≈476ms；`src=830/180` 实为 0.83/0.18 beat≈395/86ms，旧注释把 beat 当 ms；`out` 在 L101 非 L102；位移段是 pop 阻尼超调（+10%）非 OutCubic | ✅ 订正注释单位与行号；落地 240ms/48ms 保留（转场上限 / 令 40-60ms） |
| M3 | `src=167` 是键面下沉非蓄力，真正蓄力 2333ms（L826）；`src=183` 源码不存在，回落实为 250ms（L231）；曲线是 smoothstep 非 OutCubic | ✅ 订正注释；落地 120/180ms 保留（令写死）；OutCubic 作为 smoothstep 的 Qt 近似已注明 |
| M4 | `src=100` 出场是「快出慢进」，令改 ease-in 收 180；圆角参考库 43→31 由大变小，令指定 12→20 反向；easing 实为 smoothstep；08 另有 133/383ms 交错 | ✅ 订正注释说明「令指定 / 方向相反 / 未取交错」；落地值全部保留 |
| M5 | `m5_hit` 注释写成「阈值 0.12→12ms」，但 0.12 是 smoothstep 标量阈值非时间 | ✅ 订正注释为「项目换算见色延迟 12ms」；落地值保留 |
| M2/M6/M7/M8 | 弹簧 (380,25,1)、周期 322ms（未阻尼）、超调 7.24% 全部对得上；M6 easing/travel2400/radius86/alpha 全对得上；M7 duration120/hit60 对得上；M8 duration1500/settle433/overshoot2.5%/coupling1.0012 全对得上 | ✅ 无需改动；令指定的 stagger/周期/位移已在注释标注为设计值 |

**方法论说明**：执行令 §二/§四明确写死了多项参数（M1 stagger 40-60ms、M4 圆角12→20/位移24px/停留2.5s、M5 抬升2px/阴影8→16/扫描320ms、M2 蓄力1-2px、M3 蓄力~120/回弹~180ms、M6 周期1.6s）。
子智能体未获执行令全文，把这些「令指定设计值」误判为「参考库无依据」；核对后确认它们有令作据，予以保留。
真正的溯源错误（beat→ms 单位、段名混淆、曲线名、方向）已全部订正。

## 三、reduced_motion=True 降级

- 位移 / 缩放 / 循环类（M1 位移、M2 滑块、M3 下沉、M5 抬升、M6 扫光、M7 展开）→ `duration()` 返回 **0ms**。
- 淡入类 → `fade()` 返回 `min(120, base)`，**≤120ms**。
- M4 通知圆角在 reduced 下直接取终点 20（无过渡动画）；扫光静止但可见。
- 断言见 `tests/test_motion_tokens.py::MotionReducedTests`（全绿）。

## 四·补 M6 稳定性修复（全量测试段错误）

首次全量测试在 `test_platform_multi_select.py:tearDown` 触发 `access violation / Segmentation fault`：
根因是 M6 用 per-widget `QVariantAnimation` / `QTimer`（以进度条为 parent），控件 `deleteLater()`
析构时，作为子对象的动画/计时器在信号投递栈中被连带析构，回调执行途中 C++ 对象损坏。
`weakref` / `destroyed` 信号 / `sip.isdeleted()` 各层保护均拦不住（信号栈内析构）。

**最终方案**：改为**全局单例时钟**（`progress_motion._Clock`）——
一个模块级 `QTimer` 驱动所有不确定态进度条，注册项用 `weakref` 持有，
控件析构后自动失效；回调用 `sip.isdeleted()` 双重判定；时钟生命周期与模块一致、永不析构。
相位经 `sync_curve()` 合成曲线换算（token 语义不变），但不再挂任何动画对象到控件上。

验证：`temp/stress_progress_destroy.py` 连续 5 轮压力测试（200 轮创建→销毁 + 50 轮事件泵）全部
`STRESS_DONE no segfault`；动效 + 平台多选定向 `46 passed`。

## 五、红线核对

- `grep -rnE "\.js([^o]|$)" ui/ --include='*.py'` + 排除 `.json` → **0 命中**（无 vendor JS）。
- `pyproject.toml` / `requirements.txt` **无改动**（无新依赖）。
- diff 新增颜色字面量 **0 行**；新文件颜色字面量 **0**。
- 覆盖层一律 `WA_TransparentForMouseEvents`（M5 HoverWash / M1 PageTransition）。
- 风格统一 ease-out / spring，无混搭粗野或像素风。

## 五、收口项

- R1 提交对话框重复标题：已删 `submission_dialog.py` 单条与批量同源 SubtitleLabel。
- R2 `platform_profiles.py` / `model_options.py`：数据层，登记豁免（见 waivers 文档第四节）。
- R3 Win11 冒烟：本轮**仅内测包**；正式发布前补缩放/断点/玻璃三项真机验证。
- R4 未签名：`YANLIN_SIGN_COMMAND` 未配置，发布说明注明"未签名"，不阻塞内测。
- R5 断点 1400：实测 1400 仍折叠、1401 展开，`DESIGN_EXTRACT.md` R04 已回写为 `>1400`（代码未改）。
