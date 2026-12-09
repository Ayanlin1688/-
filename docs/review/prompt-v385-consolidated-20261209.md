# 合并提示词：v3.8.5（冷启动 + 视觉清零 + 体检 + 发布）· 2026-12-09

> 用法：等当前所有在跑的任务结束后，整段粘贴给 WorkBuddy。这是唯一有效版本，覆盖此前分散的 v3.8.5 指令。

```text
【任务总览】
基线：main @ 1bf8089，v3.8.4 已发布（Release v3.8.4 双资产已核验）。
本轮目标：v3.8.5 —— 冷启动从 4.2s 降到 ≤2.0s，并清零已复现的视觉异常，最后重编安装器并发版。
执行顺序：P1 懒加载 → P2 排版溢出 → P3 文案一致 → P4 容器层级 → P5 首帧与按钮三态 → P6 体检脚本 → P7 验收出包。
每完成一步单独提交（feat:/fix:/test:/docs: 前缀），不要攒成一个大提交。

【P1 冷启动：8 页改懒加载】
实测基线（同一探针复测，验收以此为准）：导入 783ms、构造 MainWindow 2,596ms、首帧 756ms、合计 4,215ms。
目标：合计 ≤2,000ms，构造 ≤1,000ms，首帧 ≤700ms。
- workspace_page 保留立即构建（首屏）；其余 7 页改工厂，首次 switchTo 时构建、之后复用；
- 属性兼容：window.<page>_page 必须照旧可用（property + __getattr__ 兜底），严禁返回 None；
- QStackedWidget 用占位 widget 占位，构建后 removeWidget + insertWidget 回原索引，禁止索引错位；
- 首次构建完成后先 flush_layout 再播 180ms 切页动画，并重跑 _apply_responsive_window 的重排；
- 新增 tests/test_startup_perf.py：构造 ≤1.2s（预算写常量并注释来源 2,596ms 基线）、
  构造后仅 workspace 已建、重复访问只调一次工厂、禁止 skip、offline+offscreen 可跑。

【P2 排版溢出（复刻编辑器 3 处，已量化）】
用 QFontMetrics.boundingRect(宽, 不限高, TextWordWrap) 与 label 实际高度比对：
- 生成结果会显示在这里：w=171 h=30 需 47；
- 导入需要替换的商品：w=84 h=29 需 32；
- 提交后可在此预览视频：w=84 h=17 需 32。
修法：setWordWrap + setMinimumHeight(行数 × fontMetrics.height())，或改单行 elidedText（标题建议拆两条短句）。
禁止用调小字号掩盖溢出、禁止删文案。

【P3 文案语言一致】
StudioSwitchSettingCard 已写 setOnText('开')/setOffText('关')（settings_page.py:220-221），
但界面出现 On 与 关 并存 → 存在未覆盖的构建/retranslate 路径。
- 抽 apply_switch_text(btn) helper，在构建、语言切换、主题切换三处统一调用；
- 断言：中文环境无 'On'/'Off' 字面量；英文环境无 '开'/'关'。

【P4 容器层级（设置页新旧撞版）】
#settingsContent 已透明（theme.py:494），但 SettingsSubNav 仍是自带圆角的白卡，与 20px 玻璃外层形成两层半径断层。
- 只保留两级：外层容器 20px + 行卡 12–16px；子导航容器透明化或与行卡同半径同色，左边界与内容区对齐；
- 逐页检查工作台/电商/历史是否也有"白卡套白卡"，保留两级为止。

【P5 首帧叠加与按钮三态】
- 进入子视图（复刻编辑器、电商批量、历史详情）先 flush_layout 再播动画；禁止淡变与透明度效果在布局完成前叠加；
- 遍历所有 QPushButton/QToolButton，确保 hover/press 三态齐，时长取 SHELL_MOTION 的 hover(120)/press(100)，不许有"点了没反馈"的按钮。

【P6 交付体检脚本 scripts/ui_health_check.py】
一条命令输出六项：
1) 各页文字溢出数（期望 0）；
2) 中文环境含 On/Off 的控件数（期望 0）、英文环境含 开/关 的数（期望 0）；
3) 每页可见"白底卡片"层数（期望 ≤2）；
4) 8 页 + 3 个子视图首帧截图（temp/ui_health/*.png，不入库）；
5) 无 hover/press 规则的按钮数（期望 0）；
6) 8 页切页耗时（期望 ≤180ms）与冷启动耗时（接 P1 目标 ≤2.0s）。
脚本必须能离线跑，输出可直接贴进报告。

【P7 验收与发布】
全部门槛为真才允许出包：
- 冷启动 ≤2.0s、构造 ≤1.0s（同一探针复测）；
- 文字溢出 0、On/Off 混排 0、白卡层数 ≤2、无三态按钮 0；
- 复刻编辑器 01/02/03 三段截图，1449×876 与 1000×680 两档，文字不重叠、卡片不互压；
- 设置-外观与语言截图：开关全中文、容器只剩两级、裂缝消失；
- pytest tests -q：失败 ⊆ 14 条白名单 + 3 条已记录 flaky（history_cleanup active_ledger、
  settings_card_layout heading、video_creation_page duration fill），附 FAILED 原文；
- 版本 3.8.5 → 重编 Inno（installer.iss 不动，四页保持：许可/模式/路径/完成）→ 便携 zip →
  gh release create v3.8.5 双资产 + 两行 SHA256 + release notes（沿用「未签名」「Win11 待补」两条声明）。

【红线】
1) 只改构建方式/排版/文案/容器层级，不改配置读写、安装器 AppId 与四页行为；
2) 不许用删控件、缩字号、去文案的方式让检查通过；
3) 懒加载后不得出现切页错位、空白页、重复构建；
4) 不 force push、不改 origin，提交走 sync_github.py；
5) 每步完成后回报四行：文件 / 数字（前后对比）/ 截图路径 / commit hash。
```
