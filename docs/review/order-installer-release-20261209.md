# 安装器与发布执行令（最终）· 2026-12-09

> 起草：lead（审核）｜执行：WorkBuddy｜基线：`main @ af9e57f`，v3.8.4
> 目标：交付**安装器**（像 GitHub 下载的软件一样：向导安装、开始菜单、卸载项、覆盖升级），
> 同时保留便携 zip；两步发布到 GitHub Release。

## 0. 现状核验（我实测）

| 项 | 实测 | 判定 |
|---|---|---|
| 版本 / 包 | `APP_VERSION='3.8.4'`，`YanlinMatrix-v3.8.4-win64-portable.zip` 99 MB | ✅ |
| HEAD / 远端 | `af9e57f` == `origin/main`，工作区干净 | ✅ |
| 旧主题 UI | `THEMES` = dark/light；`hifidelity.py` 已删；主题卡 3 张 + 四色球（blue/indigo/purple/teal） | ✅ |
| 动效层 | `ui/shell/tokens.py` 有 m1–m8 参数（每条带 `src=` 溯源）；`ui/motion_presets.py` 为唯一读取层，被 8 个模块引用；`tests/test_motion_tokens.py` 存在 | ✅ |
| 依赖/JS | 无 JS 文件进入 `ui/`，无新依赖 | ✅ |
| 安装器脚本 | `packaging/installer.iss` 已就绪（AppId / 开始菜单 / 可选桌面图标 / 卸载 / 静默） | ✅ 待编译 |
| 打包源 | `packaging/dist/YanlinMatrix/` 379 文件 / 251.3 MB（onedir） | ✅ |
| 工具链 | `winget` v1.30 可用；**Inno Setup 未安装**；`gh` 已登录 Ayanlin1688（repo 权限） | ⚠️ 需装 ISCC |

## 1. 先确认/补齐的三件（做完才编译安装器）

| # | 项 | 要求 |
|---|---|---|
| A1 | M8 无落点 | `motion_presets.NO_LANDING=('m8',)`，当前本工程无滑杆控件（缩放是 9 档 ComboBox）——**接受**这一决策，但必须在 `docs/review/` 写明「M8 仅登记参数、无落点」，并给后续若加滑杆的接线点 |
| A2 | 18 failed 定性 | 交付 **9 条 FAILED + 9 条 SUBFAILED 原文**，逐条标「白名单内 / 顺序依赖」；3 条单跑复现通过的要给命令与耗时 |
| A3 | M1/M3/M4/M5 接线 | 若只是注释对齐、没有真实动效，需说明哪几组已接线、哪几组仅参数；**已接线**的要给消费点文件行号 |

## 2. 安装器构建（按顺序执行）

```bat
:: 1) 装 Inno Setup 6（无需重启）
winget install --id JRSoftware.InnoSetup -e --silent --accept-package-agreements --accept-source-agreements
:: 2) 确认编译器就位
dir "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
:: 3) 复用现有 PyInstaller 产物，只编安装器
python -X utf8 packaging\build_release.py --no-build --installer
:: 4) 产物
dir packaging\dist\YanlinMatrix-Setup-3.8.4.exe
```

说明：`installer.iss` 已含 `AppId`（同一 GUID，升级可覆盖）、`DefaultDirName={autopf}\YanlinMatrix`、
`Compression=lzma2`、`WizardStyle=modern`、`ArchitecturesAllowed=x64compatible`、
`CloseApplications=yes`、可选桌面图标（默认不勾）、`legal\eula.txt` 存在时自动挂许可页。

## 3. 安装器验收（7 项，逐项截图留证）

1. 双击 Setup → 现代向导，中/英双语可选；
2. 安装到 `C:\Program Files\YanlinMatrix`（per-machine，UAC 提权一次）；
3. 开始菜单出现「LIN AIGC 自动化客户端」；桌面图标默认不勾、勾选后出现在桌面；
4. 控制面板「应用」里显示 名称 / 版本 3.8.4 / 发布者 Yanlin，可卸载；
5. **覆盖升级**：先装 3.8.3 再装 3.8.4，`%APPDATA%\Yanlin\config.json` 与历史库不被覆盖；
6. 静默安装 `YanlinMatrix-Setup-3.8.4.exe /SILENT /NORESTART` 成功（企业部署）；
7. 卸载后：程序目录清空，`%APPDATA%\Yanlin` 保留（用户数据不删）。

## 4. 发布（GitHub Release，两个资产）

```bat
:: 资产与校验
certutil -hashfile packaging\dist\YanlinMatrix-Setup-3.8.4.exe SHA256
certutil -hashfile packaging\dist\YanlinMatrix-v3.8.4-win64-portable.zip SHA256
:: 建 release（gh 已登录 Ayanlin1688）
gh release create v3.8.4 ^
  "packaging\dist\YanlinMatrix-Setup-3.8.4.exe" ^
  "packaging\dist\YanlinMatrix-v3.8.4-win64-portable.zip" ^
  --title "v3.8.4 整壳重构完成" --notes-file docs\review\release-notes-v384-20261209.md
```

Release notes 必含：整壳重构范围（侧栏六交互 / 12 项导航 / 玻璃四步 / 3 档主题 / 8 页页头）、
安装方式（Setup / 便携）、**未签名说明**（SmartScreen 会提示）、Win11 待补冒烟、SHA256 两行。

## 5. 最终回归（编译安装器之前跑一次）

```bat
python -X utf8 -m pytest tests -q                      :: 失败 ⊆ 14 条白名单，附 FAILED 原文
python -X utf8 scripts\verify_responsive.py           :: 4 档 × 3 缩放全过
python -X utf8 scripts\capture_shell_screens.py       :: 截图矩阵刷新
```

## 6. 红线

1. 安装器**不得**打包 `config.json` / 日志 / `temp/` / `screenshots/` / `tests/`；
2. 不得改 `AppId`（改了就不能覆盖升级）；
3. 不得把 `%APPDATA%\Yanlin` 纳入安装目录（用户数据必须独立）；
4. 未配置 `YANLIN_SIGN_COMMAND` 时必须如实标注"未签名"，不许伪称已签名；
5. 不动 `origin`、不 force push；提交走 `sync_github.py`。
