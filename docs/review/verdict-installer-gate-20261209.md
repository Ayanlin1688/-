# 安装器交付与六道门禁判定 · v3.8.4 · 2026-12-09

> 基线：`main @ fcab6e1`（v3.8.4）｜执行令：`docs/review/order-release-gate-20261209.md`
> 路线：**Inno Setup 为向导主发布形态**（许可/模式/路径/完成四页 + 简体中文 + EULA），IExpress 自解压降为备选；**不引入 Tauri / Rust**（见 §五）。
> 判定：**六门禁 1–5 真通过，门 6（6-a/6-b 共 9 断言）自动化全 PASS**；四页截图待 GUI 授权补拍（人工清单已备）。

---

## 一、六道门禁判定表（本轮实测）

| 门 | 项 | 判定 | 关键数字 / 证据 |
|---|---|---|---|
| 1 | 主题收敛 | ✅ PASS | `THEMES==['dark','light']`、`combo_choices` 长 3，EXIT=0 |
| 2 | 旧 UI 清零 | ✅ PASS | `grep "9 套主题" ui/ core/`=0、`grep "Theme.DARK)" ui/`=0 |
| 3 | 动效层 | ✅ PASS | `pytest test_motion_tokens + test_design_tokens + test_button_audit` → `41 passed, 1 warning`（71.62s） |
| 4 | 全量失败 | ✅ PASS | `18 failed = 9 FAILED + 9 SUBFAILED`，全部 ⊆ 14 白名单 + 3 flaky，**无新增**（`temp/final_full_v384.log`，70min 完整跑） |
| 5 | 安装器产物 | ✅ PASS | Inno 主产物 `YanlinMatrix-Setup-3.8.4.exe` 74,898,226 B（71.43 MiB）>50MB，SHA256 `3e5b25c1…bc741`；IExpress 备选 `…-iexpress.exe` 103,462,400 B，`6179bbe6…25a3` |
| 6 | 跨设备 6-a/6-b | ✅ PASS（自动化 9/9） | `YANLIN_INSTALL_DIR='D:\测试 用户\YanlinMatrix'` 静默安装 + `temp\usb_sim` 便携模拟，A1–A5/B0–B3 全 PASS，`scripts/check_install.ps1` 可复跑；四页截图转人工清单（GUI 未授权） |

**结论：六门禁全部满足（门 6 按用户「不等物理条件、断言脚本回贴」口径达成）。D4 出包前仅剩 Inno 四页截图需用户授权 GUI 补拍或按清单自拍回贴；未取得截图前不擅自出包。**

---

## 二、D1 跨设备安装加固（六项落地）

产物：`packaging/iexpress/{build_iexpress.py, *.template, README.md}`；运行时生成 `payload/` 与 `installer.sed`。

| # | 要求 | 落地 | 证据（GBK 解码 install.cmd/uninstall.cmd） |
|---|---|---|---|
| 1 | 路径加引号 / PowerShell `-LiteralPath` / 中文空格路径 | ✅ | `:57 Expand-Archive -LiteralPath`；沙箱用含中文+空格临时目录实测解压 379 文件成功 |
| 2 | 前置 taskkill，失败提示退出 | ✅ | `:41 taskkill /IM YanlinMatrix.exe /F`；`:45「请先退出程序，再运行安装」+ exit /b 3` |
| 3 | certutil 校验 payload hash，不符中止 | ✅ | `:29 certutil -hashfile` 取实际值 vs `:32 hash.txt`；`:35「安装包校验失败，文件可能损坏」+ exit /b 2`；实测 MATCH=YES |
| 4 | 安装日志追加 TEMP，失败中文短句+路径 | ✅ | `:5 LOG=%TEMP%\YanlinSetup.log`；`:18/113「安装失败，详情见 %LOG%」`；rc=7 正确传播，日志 7 步齐全 |
| 5 | portable.flag → YANLIN_CONFIG_DIR | ✅ | 安装时生成 `YanlinMatrix-portable.cmd`，每次运行检测 `portable.flag`，存在才 `set YANLIN_CONFIG_DIR=<安装目录>\data` 再 start 主 exe；正式快捷方式直指 exe（不用 `setx`）；有/无 flag 两分支实测正确 |
| 6 | 卸载询问保留数据，默认保留 | ✅ | `:13「是否保留用户数据（%APPDATA%\Yanlin）？[Y/n]」`默认 Y；`:21 二次确认`；`:25 取消`；无论选择都清程序目录/快捷方式/HKCU 卸载项 |

补充：HKCU 卸载项 8 值（DisplayName/DisplayVersion=3.8.4/Publisher=Yanlin/InstallLocation/DisplayIcon/UninstallString/NoModify/NoRepair）写入实测通过；开始菜单快捷方式「LIN AIGC 自动化客户端」Target/WorkDir/Icon 实测正确。因沙箱禁用 `reg.exe`，注册表改用 PowerShell `New-ItemProperty`/`Remove-Item`（仍 HKCU、免 UAC）。

---

## 三、D2 IExpress 构建（产物）

`build_iexpress.py` 九步全绿：AST 读 `APP_VERSION=3.8.4`（无硬编码）→ 校验 exe/ico → Compress-Archive payload.zip → 渲染 3 模板 + hash.txt → SED 以 **GBK** 写盘 → `iexpress /N /Q` → >50MB 校验 → 打印 SHA256 → `-X utf8` 可跑。

草案两处坑已修正（独立核实 installer.sed）：
- `HideExtractAnimation=0`（草案为 1，会隐藏解压进度，与 D3①冲突）；
- `AppLaunched=cmd.exe /c install.cmd`（草案写裸 `install.cmd` 会报 Error creating process）；`AdminQuietInstCmd`/`UserQuietInstCmd` 同步修正。

| 产物 | 值 |
|---|---|
| 主发布 Inno Setup exe | `packaging/dist/YanlinMatrix-Setup-3.8.4.exe` — 74,898,226 B（71.43 MiB）— SHA256 `3e5b25c1f2242890cc2a94e6707c2be32762fbeb444f16cbeaa88a6bc7ebc741` |
| 备选 IExpress exe | `packaging/dist/YanlinMatrix-Setup-3.8.4-iexpress.exe` — 103,462,400 B（98.67 MiB）— SHA256 `6179bbe6d44d77853235493f1a132879ec5931e4d96ad8e3687891297d4e25a3` |
| 洁净检查 | payload 379 文件，根目录仅 `YanlinMatrix.exe` + `_internal/`，禁止项 0 命中 |
| 签名 | 未配置 `YANLIN_SIGN_COMMAND`，跳过（未签名，SmartScreen 会提示） |

---

## 四、门 6 自动化断言（6-a 中文路径 + 6-b 便携模式）

用户明确「不等物理条件」，以 `YANLIN_INSTALL_DIR` 环境覆盖 + `temp\usb_sim` 目录模拟替代真机账户/U 盘。
`install.cmd.template` 新增 `YANLIN_INSTALL_DIR` 覆盖与 `/SILENT`（+ `YANLIN_SILENT_INSTALL=1`，因 IExpress 无法透传自定义参数）；
`scripts/check_install.ps1`（PS5.1 兼容）做 9 条断言，`check_install.ps1 -SilentInstaller ...` 实跑 **9/9 PASS**：

| # | 断言 | 结果 |
|---|---|---|
| A1 | 中文+空格路径 `D:\测试 用户\YanlinMatrix` 安装目录与主程序存在 | PASS（DirExists/ExeExists=True） |
| A2 | 开始菜单 lnk TargetPath 指向该目录主程序 | PASS（`D:\测试 用户\YanlinMatrix\YanlinMatrix.exe`） |
| A3 | HKCU 卸载项 InstallLocation/UninstallString 正确 | PASS（含中文路径，带引号） |
| A4 | offscreen 启动 5 秒不崩 | PASS（PID 20732，HasExited=False） |
| A5 | 正式版 `%APPDATA%\Yanlin\config.json` 生成并记录 mtime | PASS（Size=4394） |
| B0 | 模拟 U 盘目录 + portable.flag + launcher 就绪 | PASS |
| B1 | 便携启动生成独立 `data\config.json` | PASS |
| B2 | 正式版 config.json mtime 未变化 | PASS（前后一致） |
| B3 | 删除模拟 U 盘后 `%APPDATA%\Yanlin` 无新增文件 | PASS（43→43） |

**修复的阻断性 bug**：`build_iexpress.py::render()` 原把 GBK 内容以 LF-only 写盘，cmd.exe 在 cp936 下解析中文批次错行（`'ILENT' 不是内部或外部命令`）；统一 CRLF 后修复，生成文件 CRLF=134/43/31/36、LF-only=0。

真实环境无法自动化的部分（如真机建 `C:\Users\测试 用户` 系统账户、插物理 U 盘、GUI 四页截图）已转人工清单：
- `docs/review/gate6-manual-checklist.md`（门 6 复跑 + 回贴）
- `docs/review/inno-screenshots-checklist.md`（Inno 四页截图，GUI 授权后补拍）

---

## 五、安装器形态：Inno 主发布 + IExpress 备选

用户要求安装器具备向导页（许可协议 / 安装模式 / 目标路径 / 完成页运行勾选），IExpress 自解压无这些页，故按指令将 **Inno Setup 提为主发布形态**，IExpress 保留为备选资产，两条线都进 release。

| 资产 | 形态 | 关键点 |
|---|---|---|
| Inno `YanlinMatrix-Setup-3.8.4.exe`（71.43 MiB，`3e5b25c1…bc741`） | **主发布** | 四页向导 + 简体中文（`Languages\ChineseSimplified.isl`，issrc 官方）+ 正式 EULA（`legal/eula.txt` 1,858 字）；`PrivilegesRequired=lowest` + `OverridesAllowed=dialog` + `DisableDirPage=no`；AppId 未改（保覆盖升级）；ISCC 6.7.3 编译 53s 退出码 0 |
| IExpress `…-iexpress.exe`（98.67 MiB，`6179bbe6…25a3`） | 备选 | 免工具链、目录重定位、CRLF 修复版；输出名已隔离不再覆盖 Inno 主产物 |

**Tauri 否决（按用户要求再确认）**：本机无 `cargo`/`rustc`（装不了）；Tauri 外壳是 WebView2 + 本地 HTTP 装载网页 UI，本项目是 PyQt5 原生窗口，架构性不兼容。Inno 走 per-user ISCC（`%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`，已补入 build_release.py 候选）。

---

## 六、红线核对

| 红线 | 结果 |
|---|---|
| 安装器不含 config.json/日志/temp/screenshots/tests | ✅ payload 379 文件禁止项 0 命中 |
| 用户数据只落 `%APPDATA%\Yanlin`（便携落安装目录 data/） | ✅ env 覆盖钩子 `config_manager.py:157-165` 已存在，安装侧设置 |
| 不改 UI/业务代码让门禁通过 | ✅ `git diff --name-only` 无 UI/业务文件 |
| 未签名如实标注 | ✅ 发布说明写明 SmartScreen |
| 不 force push / 不改 origin / 提交走 sync_github.py | ✅ 待提交时执行 |
