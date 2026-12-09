# v3.8.4 发布核验 + UI/性能/兼容性抽检 · 2026-12-09 22:10

> 核验人：lead｜对象：`81887e0`、tag `v3.8.4`、Release 双资产
> 证据：`gh release view`、本地 SHA256 比对、`temp/probe_ui_audit.py`、`temp/inno_wizard/06_mode_dialog.png`

## 一、发布核验：通过

| 项 | 实测 |
|---|---|
| Release | `v3.8.4`，`isDraft=false`，`publishedAt=2026-12-09T13:27:30Z` |
| 资产 1 | `YanlinMatrix-Setup-3.8.4.exe` 74,898,226 B，sha256 `acfdd05e…ed72f` —— **与本地一致** |
| 资产 2 | `YanlinMatrix-v3.8.4-win64-portable.zip` 103,869,049 B，sha256 `2c87b403…979d` —— **与本地一致** |
| iss 改动 | `git diff` 确认仅一行：`PrivilegesRequired=lowest` → `admin`，`PrivilegesRequiredOverridesAllowed=dialog` 未动 |
| IExpress | 未发布，仅本地留 `…-iexpress.exe`（元数据继承 IE 11，符合"不发"的处置） |

## 二、模式页高亮项：WorkBuddy 的登记属实

**我实机截图**（`temp/inno_wizard/06_mode_dialog.png`）：
对话框标题「选择安装程序安装模式」，说明「LIN AIGC 自动化客户端 可以为所有用户安装（需要管理员权限），或仅为您安装。」，
**第一条是「为所有用户安装(A)（推荐）」并处于选中态**，第二条是「仅为我安装(M)」。

机制说明：Inno 的"推荐"标记由 `PrivilegesRequired` 决定——设为 `admin` 时推荐 all-users；设为 `lowest` 时该对话框直接不出现。
所以**"保留选择框"与"推荐 per-user"在 Inno 里不可兼得**。Concat 那个"仅为我安装(建议选项)"是它自己的引导文案，不是 Inno 默认行为。

取舍：
- **保留现状（admin + dialog）**：有选择框，默认 all-users；点"仅为我安装"全程不弹 UAC；非管理员账户选 all-users 会被 UAC 拦。
- **改回 lowest**：无选择框，永远装 `%LOCALAPPDATA%\Programs\YanlinMatrix`，零 UAC，最省事，但用户不能选 all-users。

建议：**保留现状**，在 release notes 里写明"普通用户请选『仅为我安装』"。

## 三、UI 异常抽检：未发现裁切，越界项均为滚动区内容

`temp/probe_ui_audit.py` 在 1000×680 与 1400×900 两档、8 个页面扫描：

| 指标 | 结果 |
|---|---|
| 文字裁切（label 内容超宽且未换行） | **0 处**（两档都是 0） |
| 控件越界 | 有计数，但逐条看均为 `QScrollArea` 内容（如 `taskMonitorBar 798×62 @y=441`、`imageGenerationCard 818×861`），属正常滚动内容，不是显示异常 |
| 切页耗时 | 23–151 ms（replica/ecommerce 最快 ~25ms，video 最慢 151ms） |

截图：`temp/uicheck/min_workspace.png`、`temp/uicheck/min_settings.png`（1000×680）。

## 四、流畅度：切页达标，**冷启动偏慢（4.2 s）**

分阶段实测（1400×900，offscreen）：

| 阶段 | 耗时 |
|---|---|
| 导入 `ui.main_window`（含 PyQt5/qfluentwidgets） | 783 ms |
| 读配置 | 4 ms |
| **构造 MainWindow（8 页全量构建）** | **2,596 ms** |
| show + 首帧布局 | 756 ms |
| **冷启动合计** | **4,215 ms** |

结论：动效层（8 组参数化 + `reduced_motion` 降级）是达标的，但**启动不是"优化过"，是"没优化"**：
8 个页面在主窗口构造时全部同步建好，是 2.6 s 的主要来源。优化方向见第六节。

## 五、Win10 / Win11 兼容：代码层通过，Win11 未实机冒烟

- `packaging/app.manifest` 的 `supportedOS` 覆盖到 Windows 10（`8e0f7a12…`）；
- `window_backdrop.py` 的 `DWMWA_SYSTEMBACKDROP_TYPE(38)` 属 Win11 22H2+ API，调用的返回值做了 `== 0` 判定，
  失败即走回退；`main_window.py` 另把 Mica 显式关闭（`setMicaEffectEnabled(False)`）——Win10 不会因缺 API 崩；
- 结论：**Win10 22H2 已实机跑过（本轮安装/启动/卸载）**；**Win11 只有代码级保证，没有实机冒烟**，
  release notes 必须写明这一条，不能宣称"Win11 已验证"。

## 六、下一步（优化包 · 建议下一版做）

1. **冷启动**：8 页改懒加载（`QStackedWidget` 先建首屏，其余首次 `switchTo` 时构建），目标 ≤ 2.0 s；
   导入阶段可把 `model_catalog`/`i18n` 重活挪到后台线程；
2. **模式页文案**：若有权限，在 `[Messages]` 里覆写 override 对话框的提示语，明确"普通用户请选『仅为我安装』"；
3. **Win11 冒烟**：至少跑安装→启动→缩放→断点→玻璃开关五项，再改发布说明；
4. **启动性能回归护栏**：加一个测试断言 `MainWindow` 构造 ≤ 2.5 s（offscreen 基准），防止再退化。
