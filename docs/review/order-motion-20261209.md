# 动效参考接入 + 收口执行令 · 2026-12-09

> 起草：lead（审核）｜执行：WorkBuddy｜基线：`main @ 0d5c532`，v3.8.3
> 参考库：`https://github.com/xiaxia-motion/xiaxia-motion-library`（MIT），本地镜像
> `%USERPROFILE%\.workbuddy\skills\xiaxia-motion-library\repo\`（catalog.json / INDEX.md / notes / source 全量离线）

## 一、能不能接（结论）

**能，而且是"参考手法"而不是"拷源码"。** 该库是原生 Canvas/CSS/JS，本项目是 PyQt5，
唯一可迁移的是**参数与手感**：缓动曲线、弹簧刚度/阻尼、时长、层级 stagger、命中反馈延迟。
**禁止**把 JS 拷进仓库、**禁止**引入新依赖，参数一律落进 `ui/shell/tokens.py` 的 `SHELL_MOTION`。

使用纪律（照抄 skill 的要求）：一次只取 1–3 组；读 `notes/note-XX.md` 的原片中文提示词拿意图，
再看 `source/<组号>.js` 理解实现，产出必须换成项目自己的配色/圆角/间距/字号。

## 二、本项目建设范围 → 组号映射（只做这 8 组，别扩散）

| # | 我们的组件 | 参考组 | 要提炼的参数（写进 notes/实现注释） |
|---|---|---|---|
| M1 | 窗口切页淡变 + 弹窗进出场 | `06-rm01-02 墨滴展开`、`06-rm01-03 横向拉开` | 展开原点锚定、stagger 间隔（40–60ms）、ease-out 曲线 |
| M2 | 设置里的开关（高斯模糊玻璃/减弱动效/自动识别模型/失败重试） | `25-switch-glass 液态玻璃开关`、`25-switch-apple 极简苹果开关` | 轨道↔滑块半径比、按下蓄力位移（1–2px）、松手阻尼回弹（k/c） |
| M3 | 主按钮「开始生成」 | `21-diffuse-charge 蓄力发送` | 按压蓄力时长（~120ms）、松手回弹（~180ms）、与进度态的衔接 |
| M4 | InfoBar / 通知（保存成功、模型同步） | `08-rm16-01 流体通知岛`、`17-ice-toast 设置已保存提示` | 进出场位移 24px、圆角过渡（12→20）、停留 2.5s、退出 ease-in |
| M5 | 统计卡 / 结果卡 hover | `23-card-tech 科技悬停卡` | hover 抬升 2px + 阴影 8→16、高光扫描 320ms 单向 |
| M6 | 进度条（模型同步/诊断包/批次） | `21-diffuse-sync 同步光环` | 不确定态呼吸周期（1.6s）、光环半径与 alpha 关系 |
| M7 | 模型选择器 / 下拉菜单 | `18-mono-menu 黑底模式清单` | 展开 120ms、选项 stagger 20ms、选中态瞬时 |
| M8 | 缩放分段 / 数值滑杆（若有） | `07-rm09-02 固定指针色温滑尺` | 指针与刻度的耦合比、拖动阻尼 |

> 不采纳：`09-spark-cursors`（点击火花）——桌面生产工具里会显土；`24` 像素打斗引擎体量过大；
> `20` 粗野主义与当前 Apple HIG 语言冲突。

## 三、实现规范（每条都要满足）

1. **三态齐**：normal / hover / press（+ disabled），缺一态不算完成；
2. **时长上限**：微交互 ≤ 180ms、转场 ≤ 260ms、通知 ≤ 320ms；超过要写理由；
3. **reduced_motion**：`ui/motion.py` 的开关为真时，位移动画 → 0ms，只保留 ≤120ms 的淡入；
4. **性能**：属性动画只驱 `geometry/opacity/windowOpacity`，不逐帧 `update()` 重绘整卡；
5. **参数集中**：所有时长/曲线/弹簧常数写进 `ui/shell/tokens.py`，禁止散落在组件里；
6. **可测**：新增 `tests/test_motion_tokens.py`，断言每个 token 的值与 `reduced_motion` 降级路径。

## 四、本轮同时要清的收口项

| # | 项 | 证据 | 处理 |
|---|---|---|---|
| R1 | 提交对话框标题重复 | `submission_dialog.py:66` `set_title('确认提交结果')` + `:89` `SubtitleLabel('确认提交结果')` | 删掉 `:89` 的 SubtitleLabel，或改成说明句「本次提交将写入历史记录」 |
| R2 | T5 两项"定位不符" | `platform_profiles.py` / `model_options.py` 为纯数据/绑定函数 | 合理，登记即可，不改 |
| R3 | Win11 冒烟缺失 | 仅 Win10 22H2 跑过 | 出「内测包」结论；正式发布前必须在 Win11 补 11 项中的缩放/断点/玻璃三项 |
| R4 | 未做代码签名 | `YANLIN_SIGN_COMMAND` 未配置 | 发布说明里写明"未签名"，不阻塞内测 |
| R5 | 断点 1400 与 R04 文档不一致 | 实测 1400 仍折叠、1401 才展开 | 以实测为准，回写 `DESIGN_EXTRACT.md` R04 的 D 表，不改代码 |

## 五、验收

```bat
python -X utf8 -m pytest tests/test_motion_tokens.py tests/test_design_tokens.py tests/test_visual_motion.py -q
python -X utf8 -m pytest tests -q            :: 失败 ⊆ 14 条白名单，附 FAILED 原文
```
- 体感证据：M2/M3/M4/M5 各给「静止 / hover / press」三帧截图 + 一段 3 秒录屏（mp4 不入库，放 `temp/`）；
- 参数表：每组交出 `时长 / 曲线 / 弹簧常数 / stagger` 四项数字，缺一项退回；
- 版本 3.8.4，包 `YanlinMatrix-v3.8.4-win64-portable.zip`。

## 六、红线

1. 不 vendor 动效库、不引入 JS 运行时、不加新依赖；
2. 不因动效改动业务逻辑与布局骨架；
3. 动效不得遮挡点击（覆盖层一律 `WA_TransparentForMouseEvents`）；
4. `reduced_motion` 下必须完全静态可用；
5. 每组只取 1–3 组参考，风格不许混搭（液态玻璃 + 粗野 + 像素同时出现即退回）。
