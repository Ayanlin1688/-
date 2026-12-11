# NEXT TASK（给自动化执行方读取）

当前待执行：**v3.8.11 视觉返工**，工单见 `docs/review/order-v3811-visual-20261211.md`（21 项 A1–I5）。
基线测量与验收口径见 `docs/review/baseline-v3811-20261211.md`。

执行约束（摘要）：
1. 每项给「修复前/修复后」截图（1449×876），关键页明暗各一张；
2. 新增 `scripts/ui_symmetry_check.py`，输出五类清单（留白差>2px、徽章与文字相交、下拉<160 且为模型 id、
   文本硬截断、选中前后按钮数量变化）；
3. 给这些控件补稳定 objectName 以便自动核验：`replicaCardActions`、`replicaVideoDrop`、`replicaImageDrop`、
   `ecomTaskRow`、`ecomThumb`、`ecomSelectFailed`、`ecomFitToggle`、`settingsPolicyModelCombo`；
4. 任务历史列宽：类型 ≥96、产品 ≥120、任务名 Stretch ≥240（3.8.10 实测 76/72/80）；
5. 全量 pytest 失败 ⊆ 14 条白名单 + 已记录 flaky；click_sweep PASS；
6. 版本 3.8.11 → 重编 Inno（四页不变）+ 便携 zip → `gh release create v3.8.11` 双资产 + 双 SHA256。

红线：不改断点数值、不改 auto 缩放公式与 `test_interface_scaling.py`；不删控件消除重叠；不缩字号掩盖截断。

## ⚠ 即时核对（01:29，Phase3 进行中）

审阅侧 token 检查器结果：**5 PASS / 1 FAIL**

```
PASS 21 个度量 token 存在且数值正确
PASS 已登记进 METRICS（随 _BASE_METRICS 缩放）
PASS 11 个颜色 token 明色齐备
PASS 11 个颜色 token 暗色齐备
FAIL RADIUS.badge=4        实测 {'badge': None}
```

仅剩 `RADIUS['badge'] = 4`（徽章专用圆角）未加。自查命令：
`python -X utf8 ..\temp\check_tokens_3811.py`（放在仓库根的 temp/ 下）

## ✅ 即时核对更新（01:31）

`RADIUS['badge']=4` 已存在（此前判 FAIL 是审阅脚本读错位置，已修正）。
token 层现在 **6 PASS / 0 FAIL**：21 个度量 token 正确并随 METRICS 缩放、11 个颜色明暗齐备、RADIUS.badge=4。
可继续 Phase3 的页面改造。

## 🚨 阻塞级问题（01:36 审阅侧实测，必须先修）

**爆款复刻页当前无法构造**（工作区未提交状态）：

```
File "ui/pages/replica_page.py", line 1021, in _build_editor
AttributeError: 'QHBoxLayout' object has no attribute 'setMinimumHeight'
```

出错代码：

```python
video_header = QHBoxLayout()
video_header.setMinimumHeight(px(tokens.DROPZONE_HEADER_H))   # ← QLayout 没有这个方法
video_header.setMaximumHeight(px(tokens.DROPZONE_HEADER_H))
```

`QLayout` 只支持 `setContentsMargins / setSpacing / setSizeConstraint`，**高度必须设在 widget 上**。建议改法（任选其一）：

1. 直接给占位 QWidget 设高并把它塞进布局（最稳）：
```python
video_header_spacer = QLabel(video_panel)
video_header_spacer.setFixedHeight(px(tokens.DROPZONE_HEADER_H))
video_header.addWidget(video_header_spacer)   # 布局高度由子控件撑开
```
2. 或用空白控件 + `QSpacerItem(0, px(DROPZONE_HEADER_H), QSizePolicy.Minimum, QSizePolicy.Fixed)`。

同一处 `setMaximumHeight` 同理删除。修完后自检：
```
python -X utf8 -c "import os;os.environ['QT_QPA_PLATFORM']='offscreen';import sys;sys.path.insert(0,'.');from core.config_manager import ConfigManager;from ui.main_window import MainWindow;from pathlib import Path;import tempfile;t=tempfile.TemporaryDirectory();m=ConfigManager(Path(t.name)/'config.json');m.load_config();w=MainWindow(m,network_time=False,model_sync=False);print(type(w.replica_page).__name__)"
```
必须打印 `ReplicaPage`，不能是 AttributeError。

## 📋 README 现状核查（08:02，面向 v4.0.0）

现状：`README.md` 251 行，是**开发者手册**，不是公开仓门面。逐条差距：

| # | 现状 | 4.0.0 要求 |
|---|---|---|
| 1 | 标题写「阶段5」 | 去掉内部阶段名 |
| 2 | 版本写 **v3.8.0** | 改为 4.0.0（并说明版本号唯一来源 `core/version.py`） |
| 3 | 首段只讲技术栈 | 首段一句话定位 + 三行核心能力 |
| 4 | 安装章节是 `git clone` + venv + pip | **改为下载安装包**：Setup 与便携 zip、SHA256 校验命令、未签名说明（SmartScreen「未知发布者」处理） |
| 5 | 写「私人仓库」「需要 GitHub 登录」 | 仓库已公开，删除该前提 |
| 6 | 无系统要求 | 补：Windows 10 1909 / 22H2 / Windows 11，100%/125%/150%/175% 缩放支持 |
| 7 | 无截图 | 补 4 张：工作台、图片生成、爆款复刻、设置-外观 |
| 8 | 无 FAQ | 补：SmartScreen 提示、杀软误报、卸载后数据位置 `%APPDATA%\Yanlin`、首次启动空白配置 |
| 9 | 无免责/定位 | 补一句定位与免责（免费内测 / 不承诺商用 / 自备 API Key） |

另：`CHANGELOG.md` 89 行需覆盖到 v4.0.0，并列出 v3.8.0→v3.8.11 的 21 项视觉返工与 12 项功能修复。

## 📋 CHANGELOG 现状核查（08:02，round 2）

| 发现 | 事实 | 处理 |
|---|---|---|
| 停更 | 最新条目是 `[3.4.2] - 2026-10-05` | 需补 3.5.0 → 3.8.11 → 4.0.0 全部条目 |
| 状态标注错误 | `[3.4.1]`、`[3.4.0]`、`[3.3.0]` 仍写「未发布（开发中）」，但这三个版本早已发布 | 改为实际发布日期，或合并说明 |
| 缺失重点 | 未记录 v3.8.0→v3.8.11 的整壳重构、主题收敛 3 档、动效 M1–M8、安装器四页、21 项视觉返工 | 4.0.0 条目需汇总这些 |

安装器版本链路已确认正确：`packaging/build_release.py:141` 用 `/DAppVersion={APP_VERSION}` 注入，
`installer.iss:4-5` 默认 `0.0.0` 仅作兜底，产物名 `YanlinMatrix-Setup-{AppVersion}.exe` 自动跟随 —— 4.0.0 无需改安装器结构。

## 📋 release notes 事实性核查（08:03，round 3）

v3.8.11 的发布说明整体准确（21 项表、五类清单 0 条、43 passed、21 failed 全归类、双 SHA256 与远端一致、
G5 click_sweep PASS、四页与 AppId 不变、未签名声明与校验方式），**一处事实过期**：

| 位置 | 现写 | 实际 |
|---|---|---|
| 五、发布声明 · Win11 待补 | 「真机冒烟（安装/启动/四档缩放/断点/玻璃开关）尚未验证」 | **已用远端 Win11 真机（Build 26300 / DPI 144 / Console）验过**：12 项检查 PASS，含安装、启动、8 页、四档缩放 96/120/144/168、断点逻辑 1200=物理 1800、玻璃开/关；仅 VM 方案未做、虚拟 GPU 下 Mica 不可复现 |

**4.0.0 的发布说明必须按实际改写**，建议措辞：

> Win11 已验证（真机 Build 26300）：安装四页、启动、8 页可用、四档缩放、断点（逻辑 1200 = 物理 1800 @150%）、
> 玻璃开关与减弱动效。未验证：虚拟机环境下的 Mica 效果；未签名导致的 SmartScreen 提示属预期。

另：v3.8.11 的 release 正文如需更正，可在 4.0.0 发布时一并声明「修正 3.8.11 关于 Win11 的过期说明」，避免改历史发布。

## 🛠 一键核验器已就位（08:06，round 4）

新增 `temp/verify_400.ps1`：一条命令跑完 4.0.0 的 7 类核验并输出 PASS/FAIL 表 + JSON。

当前（3.8.11）演练结果 **6 PASS / 8 FAIL**，其中 FAIL 全部是「4.0.0 还没做」的项：

```
FAIL 版本号 = 4.0.0                       实测 3.8.11
PASS token 一致性                          6 PASS / 0 FAIL
PASS F1/A2/A4/I2/B1/E2 行为                FAIL 行=0   ← 已修掉 E2 的假负
PASS 五类对称清单                          0 条
FAIL 资产 Setup/zip                       本地缺失（尚未构建 4.0.0）
FAIL README 标题无「阶段」/ 版本 4.0.0 / 有下载区 / 删「私人仓库」/ 有 FAQ
PASS README 有 SHA256 校验 / 有系统要求
```

顺带修掉我方 E2 探针的假负：改为直接构造 `EcommerceResultPanel` 比对两控件矩形，现在 8 项行为断言全 PASS。

## 🔍 README 事实核查（08:34，WorkBuddy 已改 README，逐条对）

已核对通过：标题去掉「阶段N」、版本 4.0.0、下载表与 `certutil` 校验、未签名说明、系统要求（Win10 1909/22H2 + Win11）、
四张截图（`docs/assets/`，89–121KB，符合 ≤200KB 要求）、FAQ、无「私人仓库」字样。截图质量合格（1449×876 实拍）。

**一处事实错误（需改）**：

| 位置 | 现写 | 实际 |
|---|---|---|
| README 下载表 · Setup 说明 | 「四页向导：**许可 → 安装模式 → 目标路径 → 完成**」 | 实际顺序是：**启动先弹「选择安装模式」小窗 → 许可协议 → 目标路径 → 附加任务（创建桌面快捷方式）→ 完成**；`installer.iss` 里 `LicenseFile`（:37）、`PrivilegesRequiredOverridesAllowed=dialog`（:20）、`DisableDirPage=no`（:22）、`[Tasks] desktopicon`（:44-45）对应这五步 |

建议改成：

```
| `YanlinMatrix-Setup-4.0.0.exe` | 安装版（启动选安装模式 → 许可协议 → 目标路径 → 附加任务 → 完成） |
```

顺带：`changelog.md` 的 `[4.0.0]` 条目内容与草案一致（变更 4 条 / 修复 3 条 / 已知限制），日期 2026-12-11 正确。

## 🚨 README 截图问题（08:36，逐张检视后）

| 截图 | 问题 | 处理 |
|---|---|---|
| `screenshot-replica.png` | 右上角版本徽章显示 **v3.8.10** —— 4.0.0 的 README 出现旧版本号 | 用 4.0.0 源码启动后重拍（`core/version.py` 已是 4.0.0，源码启动即显示 4.0.0） |
| `screenshot-settings.png` | ① 暴露**内置中转站名称**「内置中转站 · aigcjianee · 已内置」；② 左侧导航**同时高亮「任务历史」与「设置」**两行（疑似截图时滑动指示器动画未结束） | ① 换一页（推荐「外观与语言」）或对中转站名打码；② 截图前等待 ≥400ms 让指示器落位 |
| `screenshot-workspace.png` | 合格（1449×876、内容完整、无敏感信息） | 保留 |
| `screenshot-image.png` | 尚未逐张检视 | 重拍时一并核对 |

统一口径：**四张图全部用 4.0.0 源码启动后重拍**，截图脚本在 `w.show()` 后 `QTest.qWait(700)` 再 `grab()`，避免动画帧与旧版本号。

## 💻 本机安装实测（12:02，Win10）

v4.0.0 已在本机装好并运行：路径 `%LOCALAPPDATA%\Programs\YanlinMatrix`、382 文件/344MB、exe 版本 4.0.0、
卸载项与开始菜单齐备、`unins000.dat` 115,565 B、`%APPDATA%\Yanlin` 原样保留。

**发现一个健壮性缺陷（建议 4.0.1 修）**：安装被中途打断会留下 `unins000.dat = 0 字节` 的半装状态；
此时重装后卸载器仍失效（进程退出但目录与注册项残留）。修法：安装器启动时检测「目录存在且 unins000.dat 为 0」→ 先清理再装；
或完成页校验 unins000.dat 大小；FAQ 补一条中断后处理方式。
