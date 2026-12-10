# v3.8.10 发布说明 · 2026-12-10

> 版本 `3.8.10`（`core/version.py`）｜基线 `main @ 18c04d6`（v3.8.9 已发布，双资产已核验）
> 本轮范围（D1/D2/D4）：关于对话框首帧白屏 + 系统 DPI 恒显 100% + 设置横向标签条末项裁切。只改 UI 表现层，不动架构/数据逻辑/配置读写/安装器四页与 AppId，不改断点数值（逻辑 1200 正确）。

## 一、本轮改动

| 项 | 前 | 后 |
|---|---|---|
| D1 关于对话框首开白屏 | 无框 + `WA_TranslucentBackground` 首帧未合成；库 opacity 0 起点首帧全白 | show 前 `ensurePolished()`；`_AboutDialog.showEvent` opacity effect 先归 1；show 后 `QTimer.singleShot(0, update+repaint)` 强制首帧 |
| D2 系统 DPI 恒显 100% | `logicalDotsPerInch()`（Qt5 高 DPI 恒 96）作显示源 | `system_dpi()`：`GetDpiForWindow(hwnd)` → `physicalDotsPerInch()` → `logicalDotsPerInch()` 依次回退；定稿文案「当前总比例 150%（系统 DPI 144 · 150% × 自动补偿 100%）」，自动补偿取现有 auto 公式原样输出（122%/109%/100% 不强制 100%），副标题加说明 |
| D4 横向标签条末项裁切 | rail Expanding + 按钮 Elide，末项「定时执行」被裁；点击被遮部分无响应 | 按钮 Fixed 不 Elide 完整绘制；rail `minimumWidth=ΣsizeHint+spacing+margins` 撑出横向滚动范围，末项可达且可见部分可点击命中对应页 |

## 二、验收数字

- **D1**：连续开关「关于」5 次，每次 `grab()` 像素方差 2461.76 > 500，5/5 PASS；代码契约断言 opacity 归 1 + QTimer 强制 repaint。
- **D2**：mock 96/120/144/168 四档，系统 DPI 数值与 Win32 API 注入值一致；显示总比例=系统倍率×自动补偿，误差 ≤0.5%；自动补偿原样显示（122%/109%/100% 不被改成 100%）。副标题含 D7 说明。
- **D4**：100% 缩放 1200×800 / 1400×900 / 1500×1020 三尺寸，9 个标签全部可达、无文字裁切（`width == sizeHint`，不 Elide）；1200×800 下点击末项「定时执行」可见部分命中对应页（`checked_key=定时执行`、`itemChecked` 携带末项 key）。
- D1/D2/D4 断言合计 11 passed / 40 subtests；G3（动效+F12+D1/D2/D4）58 passed。
- **D7（本轮不改 auto 策略）**：现有公式 122%/109%/100%/100% 原样保留；策略统一（≥125% 固定 100%）立为 v4.x 独立任务，届时公式+断言+真机复验一起改。本轮仅在设置页副标题写明自动补偿口径，杜绝 109% 无法理解。
- 前后截图：`temp/f3810_evidence/{before,after}/`（不入库）。

## 三、全量测试

- `QT_QPA_PLATFORM=offscreen py -3.12 -X utf8 -m pytest tests -q`：**18 failed / 2304 passed / 1 skipped / 5584 subtests passed**（3810.99s，约 63.5 分钟）。
- 18 条失败全部 ⊆ 14 条白名单 + 已记录 flaky，逐条定性无白名单外真回归；`test_startup_perf` 未进入失败列表（通过）。
- 本领域仅为 D1/D2/D4 表现层修复，未触及白名单/flaky 用例所属模块；失败均为长跑负载/顺序抖动与历史遗留基线项。

## 四、产物

> 均为未签名构建；SHA256 已与 `packaging/dist/update-manifest.json` 交叉核对一致。

| 资产 | 大小（字节） | SHA256 |
|---|---|---|
| `YanlinMatrix-Setup-3.8.10.exe` | 75,045,206 | `2e32034c48c6b6a9f38bf629d0fec83fb1c2e4214fc68f14526fde3c54aea47b` |
| `YanlinMatrix-v3.8.10-win64-portable.zip` | 104,018,153 | `bbaf5777623a7b22ebe0cc461c736bc46fde55cdcd1783d0c7485fb5e4b4b239` |

- 安装器：Inno Setup 编译 46.891s，**四页不变、AppId 不变**；G6 校验 installer.iss 与 HEAD 零差异。
- G7 产物存在性：两资产均 >50MB，PASS。
- 本地校验：本机执行 `certutil -hashfile <文件> SHA256`，与上表比对；便携 zip 的 SHA256 与 `update-manifest.json` 完全吻合。
- G5 click_sweep：138 控件 / FAIL 0 / 异常 0 / Qt 致命 0 / P50 15.17ms / P95 47.60ms / max 247.37ms（≤400，豁免外 0）/ **PASS**。
- Release URL：`https://github.com/Ayanlin1688/-/releases/tag/v3.8.10`（双资产已上传，远端 digest 与本地 SHA256 逐位一致）。

## 五、发布声明

- **未签名**：本版本未做代码签名，Windows SmartScreen 提示「未知发布者」属正常现象。校验方式：对照上表 SHA256，本机执行 `certutil -hashfile <文件> SHA256` 比对；若文件被标记来自网络，可在属性勾选「解除锁定」后运行。未发布自签版本（对外无收益、易被误判）。未来如需消除提示，申请 OV/EV 代码签名证书或 Azure Trusted Signing，配置 `YANLIN_SIGN_COMMAND`（signtool + 时间戳）重编即可，不改代码。
- **Win11 待补**：真机冒烟（安装/启动/四档缩放/断点 1199/1200/1400/1401/玻璃开关）尚未验证；已有 Win11 第二轮复验记录（12 项 PASS）与执行手册，但本机会话无管理员权限、VM 方案受阻，不宣称已支持 Win11 全部能力，玻璃效果虚拟 GPU 不可复现。
- 卸载保留数据：卸载不删除 `%APPDATA%\Yanlin`。
- 红线遵守：未改配置读写/安装器 AppId/四页行为/断点数值；未用删控件/缩字号/隐藏内容/改测试口径过检查；提交走 sync_github.py。
