# v4.1.0 发布说明 · 复刻文档驱动 / 新模型接入 / 时长校验 / UI 门禁升级

> 版本 `4.1.0`（`core/version.py::APP_VERSION`）｜上一版 `v4.0.0`（2026-12-11）｜发布日期 2026-12-17
> Release 标题建议：`v4.1.0 复刻文档驱动 · 新模型接入 · 时长校验与 UI 门禁升级`

## 一、更新内容

### 变更

- 爆款复刻改为 docs 协议/能力驱动：接入新模型 HappyWan s-480 / s-720 / s-1080 与按条计费 720 / 1080、
  PixVerse-V7、Kling 4.5-480 / 1080，模型能力、计费方式与时长规则随文档同步。
- 爆款复刻模型必须由用户显式选择（不再自动选中第一个）；内置技能改为自动调用（爆款复刻自动叠加
  replica-hypit、图片/视频反推自动叠加 visual-analysis），界面不再显示技能下拉，技能停用时自动跳过。
- 视频制作页支持 HappyWan 的 `/videos` 端点（此前会错误落到 `/video/generations`）。
- 参考视频时长与参考素材合计上限校验：超限、时长探测失败或本机缺少 ffmpeg/ffprobe 探测组件时
  一律拒绝提交并给出可操作提示；运行时依赖锁定 `imageio-ffmpeg==0.6.0` 随包分发。
- UI 门禁升级为双主题（light / dark）× 四档缩放 × 8 页，并接入提交前与 CI；跳过门禁需留痕可核对。
- 主按钮、步骤条、图片生成页的暗色对比度与禁用态调整，补充按钮按压反馈；设置页靛蓝预设色
  由 #6366F1 调整为 #4F46E5 以满足对比度要求。

### 修复

- 窗口销毁后动画回调访问已删控件导致的崩溃，并加固 4 条时序敏感测试。
- 爆款复刻占位保存语义与未选模型时的重复提示，空模型文案与占位翻译缓存。
- 英文界面动态时长错误被反向翻回中文、中文模板不翻译、复刻错误码英文译文缺失等本地化问题。
- PixVerse-V7 协议解析与 docs.html 地址 / 失败回退；happywan 按条计费 720 / 1080 能力同步。
- 视觉分析 / 反推默认模型与兜底列表对齐上游可用项；工作台摘要文案、布局档位与缩放标签同步。
- 强制退出安全阀在阻塞任务下防死锁、退出前线程收尾，以及标题栏空状态标签与滚动条箭头命中区修复。

## 二、产物与校验

> 本机已用 `sha256sum` 与 `certutil -hashfile <文件> SHA256` 双向复算，结果逐位一致。

| 文件 | 字节数 | SHA256 |
|---|---|---|
| `YanlinMatrix-Setup-4.1.0.exe` | 75,077,682 | `52032bd8b80e281dfd66976848c6c8bf4e6be3d31ce1ac39be5ee63545b57e98` |
| `YanlinMatrix-v4.1.0-win64-portable.zip` | 104,068,033 | `3a9aacad5e32314ab12b948a15c3012fbdb0a384794328ca2b668db28fa11df9` |
| `YanlinMatrix-Setup-4.1.0-iexpress.exe` | 103,662,080 | `1ea62da450506c99f7a2ffa88898c84719714d95fe29a21adb7dd49ba6c2800b` |
| `update-manifest.json` | 461 | `1f250cce3dcd0116ac64cb0b105da2d632766210b9609686c7f349458ad313a5` |

校验命令：

```powershell
certutil -hashfile .\YanlinMatrix-Setup-4.1.0.exe SHA256
certutil -hashfile .\YanlinMatrix-v4.1.0-win64-portable.zip SHA256
certutil -hashfile .\YanlinMatrix-Setup-4.1.0-iexpress.exe SHA256
certutil -hashfile .\update-manifest.json SHA256
```

`update-manifest.json` 中 `assets[0]` 的 `file` / `size` / `sha256` 与便携包一致，
`download_url` 指向
`https://github.com/Ayanlin1688/-/releases/download/v4.1.0/YanlinMatrix-v4.1.0-win64-portable.zip`。

## 三、安装与升级

- **推荐**：运行 `YanlinMatrix-Setup-4.1.0.exe`（Inno Setup 安装版，向导：启动选安装模式 →
  许可协议 → 目标路径 → 附加任务 → 完成），按用户安装，免 UAC。
- **备用**：`YanlinMatrix-Setup-4.1.0-iexpress.exe` 为 IExpress 自解压安装器（无向导页），
  适用于 Inno 安装器被安全软件拦截或无法运行的环境；安装目录同为
  `%LOCALAPPDATA%\Programs\YanlinMatrix`，同样免管理员权限。
- **便携版**：`YanlinMatrix-v4.1.0-win64-portable.zip` 解压即用，不写注册表。
- **升级**：直接运行新版安装包覆盖安装即可，配置与历史保留在 `%APPDATA%\Yanlin`；
  卸载默认不删除用户数据。

## 四、系统要求与已知限制

- Windows 10 1909 / 22H2 或 Windows 11（x64）；显示缩放 100% / 125% / 150% / 175% 已适配。
- 需自备各家模型服务的 API Key；本软件不含任何账号或额度。
- **未签名**：SmartScreen 会提示「未知发布者」，属正常现象；若文件被标记为来自网络，
  可在文件属性中勾选「解除锁定」后再运行。校验文件完整性请使用上表 SHA256。
- video-v3 的「受限内容」失败属中转站运行时风控，应用侧仅做提示词编译与提交。

## 五、打包验收摘要

- 洁净检查：`scripts/check_release_clean.py` 通过，产物无 `config.json`、`.env`、数据库、日志等本地数据混入。
- 产物冒烟：隔离配置目录启动 `YanlinMatrix.exe`，10 秒后进程存活、无崩溃，优雅退出码 `0`；
  包内 `_internal/imageio_ffmpeg` 的 ffmpeg 可执行文件存在。
- 运行环境：未做代码签名；Win11 真机全量安装/缩放验证范围以 v4.0.0 既有记录为准，本轮未新增 Win11 实机声明。
