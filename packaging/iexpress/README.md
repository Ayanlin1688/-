# IExpress 自解压安装器构建（packaging/iexpress）

本目录只负责**发布脚本**，不修改任何 UI / 业务 Python 代码。
产物与现有便携 zip 并存，两条发布线互不替代。

## 1. 目录结构

```
packaging/iexpress/
  build_iexpress.py          构建入口：读版本 -> 洁净门禁 -> 压缩 -> 渲染模板 -> IExpress 编译 -> 校验
  install.cmd.template       install.cmd 模板（UTF-8 源，输出 GBK）
  uninstall.cmd.template     uninstall.cmd 模板（UTF-8 源，输出 GBK）
  readme.txt.template        readme.txt 模板（UTF-8 源，输出 GBK）
  installer.sed.template     IExpress SED 模板（UTF-8 源，输出 GBK）
  README.md                  本文件
  payload/                   运行时生成（可重建）
    payload.zip              YanlinMatrix/ 目录内容压缩，随包含 hash.txt
    hash.txt                 payload.zip 的 SHA256
    install.cmd / uninstall.cmd / readme.txt
  installer.sed             运行时生成（GBK 编码）
packaging/dist/
  YanlinMatrix-Setup-<版本>-iexpress.exe    最终产物（备选形态，不与 Inno 主产物同名）
```

## 2. 构建

在仓库根目录执行：

```bat
py -3.12 -X utf8 -m py_compile packaging/iexpress/build_iexpress.py
py -3.12 -X utf8 packaging/iexpress/build_iexpress.py
```

前置条件：

- `packaging/dist/YanlinMatrix/YanlinMatrix.exe` 已由 PyInstaller 生成；
- Windows 自带 `C:\Windows\System32\iexpress.exe` 与 Windows PowerShell 5.1 可用；
- payload 通过洁净门禁：`config.json`、日志、`temp/`、`screenshots/`、`tests/`、
  `portable.flag`、`data/` 等禁止混入。

脚本打印的关键行：

```
[build] 版本源：core/version.py -> APP_VERSION=3.8.4
[build] 洁净门禁通过：payload 源文件 379 个
[build] payload SHA256：...
[build] 产物：D:\bendihua\packaging\dist\YanlinMatrix-Setup-3.8.4-iexpress.exe
[build] 体积：... 字节
[build] 产物 SHA256：...
```

版本号**唯一来源**是 `core/version.py::APP_VERSION`，脚本不做硬编码。
模板占位符：`__VERSION__`、`__APPNAME__`、`__TARGET_EXE__`、`__SOURCE_DIR__`。

## 3. 为什么 .cmd / .sed 必须以 GBK 写盘

目标机是中文 Windows，`cmd.exe` 默认代码页 936（GBK）。模板源文件按 UTF-8 维护便于
版本控制和编辑，构建时由脚本读 UTF-8、写 GBK。SED 里含中文 `FriendlyName`，
若写成 UTF-8，IExpress 读到的会是乱码。README/说明文本同样写 GBK，记事本可正常显示。

## 4. 安装行为（install.cmd）

1. 整段安装过程通过 `cmd /c ""%~f0" /__inner" >> "%TEMP%\YanlinSetup.log" 2>&1`
   记录日志；失败时控制台给出中文短句和日志路径。
2. 先校验 `payload.zip` 的 SHA256（与随包 `hash.txt` 比对，忽略大小写/空格），
   再 `taskkill /IM YanlinMatrix.exe /F`，并用 `tasklist` 复核进程确实退出；
   未退出则提示「请先退出程序，再运行安装」并返回非零码。
3. 所有路径加双引号；PowerShell 处理文件一律 `-LiteralPath`
   （`Expand-Archive -LiteralPath ...`，快捷方式清理用 `Remove-Item -LiteralPath ...`）。
4. 解压到 `%LOCALAPPDATA%\Programs\YanlinMatrix`（HKCU，免 UAC），写开始菜单快捷方式
   「LIN AIGC 自动化客户端」，图标为 `_internal/assets/app.ico`。
5. 写 HKCU 卸载项：`DisplayName` / `DisplayVersion` / `Publisher=Yanlin` /
   `InstallLocation` / `DisplayIcon` / `UninstallString` / `NoModify` / `NoRepair`；
   注册表操作同样走 PowerShell（`New-ItemProperty -LiteralPath`），不依赖 `reg.exe`。
6. 生成 `YanlinMatrix-portable.cmd`：每次运行检测同目录 `portable.flag`，存在才设置
   `YANLIN_CONFIG_DIR=<安装目录>\data` 再启动主 exe；正式快捷方式直指 exe，
   不继承任何 `set`，因此不会误入便携模式，也未用 `setx` 污染系统环境。
7. 最后 `start "" "%TARGET%\YanlinMatrix.exe"` 启动程序。

> 关键点：应用自身**不识别** `portable.flag`，只识别 `YANLIN_CONFIG_DIR`（见
> `core/config_manager.py::default_config_path`），所以便携模式必须由 launcher 实现。

补充开关：

- `YANLIN_INSTALL_DIR=<绝对路径>` 可覆盖安装目录（支持中文与空格，末尾反斜杠会自动去掉）；
  未设置时仍用 `%LOCALAPPDATA%\Programs\YanlinMatrix`。
- `/SILENT` 参数或环境变量 `YANLIN_SILENT_INSTALL=1` 为静默安装：安装完成后不自动启动程序。
  IExpress Setup 无法透传自定义参数，因此走环境变量通道。
- 所有 .cmd / .sed 落盘统一 **CRLF**。LF-only 的中文 GBK 批次文件在 cp936 的 cmd.exe 上
  会被错行解析（出现 `'ILENT' 不是内部或外部命令` 一类截断错误），`render()` 已做规范化。

## 5. 卸载行为（uninstall.cmd）

- 询问「是否保留用户数据（%APPDATA%\Yanlin）？[Y/n]」，默认 Y 保留；
- 选 `n` 后再次确认，输入 `Y` 才删除用户数据；
- 无论选择都清理程序目录、开始菜单快捷方式、桌面快捷方式、HKCU 卸载项。
- 询问在控制台进程完成，不做整段重定向，保证用户输入可见。

## 6. IExpress SED 要点

- `AppLaunched=cmd.exe /c install.cmd`：直接写裸 `install.cmd` 会报
  `Error creating process`；
- `HideExtractAnimation=0`：保留解压进度动画（草案里的 `=1` 会隐藏进度，验收项①要求可见）；
- `ShowInstallProgramWindow=1`：安装脚本窗口可见；
- `TargetName` 为构建时计算出的绝对路径，`FriendlyName` 带版本号；
- SED 必须以 GBK 写盘。

## 7. 验证

```bat
certutil -hashfile packaging\dist\YanlinMatrix-Setup-3.8.4-iexpress.exe SHA256
git status --short
```

洁净门禁也可单独跑：

```bat
py -3.12 -X utf8 scripts/check_release_clean.py
```

## 8. 注意

- 产物**未签名**，首次运行可能触发 SmartScreen；发布说明必须如实写明，不得宣称已签名。
- IExpress SED 路径不要包含中文或单引号（本仓使用 `D:\bendihua` 满足该约束）。
- 构建脚本只生成 `packaging/iexpress/` 与 `packaging/dist/` 下的产物，
  不写入任何业务源码、配置或用户数据。
