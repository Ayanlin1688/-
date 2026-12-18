# v4.1.1 性能修复：启动不再预建历史页 · 历史操作列按需创建

> 版本 `4.1.1`（`core/version.py::APP_VERSION`）｜上一版 `v4.1.0`（2026-12-17）｜发布日期 2026-12-18
> Release 标题建议：`v4.1.1 性能修复：启动不再预建历史页 · 历史操作列按需创建`

## 一、更新内容

### 修复 / 性能

- 历史页不再在启动期预建，改为首次进入时构建；主窗口构造从 3570.8 ms 降至 687.6 ms（-80.7%，测试机 offscreen 三次中位数），启动后事件循环超过 50 ms 的停顿从 11 次 / 14 s 降至 0 次。
- 历史页操作列改为轻量宿主按需实例化操作按钮，首次打开历史页从 2756 ms 降至 1498–1664 ms（不同批次约 1.5–1.7 s），保留原操作、按钮 objectName、提示、筛选、删除、复刻和待确认入口。
- 修复历史页「产品」列叠字/重影与完成时间列重复绘制：覆写 `HistoryItemDelegate.initStyleOption`，列 3/8 不再绘制原生文本、列 4 预先省略；产品正文改用 13px 普通单元格字体，不再叠加 micro 粗体文本。任务名过长时正常显示省略号。

### 沿用 v4.1.0

- 复刻文档驱动、新模型接入、参考视频时长校验、双主题 × 四档缩放 × 8 页 UI 门禁等功能沿用 v4.1.0。

## 二、产物与校验

> 以下为 2026-12-18 构建产物的实测字节数与 SHA256；manifest 的下载地址已指向 v4.1.1 Release 资源。

| 文件 | 字节数 | SHA256 |
|---|---|---|
| `YanlinMatrix-Setup-4.1.1.exe` | 75665995 | `f968b7656126ecca54a9ab6cf0a8a7324066847477dbc152061fc18450d90e43` |
| `YanlinMatrix-v4.1.1-win64-portable.zip` | 105136219 | `d926c7603f99190b75a98355af1d2dbe943423d79298ffeacdc8bbac8293e6d1` |
| `YanlinMatrix-Setup-4.1.1-iexpress.exe` | 104717824 | `ed94565a9cd292eba78a597717277142856f7e1731c66a29d25c610255756dfc` |
| `update-manifest.json` | 448 | `fabdfab5f27425c8aa83c76a4b9ddf7a8a6542007330b5e5a5d2320d928b859e` |

校验命令：

```powershell
certutil -hashfile .\YanlinMatrix-Setup-4.1.1.exe SHA256
certutil -hashfile .\YanlinMatrix-v4.1.1-win64-portable.zip SHA256
certutil -hashfile .\YanlinMatrix-Setup-4.1.1-iexpress.exe SHA256
certutil -hashfile .\update-manifest.json SHA256
```

`update-manifest.json` 中 `assets[0]` 的 `file` / `size` / `sha256` 应与便携包一致，`download_url` 应指向 4.1.1 Release 资源。

## 三、安装与升级

- **推荐**：运行 `YanlinMatrix-Setup-4.1.1.exe`（Inno Setup 安装版，向导：启动选安装模式 → 许可协议 → 目标路径 → 附加任务 → 完成），按用户安装，免 UAC。
- **备用**：`YanlinMatrix-Setup-4.1.1-iexpress.exe` 为 IExpress 自解压安装器（无向导页），适用于 Inno 安装器被安全软件拦截或无法运行的环境；安装目录为 `%LOCALAPPDATA%\Programs\YanlinMatrix`，同样免管理员权限。
- **便携版**：`YanlinMatrix-v4.1.1-win64-portable.zip` 解压即用，不写注册表。
- **升级**：直接运行新版安装包覆盖安装即可，配置与历史保留在 `%APPDATA%\Yanlin`；卸载默认不删除用户数据。

## 四、系统要求与已知限制

- Windows 10 1909 / 22H2 或 Windows 11（x64）；显示缩放 100% / 125% / 150% / 175% 已适配。
- 需自备各家模型服务的 API Key；本软件不含任何账号或额度。
- **未签名**：SmartScreen 会提示「未知发布者」，属正常现象；若文件被标记为来自网络，可在文件属性中勾选「解除锁定」后再运行。
- 首次点设置、电商图制作等懒页仍需约 1–4 s，本版未处理。
- video-v3 的「受限内容」失败属中转站运行时风控，应用侧仅做提示词编译与提交。

## 五、验收摘要

- 历史页首次渲染回归测试验证 100 条记录不会同步创建操作按钮。
- 发布前 UI 门禁继续覆盖双主题、四档缩放与全页面布局检查。
