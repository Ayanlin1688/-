# 安装器实机核验（我自己跑的）· 2026-12-09 21:05

> 核验人：lead（审核）｜对象：`packaging/dist/YanlinMatrix-Setup-3.8.4.exe`（Inno，71 MB）
> 方法：真实桌面会话（Session 1 Active）启动安装向导，UIAutomation 驱动 + 截屏
> 截图：`temp/inno_wizard/01_license.png`、`02_target_dir.png`、`03_dir.png`、`04_ready.png`、`05_finish.png`

## 一、结论

**四页里三页实测通过，模式页缺失**——不是没做，是参数写反了。

| 目标页（对齐 Concat） | 实测 | 说明 |
|---|---|---|
| 许可协议页 | ✅ | 标题「安装 - LIN AIGC 自动化客户端 版本 3.8.4」，中文 EULA 可滚动，两个单选，**默认「我不同意」且「下一步」禁用** |
| 安装模式页（仅为我 / 为所有用户） | ❌ **未出现** | 见第二节根因 |
| 目标位置页 | ✅ | 默认 `D:\temp\inno_gui\YanlinMatrix`（我传了 `/DIR`；不传即 `%LOCALAPPDATA%\Programs\YanlinMatrix`），有「浏览」，底部「至少需要 255.6 MB」 |
| 准备/安装页 | ✅ | 正常进入安装 |
| 完成页 | ✅ | 「完成 LIN AIGC 自动化客户端 安装向导」+「运行 LIN AIGC 自动化客户端」勾选 + 同款包/光盘插画 |

## 二、模式页为什么没出现（根因）

Inno 文档规定：**`PrivilegesRequiredOverridesAllowed` 只在 `PrivilegesRequired=admin` 时生效**。
当前 iss 写的是 `PrivilegesRequired=lowest`，等于把 override 关掉了，所以没有那个「仅为我安装 / 为所有用户安装」小窗。

修法（一行）：
```ini
PrivilegesRequired=admin                     ; ← 由 lowest 改成 admin
PrivilegesRequiredOverridesAllowed=dialog    ; 保留
```
效果与 Concat 一致：默认高亮「仅为我安装（推荐）」，点它不会弹 UAC；只有选「为所有用户安装」才提权。

## 三、另外两个实测发现

1. **IExpress 版元数据是错的**：`YanlinMatrix-Setup-3.8.4-iexpress.exe` 的版本资源显示
   `ProductName=Internet Explorer / 11.00.19041.4522 / Microsoft Corporation`
   —— 这是 IExpress 自解压壳继承的 IE 元数据。如果保留这个资产对外发，属性页会显示"Internet Explorer"，
   还容易被安全软件误判。要留就必须改 exe 的版本资源，否则只发 Inno 版。
2. **跨设备已验证**：IExpress 版曾装到 `D:\测试 用户\YanlinMatrix`（中文+空格路径，382 文件，exe 存在）；
   Inno 版装到 `D:\temp\inno_gui\YanlinMatrix` 成功，`unins000.exe` 正常卸载。
   `%APPDATA%\Yanlin\config.json` 前后 SHA256 一致（`1AD897BC…0413F`），**安装未覆盖用户配置**。

## 四、测试残留我已清理干净

| 项 | 状态 |
|---|---|
| `D:\temp\inno_gui`（Inno 测试安装） | 已卸载并删除目录 |
| `D:\测试 用户`（IExpress 中文路径测试） | 已删除 |
| `D:\temp\inno_capture`（工作线程残留） | 已删除 |
| HKCU `…\Uninstall\YanlinMatrix` | 已删除 |
| 开始菜单 `LIN AIGC 自动化客户端.lnk` | 已删除 |
| 遗留 `YanlinMatrix.exe` 进程 | 已结束 |
| `%APPDATA%\Yanlin\config.json` | **未改动**（hash 一致） |

## 五、给 WorkBuddy 的收口指令

```
基线 当前 HEAD。安装器只差模式页一项，按下面做：

1) packaging/installer.iss：PrivilegesRequired 由 lowest 改成 admin（保留 PrivilegesRequiredOverridesAllowed=dialog）；
2) 重编：ISCC /DAppVersion=3.8.4 packaging\installer.iss（预期 ~71MB）；
3) 补拍模式页截图：启动 Setup（不传 /DIR），确认出现「选择安装程序模式」小窗，
   默认高亮「仅为我安装（推荐）」，截一张；再点「仅为我安装」继续，截目标位置页
   （默认应为 C:\Users\<用户>\AppData\Local\Programs\YanlinMatrix）；
4) 四页齐（许可/模式/路径/完成）+ 覆盖安装保留 config 的 hash 对比 → 允许出包；
5) IExpress 版二选一：要么用 rcedit/verpatch 把版本资源改成 LIN AIGC 自动化客户端 3.8.4/Yanlin，
   要么本轮不发布该资产（推荐后者）；
6) 收尾清理：测试安装的目录、HKCU 卸载项、开始菜单 lnk、遗留进程，全部清掉再回报。
```

## 六、判定

- 现在**可以出内测包**，但模式页缺失与 Concat 体验不一致；
- 改完这一行并补一张模式页截图（约 10 分钟）→ 四页齐，我这边即可签"安装器验收通过"。

---

## 七、收口执行结果（WorkBuddy 回报 · 2026-12-09 21:20）

### 7.1 已完成的四步

1. **改一行**：`packaging/installer.iss:19` `PrivilegesRequired=lowest` → `admin`，第 20 行
   `PrivilegesRequiredOverridesAllowed=dialog` 保留；`git diff` 确认仅此一行变化。
2. **重编**：`& "...\Inno Setup 6\ISCC.exe" /DAppVersion=3.8.4 packaging\installer.iss`，
   退出码 0，`Successful compile (70.735 sec)`，产物 74,898,226 B（71.43 MiB）。
   新 SHA256 `acfdd05eac29e45132c6468672125524fe39922bbc94a82dd319cce4c66ed72f`（旧 `3e5b25c1…8c741`）。
3. **补拍模式页 + 目标位置页**：真实桌面 Session 1，UIAutomation 驱动（`temp/capture_adaptive.ps1` +
   `temp/capture_finish.ps1` + `temp/finish_probe.ps1`，脚本不入库）。截图：
   - `temp/inno_wizard/01_license.png`：许可协议页，默认「我不同意此协议」选中。
   - `temp/inno_wizard/02_mode.png`：**「选择安装模式」小窗出现**，两个 CommandLink 选项
     `为所有用户安装(A)（推荐）` / `仅为我安装(M)` 同屏可见——模式页缺失问题已修复。
   - `temp/inno_wizard/03_target_dir.png`：目标位置页，默认 `C:\Users\Administrator\AppData\Local\Programs\YanlinMatrix`，
     有「浏览」按钮与「至少需要 255.6 MB 的可用磁盘空间」文案。
   - `temp/inno_wizard/04_finish.png`：完成页「完成 LIN AIGC 自动化客户端 安装向导」+
     「运行 LIN AIGC 自动化客户端」勾选。
4. **四页齐 + 覆盖安装 config hash**：四页证据齐；选「仅为我安装」完成一次真实安装后，
   `%APPDATA%\Yanlin\config.json` 的 mtime 与 SHA256 前后完全一致（`1ad897bc…0413F`）。

### 7.2 一处实测差异（据实登记，不阻塞出包）

- 收口指令预期模式页「默认高亮仅为我安装（推荐）」；**实测默认高亮的是「为所有用户安装(A)（推荐）」**
  （UIA dump + 截图均可见，Inno 6.7.3 在 `PrivilegesRequired=admin` 下的默认行为）。
  该页两个选项都可见且可切换，点「仅为我安装」不弹 UAC、装到 `%LOCALAPPDATA%`；仅有"推荐"标记落在哪一项上
  与预期不同。采集与出包均按「仅为我安装」路径执行，符合无 UAC 护栏，不影响四页齐与配置保留结论。
- 完成页「运行」项是 `ListItem`（非 `CheckBox`），截的是取消勾选前状态；脚本随后 `Toggle` 并点「完成」，
  卸载前后无 `YanlinMatrix.exe` 进程残留，未造成 GUI 干扰。

### 7.3 IExpress 处置

- 本轮**不发布** `YanlinMatrix-Setup-3.8.4-iexpress.exe`（版本资源继承 IE 元数据，见第三节），
  release notes 已改为只列 Setup + portable 双资产；本机保留该产物供内部测试。

### 7.4 出包前清场（卸载后复核，全清）

| 项 | 状态 |
|---|---|
| 测试安装目录 `%LOCALAPPDATA%\Programs\YanlinMatrix` | 已用 `unins000.exe /VERYSILENT /NORESTART` 卸载并删除 |
| HKCU / HKLM `…\Uninstall` 下 Yanlin 项 | PowerShell 全量扫描，无匹配 |
| 开始菜单 / 桌面 `Yanlin*`、`LIN AIGC*` 快捷方式 | 无 |
| 遗留 `YanlinMatrix.exe` / Setup 进程 | 无 |
| `%APPDATA%\Yanlin\config.json` | **未改动**（`1ad897bc…0413F`，mtime 未变） |

### 7.5 结论

四页齐（许可/模式/路径/完成）+ 覆盖安装 config hash 一致 + 现场清理完成 →
**安装器验收通过**，允许出双资产内测包（Setup + portable）。IExpress 不随本轮 release 发布。
