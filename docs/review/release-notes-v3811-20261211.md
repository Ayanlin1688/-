# v3.8.11 发布说明 · 2026-12-11

> 版本 `3.8.11`（`core/version.py`）｜基线 `main @ 2893710`（v3.8.10 已发布，双资产已核验）
> 本轮范围：按 10 张实机截图整理的 **21 项全面视觉返工（A1–I5）**；只改 UI 表现层与共用视觉件，不动架构/数据逻辑/配置读写/安装器四页与 AppId，不改断点数值与 auto 缩放公式。

## 一、本轮改动（21 项）

| 组 | 项 | 前 → 后 |
|---|---|---|
| 复刻编辑器 | A1 | 素材两框不等高/错位 → 同顶边同高 DROPZONE_H + 表头，同步说明入 footer |
| | A2 | 上传按钮重复 → 每入口唯一，「导入」按列计 |
| | A3 | URL 行挤压裁切 → 独立行、左右对齐、宽 72 按钮固定 |
| | A4 | 模型下拉仅 40px → 160/140 最小宽、防压缩、长 id elide+tooltip |
| | A5 | 标题与说明基线不齐 → 同行 AlignBaseline |
| 复刻项目列表 | B1 | 选中态按钮消失 → 浅底+描边，按钮集合/rect/opacity 不变 |
| 反推历史 | C1 | 无清空入口 → 清空记录按钮 + 二次确认 + 空态 |
| 电商任务列表 | D1 | 全选/删除只在底部 → 顶底同模型同帧同步 |
| | D2 | 选中整行高饱和蓝 → 浅底 + 2px 左条，按钮不变 |
| 电商结果区 | E1 | overlay 压图 → 24×24 alpha 0.55/hover 1.0，命中隔离 |
| | E2 | 全选与自适应挤一行 → 拆两行不删控件 |
| | E3 | 完成栏标题/按钮挤压 → 标题 elide+tooltip、按钮右对齐间隙 ≥12、4 按钮全留 |
| 任务历史 | F1 | 徽章与文字重叠 → 列最小宽+任务名 Stretch、自绘徽章不相交 |
| | F2 | 基线不齐 → 行高 38→40、AlignVCenter、状态胶囊二次居中修复 |
| 设置页 | G1 | 重复应用名 → 去重复，保留「设置中心」 |
| | G2 | 栅格错位 → margins=CONTENT_INSET、基线统一 |
| 任务策略 | H1 | 焦点环残留 → FocusSourceFilter 键盘/鼠标判定 + QSS 同步 |
| | H2 | 行控件未对齐 → ROW_H=56、AlignVCenter |
| 全局 | I1–I5 | 五类对称清单（留白/徽章相交/下拉宽/文本溢出/选中按钮数）全 0 |

## 二、验收数字

- **五类对称清单**：0 条（`scripts/ui_symmetry_check.py`，offscreen/1449×876/8 页）。
- **v3.8.11 定向测试**：`test_v3811_ui_visual/settings/history/ecommerce/replica` 五套合计 43 passed / 25+ subtests，合并无顺序依赖。
- **G3 门禁**：10 文件合并 101 passed / 65 subtests。
- **前后截图**：`temp/f3811_evidence/{before,after}/` 各 12 张，实测 1449×876，含复刻编辑器明暗。
- 过期断言按 F2 新口径同步：`test_global_responsive_layout.py` / `test_p1_lists_and_empty.py` 的 `px(38)` → `px(HISTORY_ROW_HEIGHT)`（=40 基准），复验 33 passed / 2117+ subtests，与冻结基线一致。
- 3 处真实回归修复：反推空态 caption 补齐、历史行高断言同步、复刻参数栏 1px 漂移（host 统一固定高 + p1 测试字体泄漏修复）。

## 三、全量测试

- `QT_QPA_PLATFORM=offscreen py -3.12 -X utf8 -m pytest tests -q`：**21 failed / 2344 passed / 1 skipped / 5609 subtests passed**（4215.77s，约 70.3 分钟）。
- 21 条失败全部 ⊆ 14 条白名单 + 已记录 flaky，逐条定性无白名单外真回归；`test_startup_perf` 未进入失败列表（通过）。
- 相对 v3.8.10（18 failed）：本轮 3 处真缺陷已修；4 条相对新增项均为跨文件顺序/时序抖动 flaky（基线通过 + 隔离 4/4 通过），无真回归。

## 四、产物

> 均为未签名构建；便携 zip SHA256 已与 `packaging/dist/update-manifest.json` 交叉核对一致。

| 资产 | 大小（字节） | SHA256 |
|---|---|---|
| `YanlinMatrix-Setup-3.8.11.exe` | 75,079,169 | `148f74608d73bebeceaecb5adf34db745a4d4b7cfd585489232cf690fdec21c8` |
| `YanlinMatrix-v3.8.11-win64-portable.zip` | 104,064,547 | `b3ced39d5ddbcec417e52a9256704f91fcb360dd879fa8a8200faf197a80aaff` |

- 安装器：Inno Setup 编译 55.094s，**四页不变、AppId 不变**；G6 校验 installer.iss 与 HEAD 零差异。
- G7 产物存在性：两资产均 >50MB，PASS。
- G5 click_sweep：139 控件 / FAIL 0 / 异常 0 / Qt 致命 0 / P50 17.25ms / P95 54.36ms / max 253.61ms（≤400，豁免外 0）/ **PASS**。
- Release URL：`https://github.com/Ayanlin1688/-/releases/tag/v3.8.11`（双资产上传，远端 digest 与本地 SHA256 逐位一致）。

## 五、发布声明

- **未签名**：本版本未做代码签名，Windows SmartScreen 提示「未知发布者」属正常现象。校验方式：对照上表 SHA256，本机执行 `certutil -hashfile <文件> SHA256` 比对；若文件被标记来自网络，可在属性勾选「解除锁定」后运行。未发布自签版本（对外无收益、易被误判）。未来如需消除提示，申请 OV/EV 代码签名证书或 Azure Trusted Signing，配置 `YANLIN_SIGN_COMMAND` 重编即可，不改代码。
- **Win11 待补**：真机冒烟（安装/启动/四档缩放/断点 1199/1200/1400/1401/玻璃开关）尚未验证；本机会话无管理员权限、VM 方案受阻，不宣称已支持 Win11 全部能力，玻璃效果虚拟 GPU 不可复现。
- 卸载保留数据：卸载不删除 `%APPDATA%\Yanlin`。
- 红线遵守：未改断点/auto 缩放公式/`test_interface_scaling.py` 15 条断言/AppId/四页；未用删控件/缩字号/隐藏内容过检查；提交走 sync_github.py。
