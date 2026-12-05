# W1.1 执行令（可直接粘贴给 WorkBuddy）· 2026-12-05

> 用途：把评审转化为一次可执行、可验收的编码任务。审核方只出此令，不写 ui/ 代码。
> 配套附件：`docs/review/shell-review-20261205.md`（C1–C8 / I1–I8）、
> `docs/review/verdict-and-dispatch-20261205.md`（核验结论 + 12 项未重设计清单）

---

## 直接粘贴的正文

```
你是本项目唯一的前端 UI 执行方。本轮开始动代码，不再写评审文档。

【边界】
- 只改 ui/ 目录（shell、pages、components、widgets、theme、materials、tokens、动效、截图脚本）。
- core/ 一行不许改；需要新字段/新查询，先说清接口，由 Codex 加。
- 不许改 origin、不许 force push、不许换提交身份；提交说明中文，前缀 feat:/fix:/refactor:/docs:。
- 不许提交 config.json、截图、日志、temp/、打包产物。

【现状（不用再查）】
- 基线：main @ fb32748，代码内容等于 85910c2，版本 3.7.1。
- 评审已完成：见 docs/review/shell-review-20261205.md（C1–C8、I1–I8），
  以及 docs/review/verdict-and-dispatch-20261205.md（12 项未重设计清单）。
  → 不要重写评审，不要再产出计划/方案/报告交差，直接改代码。
- 已知不一致：断点 main_window.py 用 1160（应 1200/1400 三段）；页变 120ms（应 180ms）。
- 设计依据：.design-rules/references/hig/（离线可读）、DESIGN_EXTRACT.md R01–R18、
  D:\EP07_6种高级侧边栏交互_AI界面优化提示词.md、D:\EP11_液态玻璃卡片_提示词.md、
  D:\EP12_五种高级底部导航_提示词.md。

【本轮只做 W1.1 —— 侧栏可见性与选中态，其他一行先别动】

1) ui/shell/sidebar.py · ShellNavItem
   - 构造函数加 setAttribute(Qt.WA_TranslucentBackground, True)、setAutoRaise(True)、
     setFocusPolicy(Qt.StrongFocus)。
   - 自绘三态，不调用 super().paintEvent()：hover 用 QPropertyAnimation 驱动 hoverLevel
     （120ms OutCubic，palette()['ink'] alpha 12 填充，圆角 px(10)）；
     press 100ms（额外 alpha 10）；reduced_motion() 时直接赋值不走动画。
   - 选中态：QFont.DemiBold(600) + palette()['text1']；未选中：Normal(400) + palette()['text2']。
     状态不能只靠颜色（R09）。
   - 焦点环：hasFocus() 时画 1px QPen(Qt.DashLine) accent 色，内缩 1px，圆角 px(10)（G14）。

2) ui/shell/sidebar.py · ShellCapsule
   - 保留 stacked-under 关系（项背景已透明，胶囊可见），删掉 move_to() 里的 raise_()。
   - alpha 提到 dark 84 / light 96；上缘只画 1px 高光，不整圈霓虹。

3) ui/shell/sidebar.py · ShellSideBar._sync_capsule
   - 左右内缩统一 px(SHELL_SPACE['xs']) = 8：x = 8，w = rows.width() - 16，
     高度 = 目标项 height（40）。旧实现左右各外扩 4px，要修掉。

4) ui/main_window.py · _build_shell_navigation 末尾
   - 按当前页补 self._shell_sidebar.set_current(current.objectName(), animate=False)，
     保证启动即有一个选中项（G01）；ShellSideBar 再加一个 showEvent → _sync_capsule(False)。

5) 同批必须带上的两个回归修复（否则全量测试更红）
   - i18n：ui/ 层中文字面量当前 529，基线 516（test_i18n_ratchet 失败）。
     新壳里所有面向用户的文案改走 tr()，词条补进 core/i18n_catalog.py；
     不动协议、不改已有 key。
   - 语言切换：test_language_switch 断言切换英文后 8 个导航项文案要变成
     Workspace / Image generation / …；侧栏重翻必须真的生效（重翻入口不许只改标题）。

【验收（不过就别提交）】
- 定向：python -X utf8 -m pytest tests/test_shell_skeleton.py tests/test_navigation_layout.py
  tests/test_language_switch.py tests/test_i18n_ratchet.py -q
- 断言：胶囊 isVisible() 且几何 == 选中项矩形（1400×900 下应为 x=8,w=224,h=40）；
  z 序 index 0；选中项 font().weight() == DemiBold 且 != 未选中；连点 20 次不错位；
  折叠 64 / 展开 240。
- 全量：python -X utf8 -m pytest tests -q，失败数不得多于你开工时实测数（本轮开工前
  由审核方给出纯净基线；你只需不新增失败）。
- 截图：scripts/capture_shell_screens.py，四档尺寸 × 明暗 × 侧栏双态，落 screenshots/shell/。
- 提交：python -X utf8 scripts/sync_github.py --message-file <文件>，只提交这一次，
  成功后回报：改动文件清单 / 定向与全量结果 / commit 全 hash。

【纪律】
- 并行度归零：串行做，一个主题查完写完再下一个；不许一次派多个 worker。
- 增量落盘：每完成一小步就写文件，不要把改动攒到最后。
- 不许只交文档、不许把测试 skip 掉、不许硬编码色值/字号/间距（一律 materials.palette() 与 px()）。
- 中途被打断：按已落盘的文件续跑，不要从头重来，也不要问我方向。

做完 W1.1 停下，回报四行：①改了哪些文件 ②定向/全量数字 ③截图路径 ④commit 全 hash。
```

---

## 为什么不能只发一句"评审收下了，按 W1.1 → W1.2 → W1.7 → W2 → W3 开始写"

| 只发一句话会出的问题 | 本令对应条款 |
|---|---|
| 它再交一份"计划/方案/评审" | 「不再写评审文档…不要产出计划交差，直接改代码」 |
| 它只改样式不改结构 | W1.1 落到类名、属性、px、字重、z 序 |
| 它一次铺开 5 个包 → 崩在半路 | 「本轮只做 W1.1」+「做完停下回报四行」 |
| 它把 i18n 与语言切换的失败留着 | 第 5 条「同批必须带上的两个回归修复」 |
| 它擅自改 core/ 或身份/remote | 边界三条硬写 |
| 它被中断后从头重来 | 纪律：串行 + 增量落盘 + 按落盘续跑 |

---

## 审核方下一轮要做的

1. 收 W1.1 的四行回报 → 逐条对 G01/G02/G14/G16 判门。
2. 跑 `git diff 85910c2 -- ui/shell/sidebar.py ui/main_window.py`，确认是结构改动而非贴样式。
3. 抽三张截图（1000×680 / 1680×1050 × 明暗）核胶囊可见、无重叠、无横向滚动。
4. 合格 → 放行 W1.2；不合格 → 按门号列清单退回，不复述整篇指令。
