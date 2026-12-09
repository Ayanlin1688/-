# 安装器执行令（IExpress 自解压 + 目录重定位）· 2026-12-09

> 起草：lead（审核）｜执行：WorkBuddy｜基线：`main @ af9e57f`，v3.8.4
> 方案：**IExpress（Windows 自带）+ 目录重定位 + 自解压安装**；便携 zip 继续保留。

## 0. 先纠正一处事实（关于 Tauri 外壳）

我查了本机与仓库：

| 检查 | 结果 |
|---|---|
| 本仓是否有 Tauri | 无 `tauri.conf.json` / 无 `Cargo.toml` |
| 磁盘上的 Tauri 工程 | `D:\反代\aws-quick-manager`（另一个产品，已有 setup.exe）<br>`D:\教小孩识字\picturebook-factory\packaging\src-tauri`（WebView + 本地 HTTP `127.0.0.1:8765` 外壳） |
| Rust 工具链 | `cargo` / `rustc` **均未安装** |
| IExpress | `C:\Windows\System32\iexpress.exe` **存在** |

**结论**：那个"现成 Tauri 外壳"是**WebView + 本地 HTTP 服务**型（装的是网页 UI），
本项目是 **PyQt5 原生窗口**，塞进 Tauri 只能当"启动器壳"，还要装 Rust 才能改/编译——
收益低、风险高。**本轮不采用 Tauri 外壳**，按你定的 IExpress 自解压 + 目录重定位做；
若以后要做 WebView 版另立项目再评估。

## 1. 产物结构

```
packaging/
  dist/
    YanlinMatrix/                     # PyInstaller onedir（已存在，379 文件 / 251 MB）
    YanlinMatrix-v3.8.4-win64-portable.zip
    YanlinMatrix-Setup-3.8.4.exe      # ← 本轮新增（IExpress 自解压）
  iexpress/
    build_iexpress.py                 # 生成 payload.zip + install.cmd + uninstall.cmd + SED，并调用 iexpress
    payload/
      payload.zip                     # YanlinMatrix/ 整目录压成 zip（PowerShell Compress-Archive）
      install.cmd
      uninstall.cmd
      readme.txt
    installer.sed                     # 由脚本按版本号渲染（ANSI/GBK 编码）
    version_info.txt                  # 可复用于文件属性
```

**为什么 payload 用 zip 而不是逐文件列进 SED**：IExpress 的 `[SourceFiles]` 要逐条列文件，
379 条既难维护又易错；一个 `payload.zip` + `install.cmd` 里 `Expand-Archive` 解压，
Windows 自带 PowerShell 即可，免第三方解压器。

## 2. install.cmd（目录重定位核心）

```bat
@echo off
setlocal
set "SRC=%~dp0"
set "TARGET=%LOCALAPPDATA%\Programs\YanlinMatrix"
set "APPNAME=LIN AIGC 自动化客户端"
set "VERSION=3.8.4"

taskkill /IM YanlinMatrix.exe /F >nul 2>&1
if not exist "%TARGET%" mkdir "%TARGET%" >nul 2>&1

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Expand-Archive -LiteralPath '%SRC%payload.zip' -DestinationPath '%TARGET%' -Force"

:: 开始菜单快捷方式（HKCU，免提权）
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s=(New-Object -ComObject WScript.Shell);$p=[Environment]::GetFolderPath('Programs')+'\%APPNAME%.lnk';$l=$s.CreateShortcut($p);$l.TargetPath='%TARGET%\YanlinMatrix.exe';$l.WorkingDirectory='%TARGET%';$l.IconLocation='%TARGET%\_internal\assets\app.ico';$l.Save()"

:: 卸载项（HKCU\...\Uninstall，免提权，控制面板可卸载）
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix" /v DisplayName    /t REG_SZ /d "%APPNAME%" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix" /v DisplayVersion /t REG_SZ /d "%VERSION%" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix" /v Publisher      /t REG_SZ /d "Yanlin" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix" /v InstallLocation /t REG_SZ /d "%TARGET%" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix" /v DisplayIcon    /t REG_SZ /d "%TARGET%\_internal\assets\app.ico" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix" /v UninstallString /t REG_SZ /d "\"%TARGET%\uninstall.cmd\"" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix" /v NoModify /t REG_DWORD /d 1 /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix" /v NoRepair /t REG_DWORD /d 1 /f >nul

start "" "%TARGET%\YanlinMatrix.exe"
endlocal
```

`uninstall.cmd`（随 payload 一起装进 TARGET）：

```bat
@echo off
setlocal
set "TARGET=%LOCALAPPDATA%\Programs\YanlinMatrix"
taskkill /IM YanlinMatrix.exe /F >nul 2>&1
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\LIN AIGC 自动化客户端.lnk" >nul 2>&1
del "%USERPROFILE%\Desktop\LIN AIGC 自动化客户端.lnk" >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix" /f >nul 2>&1
timeout /t 2 /nobreak >nul
rmdir /s /q "%TARGET%"
endlocal
```

**目录重定位要点**：PyInstaller onedir 的 `_internal` 与 exe 同目录，整体搬到
`%LOCALAPPDATA%\Programs\YanlinMatrix` 后相对路径不变，可直接运行；**用户数据仍在
`%APPDATA%\Yanlin`**，升级/卸载都不动它。

## 3. installer.sed（模板，编码必须是 ANSI/GBK）

```ini
[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=1
HideExtractAnimation=1
UseLongFileName=1
InsideCompressed=1
CAB_FixedSize=0
CAB_ResvCodeSigning=0
RebootMode=N
InstallPrompt=
DisplayLicense=
FinishMessage=
TargetName=D:\bendihua\packaging\dist\YanlinMatrix-Setup-3.8.4.exe
FriendlyName=LIN AIGC 自动化客户端 3.8.4 安装程序
AppLaunched=install.cmd
PostInstallCmd=<None>
AdminQuietInstCmd=
UserQuietInstCmd=install.cmd
SourceFiles=SourceFiles
[Strings]
FILE0="payload.zip"
FILE1="install.cmd"
FILE2="uninstall.cmd"
FILE3="readme.txt"
[SourceFiles]
SourceFiles0=D:\bendihua\packaging\iexpress\payload\
[SourceFiles0]
%FILE0%=
%FILE1%=
%FILE2%=
%FILE3%=
```

编译：`"%SystemRoot%\System32\iexpress.exe" /N /Q D:\bendihua\packaging\iexpress\installer.sed`

> 坑位（务必照做）：① SED 必须 **GBK/ANSI** 保存，UTF-8 会把中文 FriendlyName 变乱码；
> ② 路径**不要含中文/空格**（构建目录用 ASCII，本令用 `D:\bendihua` 可以）；
> ③ payload.zip ≤ 2 GB（本包压后约 100 MB）；④ `iexpress /N` 不弹界面，失败时看返回码。

## 4. 构建脚本 build_iexpress.py（要做的事）

1. 读 `core/version.py` 的 `APP_VERSION`；
2. `Compress-Archive -Path packaging\dist\YanlinMatrix\* -DestinationPath payload\payload.zip -Force`；
3. 把 `install.cmd` / `uninstall.cmd` / `readme.txt` 写入 payload，并把版本号替换进 install.cmd 与 readme；
4. 渲染 `installer.sed`（替换版本号与 TargetName），**以 GBK 编码写盘**；
5. 调 `iexpress /N /Q installer.sed`，校验输出 exe 存在且 > 50 MB；
6. 打印 SHA256。

## 5. 验收（7 项，各自截图）

1. 双击 `YanlinMatrix-Setup-3.8.4.exe` → 有解压进度 → 自动安装并启动程序；
2. 安装位置 = `%LOCALAPPDATA%\Programs\YanlinMatrix`（**免管理员**）；
3. 开始菜单有「LIN AIGC 自动化客户端」，图标正确；
4. 控制面板「应用」出现同名项，版本 3.8.4、发布者 Yanlin，可卸载；
5. 覆盖安装：先装 3.8.3 再装 3.8.4 → 程序目录更新，`%APPDATA%\Yanlin\config.json` 与历史库保留；
6. 卸载后：程序目录删除、快捷方式与注册表项清空、`%APPDATA%\Yanlin` 保留；
7. 便携 zip 仍可解压即用（两条发布线并存）。

## 6. 发布

```bat
certutil -hashfile packaging\dist\YanlinMatrix-Setup-3.8.4.exe SHA256
certutil -hashfile packaging\dist\YanlinMatrix-v3.8.4-win64-portable.zip SHA256
gh release create v3.8.4 "packaging\dist\YanlinMatrix-Setup-3.8.4.exe" "packaging\dist\YanlinMatrix-v3.8.4-win64-portable.zip" --title "v3.8.4 整壳重构完成" --notes-file docs\review\release-notes-v384-20261209.md
```
Release notes 必写：安装方式（自解压安装器 / 便携）、**未签名会触发 SmartScreen**、Win11 待补冒烟、两行 SHA256。

## 7. 红线

1. 安装包内不得含 `config.json` / 日志 / `temp/` / `screenshots/` / `tests/`；
2. 用户数据只能落 `%APPDATA%\Yanlin`，不得写入安装目录；
3. 不改 `install.cmd` 的免提权路径（HKCU），否则普通用户装不了；
4. 不伪造"已签名"；未配置证书就写"未签名"；
5. IExpress 产物必须能通过第 5 节 7 项，不接受"在我这儿能跑"。
