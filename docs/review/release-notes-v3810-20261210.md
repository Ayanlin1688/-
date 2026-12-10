# v3.8.10 发布说明 · 2026-12-10

> 版本 `3.8.10`（`core/version.py`）｜基线 `main @ 18c04d6`（v3.8.9 已发布，双资产已核验）
> 本轮范围（D1/D2/D4）：关于对话框首帧白屏 + 系统 DPI 恒显 100% + 设置横向标签条末项裁切。只改 UI 表现层，不动架构/数据逻辑/配置读写/安装器四页与 AppId，不改断点数值（逻辑 1200 正确）。

## 一、本轮改动

| 项 | 前 | 后 |
|---|---|---|
| D1 关于对话框首开白屏 | 无框 + `WA_TranslucentBackground` 首帧未合成；库 opacity 0 起点首帧全白 | show 前 `ensurePolished()`；`_AboutDialog.showEvent` opacity effect 先归 1；show 后 `QTimer.singleShot(0, update+repaint)` 强制首帧 |
| D2 系统 DPI 恒显 100% | `logicalDotsPerInch()`（Qt5 高 DPI 恒 96）作显示源 | `system_dpi()`：`GetDpiForWindow(hwnd)` → `physicalDotsPerInch()` → `logicalDotsPerInch()` 依次回退；文案「系统 DPI 144（150%）× 界面缩放 100% = 总比例 150%」 |
| D4 横向标签条末项裁切 | rail Expanding + 按钮 Elide，末项「定时执行」被裁 | 按钮 Fixed 不 Elide 完整绘制；rail `minimumWidth=ΣsizeHint+spacing+margins` 撑出横向滚动范围，末项可达 |

## 二、验收数字

- **D1**：连续开关「关于」5 次，每次 `grab()` 像素方差 2461.76 > 500，5/5 PASS；代码契约断言 opacity 归 1 + QTimer 强制 repaint。
- **D2**：mock 96/120/144/168 四档，显示「系统 DPI 96（100%）/ 120（125%）/ 144（150%）/ 168（175%）」，数值与百分比误差 0。
- **D4**：100% 缩放 1200×800 / 1400×900 / 1500×1020 三尺寸，9 个标签全部可达、无文字裁切（`width == sizeHint`，不 Elide），末项滚到底完整可见。
- D1/D2/D4 断言合计 10 passed / 40 subtests；G3（动效+F12+D1/D2/D4）57 passed。
- 前后截图：`temp/f3810_evidence/{before,after}/`（不入库）。

## 三、全量测试

（G4 结果待回填：失败数、白名单/flaky 归类、`test_startup_perf`。）

## 四、产物

（打包与 release 后回填 Setup + 便携 zip 的 SHA256 与 Release URL、click_sweep 数字。）

## 五、发布声明

- **未签名**：本版本未做代码签名，Windows SmartScreen 提示「未知发布者」属正常现象。校验方式：对照上表 SHA256，本机执行 `certutil -hashfile <文件> SHA256` 比对；若文件被标记来自网络，可在属性勾选「解除锁定」后运行。未发布自签版本（对外无收益、易被误判）。未来如需消除提示，申请 OV/EV 代码签名证书或 Azure Trusted Signing，配置 `YANLIN_SIGN_COMMAND`（signtool + 时间戳）重编即可，不改代码。
- **Win11 待补**：真机冒烟（安装/启动/四档缩放/断点 1199/1200/1400/1401/玻璃开关）尚未验证；已有 Win11 第二轮复验记录（12 项 PASS）与执行手册，但本机会话无管理员权限、VM 方案受阻，不宣称已支持 Win11 全部能力，玻璃效果虚拟 GPU 不可复现。
- 卸载保留数据：卸载不删除 `%APPDATA%\Yanlin`。
- 红线遵守：未改配置读写/安装器 AppId/四页行为/断点数值；未用删控件/缩字号/隐藏内容/改测试口径过检查；提交走 sync_github.py。
