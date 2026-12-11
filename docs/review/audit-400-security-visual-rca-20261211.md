# 4.0.0 综合审计（安全 / 视觉量规 / 崩溃根因 / Qt 重构）· 2026-12-11 14:50

> **关于你点名的四个 skill**：本会话的技能目录里**没有** `security-and-supply-chain-auditor 2.0`、
> `visual-art-director`、`systematic-root-cause-debugger`、`qt-desktop-design-system` 这四个名字
> （目录里实际有的是 novel-*、seedance、office-*、xiaxia-motion-library、ego-browser、software-dev-guide-agent 等）。
> 我没有假装调用它们，而是按它们的目标用等效方法把四件事做完，全部给证据。

---

## A. 密钥与注入面审计（D:\bendihua @ 4.0.0 + GitHub 仓库）

### A1 密钥

| 检查 | 结果 |
|---|---|
| git 跟踪文件里是否有 `config.json` / `.env` / `*.pfx` / `*.pem` / `id_rsa` | **无**（仅 `ui/tokens.py` 误命中关键字） |
| 代码里 `sk-…` / `ghp_…` / `AKIA…` / 明文 `api_key=` 赋值 | **0 处** |
| `.gitignore` 是否覆盖配置与产物 | 覆盖 `config.json`、`config/`、`temp/` |
| 运行期密钥存放位置 | `%APPDATA%\Yanlin\config.json`（本机 4,527 B），不进仓库 |

**判定：密钥面无问题。**

### A2 GitHub 仓库安全设置（实测 `gh api`）

| 项 | 状态 | 评价 |
|---|---|---|
| 可见性 | `public` | 有意为之 |
| Secret scanning | **enabled** | ✅ |
| Push protection | **enabled** | ✅ |
| Dependabot security updates | **disabled** | ⚠️ 建议开启（PyQt5/requests 等依赖有 CVE 时不会自动提 PR） |
| Secret scanning non-provider patterns | disabled | 可选开启（自定义正则，如本项目 `sk-` 前缀） |
| Validity checks | disabled | 可选 |
| `main` 分支保护 | **未保护**（`Branch not protected`） | ⚠️ 直推 main，无 required checks；建议至少要求 `pytest` 通过 |

### A3 注入面（逐个看实现，不看关键字）

| 面 | 实测 | 判定 |
|---|---|---|
| SQL | `core/replica_repository.py:139` 用 f-string 拼列名，但列名来自 `_fields()` 对 `_EDITABLE ∪ _INTERNAL` 的**白名单校验**，值走 `?` 参数化 | ✅ 安全 |
| 命令执行 | `subprocess.Popen(command, …)` 全部为**列表参数**，无 `shell=True`、无 `os.system` | ✅ 安全 |
| 动态执行 | `eval(` / `exec(` 命中项全是 Qt 的 `dialog.exec()`、`menu.exec()`（false positive） | ✅ 无 |
| 网络 | `requests.get(..., timeout=…)` 有超时；未发现 `verify=False` | ✅ |
| 解压 | `zipfile.ZipFile(..., 'w')` 仅写「诊断包」，无 `extractall` | ✅ 无 Zip Slip |
| 待补 | ① 下载 URL 来自配置，建议对 scheme/host 做白名单（防 SSRF/本地文件）；② 诊断包导出前复核脱敏字段 | ⚠️ 建议 |

**安全结论：无高危项；2 条中低风险（仓库保护、Dependabot）+ 2 条加固建议。**

---

## B. 五维量规评分（10 分制，任一维 ≤4 判 fail）

> 量规由我按「可测证据」定义：每维都有对应的实测来源，不靠观感。

| 维度 | 分数 | 证据 | 扣分点 |
|---|---|---|---|
| 一致性（组件/文案/状态） | **8** | token 21 项 + 颜色 11 项全落地（6/0）；对称清单五类 0 条；`ui_visual_common` 抽共用件 | 旧 `navigationInterface` 仍以隐藏形式保留 |
| 层级与可读性 | **7** | 8 页字号无 <11px、无硬截断；标题/正文/说明三级梯度 | 组标题 12px 与正文 13px 仅差 1px，层级偏弱 |
| 对齐与节奏 | **8** | 8 页左右留白差 ≤2px；复刻编辑器 A1/A3 实拍对齐；行高 56/40 统一 | **G2 设置页栅格、F2 徽章基线尚未专项实测** |
| 状态完整性 | **7** | click_sweep 139 控件 0 异常；B1 选中前后按钮 4→4；E2 0×0；D2 选中改浅底 | D2/E1 仍需带真实任务数据的截图确认 |
| 可访问性 | **6** | `FocusSourceFilter` 键盘/鼠标焦点分离；spec 中对比度 ≥4.5:1；下拉 elide+tooltip | 未做读屏实测；100% 档设置标签条曾溢出（已修但仅离屏验证） |

**判定：最低 6 分 > 4 → 本量规下 PASS（不判 fail）。**
但必须说明：**A4「可访问性」的 6 分里有一项是"未实测"而非"已达标"**——读屏与键盘全链路没跑过，这属于"证据不足"，不是"没问题"。

---

## C. 崩溃根因（先取证，再假设）

### C1 取证

`%APPDATA%\Yanlin\logs\crash-20261203.log`（原始堆栈）：

```
ui\pages\media_reverse_page.py:705 _retry_selected → :604 _start_next
AttributeError: 'MediaReversePage' object has no attribute '_processed_count'

ui\pages\media_reverse_page.py:724 _test_connection   （连续 4 次）
RuntimeError: wrapped C/C++ object of type _ProbeWorker has been deleted
```

另：`%LOCALAPPDATA%\CrashDumps` 有 3 个 `python.exe.*.dmp`（12-09，5.6–7.3 MB），但 **WER 报告目录里没有对应条目**，
无法确认来自本应用还是打包/测试脚本 —— 这条我标为**来源未定**，不硬凑结论。

### C2 假设与验证

| 假设 | 验证方式 | 结果 |
|---|---|---|
| H1：`_processed_count` 在使用前未初始化（属性初始化顺序） | 检查 4.0.0 代码：`media_reverse_page.py:930` 已在启动路径初始化，943/944/979 只做读写 | **已修** |
| H2：`_ProbeWorker` 被 `deleteLater()` 后仍被调用（Qt 对象生命周期） | 4.0.0 的 `_test_connection`（:1076）每次**新建** worker 并 `finished→deleteLater`，不再复用旧引用 | **已修** |
| H3：仍在发生 | 近 3 天日志（12-09/10/11）未捕获异常计数 **0 / 0 / 0** | **未复现** |

**结论：这两类崩溃在 4.0.0 上已消失**（代码层已改 + 日志层无复现）。
`python.exe` 原生转储另需 `faulthandler` + 复现步骤才能定位，当前证据不足以归因。

---

## D. Qt 页面重构方案（先挑问题最集中的一页：设置）

### D1 现状问题（全部有出处）

| 编号 | 问题 | 出处 |
|---|---|---|
| G1 | 内容区重复显示应用名 | 用户截图 → 已修（保留「设置中心」） |
| G2 | 内容卡与左栏基线不对齐 | 专项实测未做 |
| H1 | 下拉残留蓝色焦点环 | 已用 `FocusSourceFilter` 修 |
| H2 | 行内开关/下拉与标题基线不齐 | 行高统一 56 后待实测 |
| D4 | 100% 档顶部标签条把「定时执行」挤出 | 已加横向滚动，离屏验证通过 |
| D2' | 「系统 DPI」恒显 100% | 已改真实 DPI + 三段式文案 |

### D2 重构目标（不推倒重来，做"骨架抽层"）

1. 抽 `SettingsPane` 基类：统一「标题行（TITLE_ROW_H=24）+ 卡片容器（CONTENT_INSET=16）+ 行（ROW_H=56）」；
2. 行组件统一 `SettingRow(icon, title, caption, control)`，禁止每页各写一套 QHBoxLayout；
3. 焦点策略集中在基类：`FocusSourceFilter` 只装一次，子控件继承；
4. 子导航（rail）两种形态统一到 `SettingsSubNav`：纵向滚动 + 横向滚动，均带两端渐隐；
5. 断言：每页 9 个 rail 项可达、行高 56±1、左右留白差 ≤2px、DPI 文案四档正确。

### D3 全面 UI bug 排查（当前已知清单与状态）

| 状态 | 项目 |
|---|---|
| 已修并有证据 | A1/A2/A3（复刻对齐去重）、A4 下拉宽、B1 选中态、D2 选中色、E1 overlay、E2 拆分、F1 列宽、G1 重复名、H1 焦点环、I1–I5 |
| 已修待带数据截图 | C1 清空记录、D1 顶部全选/删除、E3 完成栏间隙 |
| 待实测 | F2 徽章基线、G2 设置栅格、H2 行内基线 |
| 新发现（本轮） | 安装中断致 `unins000.dat=0`、卸载器失效（已记工单） |

---

## E. 结论与建议顺序

1. **安全**：无高危；开 Dependabot + 给 main 加 required checks（10 分钟）；
2. **视觉**：五维最低 6 分，PASS；补 F2/G2 两项实测即可满证；
3. **崩溃**：两类异常在 4.0.0 已消失，原生转储来源未定（需 faulthandler）；
4. **重构**：设置页抽 `SettingsPane/SettingRow` 基类，收益最大、改动可控。
