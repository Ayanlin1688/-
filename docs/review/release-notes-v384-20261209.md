# v3.8.4 发布说明（内测包）· 2026-12-09

> 版本 `3.8.4`（`core/version.py`）｜基线 `0d5c532` / v3.8.3
> 本轮范围：动效手感（M1–M8 参考手法参数）+ 两处收口（R1–R5），不动布局与业务逻辑。

## 一、发布等级：仅内测包（不对外正式发布）

本包 **只作内测分发**，原因见执行令 R3/R4：

- **R3 Win11 冒烟缺失**：真机冒烟 11 项此前仅在 Win10 22H2 跑过，Win11 未验。
  正式发布前必须在 Win11 补做「界面缩放（100/125/150/175%）、断点（1199/1200/1400/1401）、
  玻璃开关（glass=False）」三项。
- **R4 未做代码签名**：`YANLIN_SIGN_COMMAND` 未配置，`packaging/build_release.py`
  会自动跳过签名（日志打印「未配置 YANLIN_SIGN_COMMAND，跳过代码签名」）。
  zip 内 exe 未签名，Windows SmartScreen 可能提示「未知发布者」——内测环境请自行加信任。
  正式发布前须配置签名证书并演练。

## 二、本轮改动

### 2.1 动效（8 组参考手法参数，全部落进 `SHELL_MOTION`）

| 组 | 落点 | 关键参数 |
|---|---|---|
| M1 切页/弹窗 | `pane_stack` / `studio_dialog` / `PageTransition` | 240ms OutCubic，stagger 48ms |
| M2 开关 | 设置页 4 个 SwitchButton | 180ms，弹簧 k380/c25/m1，蓄力 1px，回弹 120ms |
| M3 主按钮 | 「开始生成」/「+ 新建制作」 | 蓄力 120ms / 回弹 180ms，下沉 2px |
| M4 通知 | 保存成功 / 模型同步 InfoBar | 进 240 / 退 180ms，位移 24px，圆角 12→20，停留 2.5s |
| M5 卡片 hover | 统计卡 / 电商结果卡 | 180ms InOutCubic，抬升 2px，阴影 8→16，扫描 320ms |
| M6 进度呼吸 | 模型同步 / 诊断包 / 批量进度条 | 周期 1.6s，单次扫过 2.4s，暂停 ∥ / 错误 ✕ |
| M7 下拉 | 模型选择器 / 设置下拉 | 120ms InOutQuad，选项 stagger 20ms，选中态瞬时 |
| M8 滑尺 | **无落点，仅登记参考参数** | 全仓无 QSlider / 自绘滑杆；界面缩放是 9 档 ComboBox，强行落地会破坏离散语义 |

参数与降级口径详见 `docs/review/motion-evidence-v384-20261209.md`；
体感证据（三帧 + 3 秒录屏）在 `temp/motion_evidence/`（不入库）。

### 2.2 收口项

- **R1**：删除 `submission_dialog.py` 单条 / 批量对话框与外壳标题逐字重复的 SubtitleLabel。
- **R2**：`platform_profiles.py` / `model_options.py` 为数据/绑定层，登记豁免，不改。
- **R5**：断点实测「1400 仍折叠、1401 展开」，`DESIGN_EXTRACT.md` R04 回写为 `>1400`，代码未改。

## 三、reduced_motion=True 行为

位移 / 缩放 / 循环类动画全部 0ms；淡入保留 ≤120ms；通知圆角直接取终点、扫光静止但可见。
断言见 `tests/test_motion_tokens.py::MotionReducedTests`。

## 四、红线核对

- 无 vendor JS、无新增依赖（`pyproject.toml` / `requirements.txt` 无改动）、无新增颜色字面量。
- 覆盖层一律 `WA_TransparentForMouseEvents`，动效不遮挡点击。
- `grep -rn "\.js" ui/` 无新增命中。

## 五、内测包产物

| 产物 | 大小 | SHA256 |
|---|---|---|
| `packaging/dist/YanlinMatrix-Setup-3.8.4.exe`（IExpress 自解压安装器） | 103,461,888 B（98.67 MiB） | `becfc7f482f16df1576d3e8186ae73b752ca9872054538c129ade8cf16fdd809` |
| `packaging/dist/YanlinMatrix-v3.8.4-win64-portable.zip`（免安装便携包） | 103,869,049 B（99.06 MiB） | `2c87b40388eb309f417c25161c87a72ee622ffb20be553257597fbdc2307979d` |

校验：`certutil -hashfile <文件> SHA256` 应与上表一致。
两个产物与 `update-manifest.json` 均在 `.gitignore`，不入库。

**两种使用方式**：
- **安装器**：双击 Setup → 解压 → 自动装到 `%LOCALAPPDATA%\Programs\YanlinMatrix`（免 UAC），开始菜单/卸载项齐备，支持覆盖升级；
- **便携**：解压 zip 到任意目录（含 U 盘），在目录放 `portable.flag` 后用 `YanlinMatrix-portable.cmd` 启动，配置写入同目录 `data\`，不污染 `%APPDATA%`。

**未签名**：`YANLIN_SIGN_COMMAND` 未配置，Setup exe / zip 内 exe 均未签名，Windows SmartScreen 会提示「未知发布者」——内测请自行加信任，正式发布前须配置签名证书。
**Win11 待补**：真机冒烟（界面缩放 / 断点 / 玻璃三项）尚未在 Win11 验证。
**卸载保留数据**：卸载默认保留 `%APPDATA%\Yanlin`（用户配置与历史记录）；选「否」并二次确认才删除。

## 六、正式发布前待办

1. Win11 真机补测 R3 三项（缩放 / 断点 / 玻璃）。
2. 配置 `YANLIN_SIGN_COMMAND` 并对 exe / zip / 安装器签名（R4）。
3. 完成发布检查单 `docs/release-checklist.md` 的 B/C/D/E 组未勾项。
