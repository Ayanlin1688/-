# 门 6 人工复核清单（v3.8.4）· 约 2 分钟

> 用途：门 6-a（中文+空格路径）与门 6-b（便携模式）的**自动化断言已由 `scripts/check_install.ps1` 完成**；
> 本清单只补自动化覆盖不到的**肉眼项**（向导页、图标、版本文案）。GUI 虚拟桌面在本会话未授权
> （`requires_credential`），因此不伪造截图，请在授权 GUI 后照做。
> 四页逐页截图口径见 [`inno-screenshots-checklist.md`](inno-screenshots-checklist.md)，本页不重复。

## 0. 准备（约 15 秒）

1. 确认主发布产物：`packaging/dist/YanlinMatrix-Setup-3.8.4.exe`（Inno Setup）。
   - IExpress 备选产物已改名备份为 `YanlinMatrix-Setup-3.8.4-iexpress.exe`，**它没有向导页**，不要用它做本清单。
2. 本清单只做**目视核对，不要求重新安装**；若机器上已装过，可直接从第 2 步开始看开始菜单与注册表。
3. 系统缩放建议 100% / 125%，分辨率 1280×800 以上。

## 1. 双击 Setup + 看向导页（约 60 秒）

| 步骤 | 操作 | 通过标准 |
|---|---|---|
| 1.1 | 双击 `YanlinMatrix-Setup-3.8.4.exe`，UAC 弹窗选"是" | 出现简体中文语言选择，确定后进入向导 |
| 1.2 | 许可协议页 | 标题"最终用户许可协议"；正文中文无方框/乱码；可见"一、授权范围""五、免责声明""九、条款接受与完整性"；"我同意此协议"已选中 |
| 1.3 | 安装模式页 | 同时出现"仅为我安装"与"为所有用户安装"，默认"仅为我安装"；**未出现则记 FAIL** |
| 1.4 | 目标位置页 | 有"目标文件夹"输入框和"浏览…"按钮；默认路径含 `YanlinMatrix`（per-user 通常为 `C:\Users\<用户>\AppData\Local\Programs\YanlinMatrix`） |
| 1.5 | 完成页 | 标题"安装完成"；"运行 LIN AIGC 自动化客户端"复选框**已勾选**——**先不要点完成**，先做第 2 步的路径/图标/版本核对；不想启动程序可取消勾选后点完成 |

> 需要留证时按 `inno-screenshots-checklist.md` 的 01–04 文件名截图到 `docs/review/screenshots/`。

## 2. 路径 / 图标 / 版本核对（约 30 秒）

1. **路径**：在第 1.4 页记下目标文件夹；若要用中文+空格路径验证，把它改成 `D:\测试 用户\YanlinMatrix`（或 `C:\Users\Administrator\测试 用户\YanlinMatrix`），确认输入框能正常显示中文与空格、不乱码。
2. **图标**：完成安装后，在"开始 → 所有程序"找到"LIN AIGC 自动化客户端"，确认显示的是 app.ico 图标（不是通用空白图标）。
3. **版本**：右键该快捷方式 → 属性 → 快捷方式页，"目标"应指向安装目录下的 `YanlinMatrix.exe`；进入安装目录右键 `YanlinMatrix.exe` → 属性 → 详细信息，"产品版本"应为 **3.8.4**。
4. **卸载条目**：控制面板 → 程序和功能，找到"LIN AIGC 自动化客户端"，发布者 Yanlin，版本 3.8.4。

## 3. 回贴 check_install.ps1 输出（约 15 秒）

在项目根目录（`D:\bendihua`）打开 PowerShell，执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\check_install.ps1 `
  -SilentInstaller "packaging\iexpress\payload\install.cmd"
```

若要覆盖中文+空格路径场景，显式指定目录：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\check_install.ps1 `
  -InstallDir "D:\测试 用户\YanlinMatrix" `
  -SilentInstaller "packaging\iexpress\payload\install.cmd"
```

把**从 `INFO  InstallDir=` 到 `汇总：PASS=… FAIL=…` 的完整原始输出**（含每条 A1–A5 / B0–B3 的 PASS/FAIL 行）原样回贴，不要只贴结论。
退出码 0 = 全通过；非 0 = 有 FAIL，请一并回贴 FAIL 行的"实际值"。

> 说明：脚本会在 `temp\usb_sim\YanlinMatrix` 模拟 U 盘目录，断言结束后自动删除；
> 它不建系统账户、不插真 U 盘、不需要 GUI 授权，A4/B1 用 `QT_QPA_PLATFORM=offscreen` 无窗口启动。
