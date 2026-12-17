# 打包与发布（packaging）

一键构建免安装版、便携 zip 与安装器脚本。用户端 **零 Python、零 Git**。

## 构建（开发机）

```powershell
# 在仓库根目录，使用项目运行环境
D:\fxaitool\conda\app\python.exe -X utf8 packaging\build_release.py            # 打包 + 便携 zip + 版本清单
D:\fxaitool\conda\app\python.exe -X utf8 packaging\build_release.py --installer # 额外构建 Inno Setup 安装器
```

产物（`packaging\dist\`）：

| 产物 | 说明 |
|---|---|
| `YanlinMatrix\` | PyInstaller onedir 免安装目录（双击 `YanlinMatrix.exe` 即用） |
| `YanlinMatrix-v<版本>-win64-portable.zip` | 便携包（解压即用） |
| `update-manifest.json` | 版本清单（版本 / 大小 / SHA-256），供后续发布与更新检查使用 |
| `YanlinMatrix-Setup-<版本>.exe` | Inno Setup 安装器（需本机安装 Inno Setup 6 后构建） |

## 安装器（Inno Setup）

- 脚本：`installer.iss`（中文 + 英文双语言、桌面图标可选、安装后可直接启动）。
- 本机未安装 Inno Setup 时构建脚本会跳过安装器并给出提示；安装 [Inno Setup 6](https://jrsoftware.org/isinfo.php) 后重跑即可。
- 未签名的安装器在部分电脑上会提示「未知发布者」；正式分发前需要 **代码签名证书**。
- 已内置签名挂点：配置环境变量 `YANLIN_SIGN_COMMAND`（含 `{file}` 占位）后，构建脚本会自动对 exe / 便携 zip / 安装器调用签名命令。示例：
  `YANLIN_SIGN_COMMAND=signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /f cert.pfx {file}`

## 数据目录

- 用户数据（配置 / 日志 / 提交账本 / 历史库 / 模型缓存）位于 `%APPDATA%\Yanlin\`；首次启动会自动从旧位置搬迁。
- 便携模式：设置环境变量 `YANLIN_CONFIG_DIR=<目录>` 可把配置与数据固定到任意自定义目录。

## 依赖锁定

- 运行时依赖固定在仓库根 `requirements.txt`（PyQt5 / PyQt-Fluent-Widgets / PyQt-Frameless-Window / requests / cryptography / imageio-ffmpeg==0.6.0，均锁精确版本）；CI 与发布构建统一从该文件安装。
- 升级任一依赖需配套全量回归；重点回归项：许可验签（cryptography）、界面猴补丁（PyQt-Fluent-Widgets）。

## macOS 预留

- 脚本：`build_macos.py`，只在 macOS 上执行。
- 构建 `.app`：`python packaging/build_macos.py`
- 同时生成 `.dmg`：`python packaging/build_macos.py --dmg`
- 产物在 `packaging/dist/YanlinMatrix.app` / `YanlinMatrix.dmg`。
- 当前未签名；正式分发前需使用 Apple Developer 证书完成 codesign 与 notarization。
- 平台相关 Win32 调用已有 `sys.platform == "win32"` 兜底；macOS 首次实机验证仍需在 Mac 上执行全量测试。

## 图标

品牌源图保存在 `assets/source/icon-lin.png`。运行 `python scripts/generate_brand_icons.py`
可用 Pillow 重新生成透明圆角的 `assets/app.png`、512px 大图、精简小标和多尺寸 `assets/app.ico`。
PyInstaller、窗口图标和安装器统一使用该 ICO，用户可见品牌名保持 `Yanlin Smart-Creation Matrix`。
