# v3.8.9 发布说明 · 2026-12-10

> 版本 `3.8.9`（`core/version.py`）｜基线 `main @ 744b025`（v3.8.8 已发布，双资产已核验）
> 本轮范围（F10–F12）：字符图标全换矢量 + 组标题字号回正 + 三道新门禁。只改 UI 表现层，不动数据逻辑、配置读写、安装器四页与 AppId。

## 一、本轮改动

| 项 | 前 | 后 | commit |
|---|---|---|---|
| F10 上传区图标 | `QLabel('⬆')`，部分字体渲染成彩色 emoji/蓝色方块 | `VectorGlyph(FIF.UP,18,text2)` 矢量箭头，随主题取色 | `f087561` |
| F10 模型标题 | `tr('🐱 模型')`，渲染空方框、retranslate 又丢 emoji | `tr('模型')` + 前置 `FIF.ROBOT` 18px 矢量图标，retranslate 只写纯文案 | `f087561` |
| F10 作品预览 | `tr('📄 作品预览')` 同类 emoji | `tr('作品预览')` + 前置 `FIF.VIDEO` 18px 矢量图标 | `f087561` |
| F10 标题栏菜单 | `setText('☰')` 字符图标，字形随字体变化 | `FIF.MENU` 矢量图标 16px、热区 32、palette text2 取色 | `f087561` |
| F11 组标题字号 | 复用 `overline` 11px（中文偏小） | 独立 `group_header:(12,20)`、字重 600 | `f087561` |
| F12 三道门禁 | — | glyph 字面量清零 / QLabel 四档不溢出 / 图标非空且深浅取色不同 | `03c420b` |

新增共享组件 `ui/components/vector_glyph.py`：所有矢量图标走 FluentIcon 路径 + materials 语义色，随主题回调刷新，杜绝硬编码白/黑。

## 二、验收数字

- 四处图标放大截图 + 四档（1024/1338/1440/1920）全页截图 24 张：`temp/f389_evidence/`（不入库）。上传箭头/机器人/VIDEO/汉堡菜单均为清晰矢量，非 emoji 方块。
- F12-1：AST 扫描 ui/ 用户可见字符串，emoji/字符图标 glyph 0 命中（白名单 ✓∥✕ + 已登记形状编码按位置锁定不扩散）。
- F12-2：四档所有可见 QLabel 渲染宽 ≤ 可用宽（wordWrap 折行 / 单行 elide 口径）。
- F12-3：图标控件 pixmap/icon 非空；矢量图标浅 `#475569` / 深 `#B8C0D4` 取色不同。
- F11：`group_header=(12,20)`，组标题字重 600，中文 11px overline 不再用于组标题。
- 三道门禁 6 passed；动效层 + F12 合计 47 passed。

## 三、全量测试

`QT_QPA_PLATFORM=offscreen py -3.12 -X utf8 -m pytest tests -q` →
**21 failed / 2290 passed / 1 skipped / 5544 subtests passed**（日志 `temp/f389_fullpytest.log`）。

21 条失败逐条对照基线 `bb843e1` detached worktree 复跑定性：14 条为 G4 白名单、5 条已登记 flaky、2 条本轮新增 flaky（`history_cleanup_ui::test_full_pending_pool...` 隔离 PASS、`visual_motion::test_crossfade...` 基线同像素失败），均已登记入 `release-gate-checklist.md`——**无白名单外真回归**。`test_startup_perf` 通过。G4 判定通过。

## 四、产物

| 资产 | 文件 | 大小 | SHA256 |
|---|---|---|---|
| Inno Setup 安装器 | `YanlinMatrix-Setup-3.8.9.exe` | 72 MB | `7acfe009b1e07ef639923831fec9a68409bf1af5b6bd185da1bfe495be6bfd58` |
| 便携 zip | `YanlinMatrix-v3.8.9-win64-portable.zip` | 100 MB | `1ec9360add405bb78a15a4dccdb0f5767f88cb2033b3acfeac830c754c4e0ff6` |

Release URL：`https://github.com/Ayanlin1688/-/releases/tag/v3.8.9`（双资产已上传，digest 与本地 SHA256 一致）。

G5 全键位巡检：138 控件 / FAIL 0 / 异常 0 / Qt 致命 0 / P50 14.01ms / P95 47.37ms（≤120）/ max 210.67ms（≤400，豁免外 0）/ 验收 **PASS**。G4 全量 21 failed 全部 ⊆ 14 白名单 + 7 flaky（含本轮新增 2 条），无白名单外真回归。

## 五、发布声明

- 未签名：Windows SmartScreen 会提示「未知发布者」，请自行加信任；哈希见上表可校验。
- Win11 待补：真机冒烟（界面缩放/断点/玻璃三项）正式发布前待验证。
- 卸载保留数据：卸载不删除 `%APPDATA%\Yanlin`。
- 红线遵守：未改配置读写/安装器 AppId/四页行为；未用删控件/缩字号/隐藏内容过检查；提交走 sync_github.py。
