# 打包前总核查 + 最终执行令 · 2026-12-09

> 起草：lead（审核）｜执行：WorkBuddy｜基线：`main @ fcab6e1`，v3.8.4
> 原则：**先核查、全部完成、再打包**。本令最后一节是打包门禁，未过即不许出 Setup。

## 一、核查结论（我实测，逐项）

| 维度 | 实测 | 判定 |
|---|---|---|
| UI 整壳覆盖 | `ui/` 38,499 行；未改 19 文件 / 1,967 行 → **覆盖 94.9%**；剩余全为基础设施（scaling/responsive/i18n_helpers/model_catalog_controller/window_backdrop/image_async/tokens/window_resize/fonts/file_actions）与 3 个数据/图标模块（model_options/platform_profiles/navigation_icons） | ✅ 整壳完成 |
| 旧主题 UI | `THEMES`=dark/light；`hifidelity.py` 已删；主题卡 3 + 四色球；旧中文名残留 3 处均为描述句/示例文案 | ✅ 已删净 |
| 动效 | `SHELL_MOTION` 含 m1–m8（带 `src=` 溯源）；`ui/motion_presets.py` 为唯一读取层，被 5 个模块消费；`QPropertyAnimation` 54 处；`tests/test_motion_tokens.py` 在位 | ✅ 真接线 |
| M8 | `NO_LANDING=('m8',)`，本工程无滑杆（缩放是 9 档 ComboBox） | ⚠️ 接受，需落文档 |
| 全量测试 | `final_full_v384.log`：18 failed / 2267 passed / 5506 subtests；其中 **3 条单跑通过**（`test_history_cleanup_ui` 的 active_ledger、`test_settings_card_layout` 的 heading、`test_video_creation_page` 的 duration fill，3 passed in 7.72s） | ⚠️ 顺序依赖，非代码缺陷 |
| 跨设备依赖 | `_internal/PyQt5/Qt5/bin/Qt5Core.dll` + `MSVCP140.dll` 自带；`imageio_ffmpeg` 自带 ffmpeg；`VCRUNTIME140(_1).dll` 齐 | ✅ 干净机器可跑 |
| 路径策略 | 配置 `%APPDATA%\Yanlin`（`YANLIN_CONFIG_DIR` 可覆盖为便携）；资产走 `sys._MEIPASS`；无真实硬编码盘符（仅示例文案 `D:\图片\产品白底图.jpg`） | ✅ |
| 安装器 | IExpress 可用；`installer.cmd/SED` 方案已定；**尚未产出 Setup exe** | ❌ 未完成 |
| 签名 / Win11 | 未签名；Win11 冒烟未做 | ⚠️ 内测标注 |

## 二、未完成清单（按阻塞级别）

### P0（打包前必须完成）
1. **IExpress 自解压安装器**（含目录重定位、快捷方式、HKCU 卸载项、覆盖升级、卸载清理）；
2. **跨设备安装校验**：中文/空格用户名路径、干净机器无 %APPDATA% 首次启动、U 盘便携模式；
3. **失败清单定性**：3 条顺序依赖用例需给出「单跑通过命令 + 耗时」并纳入 flaky 记录（或隔离修复）。

### P1（打包可带，但要写进 release notes）
4. Win11 冒烟（缩放/断点/玻璃三项至少跑一遍）；
5. 未签名说明（SmartScreen 提示）；
6. M8 无落点文档化；
7. `installer.iss` 与 Inno 路径已不被使用 → 标注「保留备选」。

### P2（下一版）
8. `window_backdrop.py`（DWM 旧窗口层）整壳化；
9. 三条 flaky 用例的根因隔离（`pytest-randomly` 顺序或状态泄漏）。

## 三、执行令

### D1 跨设备加固（改 install.cmd 与启动路径，不改 UI）
```bat
:: 1) 全部路径加引号，PowerShell 用 -LiteralPath；目标路径允许中文/空格
:: 2) 安装前检测运行实例：taskkill /IM YanlinMatrix.exe /F，失败则提示「请先退出程序」
:: 3) payload 校验：install.cmd 内 certutil -hashfile payload.zip SHA256 与随包 hash.txt 比对，不符即中止
:: 4) 安装日志：>> "%TEMP%\YanlinSetup.log" 2>&1，失败给中文短句 + 日志路径
:: 5) 便携模式：安装目录放 portable.flag 时，写 YANLIN_CONFIG_DIR=<安装目录>\data（不污染 %APPDATA%）
:: 6) 卸载：先问「是否保留用户数据（%APPDATA%\Yanlin）」，默认保留
```

### D2 安装器构建（IExpress）
1. `packaging/iexpress/build_iexpress.py`：读 `APP_VERSION` → `Compress-Archive` 生成 `payload/payload.zip` →
   写 `install.cmd / uninstall.cmd / readme.txt / hash.txt`（版本号替换）→ 渲染 `installer.sed`（**GBK 写盘**）→
   调 `%SystemRoot%\System32\iexpress.exe /N /Q installer.sed` → 校验产物 > 50MB → 打印 SHA256；
2. 产物：`packaging/dist/YanlinMatrix-Setup-3.8.4.exe`。

### D3 安装器验收（8 项，逐项截图）
1. 双击 → 解压进度 → 自动安装并启动；
2. 装到 `%LOCALAPPDATA%\Programs\YanlinMatrix`，**全程无 UAC**；
3. 开始菜单项与图标正确；桌面图标可选；
4. 控制面板「应用」显示 3.8.4 / Yanlin，可卸载；
5. **覆盖安装**：3.8.3 → 3.8.4，`%APPDATA%\Yanlin\config.json` 修改时间不变；
6. **中文用户名路径**（新建 `C:\Users\测试 用户`）安装并启动成功；
7. **便携模式**：安装到 U 盘目录 + `portable.flag`，配置写 `data\config.json`，拔盘后本机不残留；
8. 卸载后：目录/快捷方式/注册表清空，用户数据保留。

### D4 发布
```bat
certutil -hashfile packaging\dist\YanlinMatrix-Setup-3.8.4.exe SHA256
certutil -hashfile packaging\dist\YanlinMatrix-v3.8.4-win64-portable.zip SHA256
gh release create v3.8.4 "packaging\dist\YanlinMatrix-Setup-3.8.4.exe" "packaging\dist\YanlinMatrix-v3.8.4-win64-portable.zip" --title "v3.8.4 整壳重构完成" --notes-file docs\review\release-notes-v384-20261209.md
```
Release notes 必含：安装/便携两种方式、未签名提示、Win11 待补、两行 SHA256、卸载保留数据说明。

## 四、打包门禁（全部为真才允许出包）

```bat
:: 1 主题收敛
python -X utf8 -c "from ui import palettes as p; assert list(p.THEMES)==['dark','light']; assert len(p.combo_choices()[0])==3"
:: 2 旧 UI 清零
grep -rn "9 套主题" ui/ core/          :: 0
grep -rn "Theme.DARK)" ui/             :: 0
:: 3 动效层
python -X utf8 -m pytest tests/test_motion_tokens.py tests/test_design_tokens.py tests/test_button_audit.py -q   :: 全绿
:: 4 全量
python -X utf8 -m pytest tests -q      :: 失败 ⊆ 14 条白名单 + 3 条已记录 flaky（附原文）
:: 5 安装器
packaging\dist\YanlinMatrix-Setup-3.8.4.exe 存在且 > 50MB
:: 6 跨设备
D3 的 6/7 两项（中文路径、便携模式）通过
```

任一项为假 → **不出包**，按门号退回。

## 五、红线

1. 安装器内不得含 `config.json`/日志/`temp/`/`screenshots/`/`tests/`；
2. 用户数据只落 `%APPDATA%\Yanlin`（便携模式落安装目录 `data/`，靠 `portable.flag` 显式开启）；
3. 不改 UI 与业务代码来"让门禁通过"；
4. 未签名必须如实标注，不许写"已签名/已验签"；
5. 不 force push、不改 origin、提交走 `sync_github.py`。
