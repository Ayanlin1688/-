# v3.8.5 发布说明 · 2026-12-09

> 版本 `3.8.5`（`core/version.py`）｜基线 `main @ 1bf8089` / v3.8.4
> 本轮范围（最终令 R1–R9）：小屏响应式 + 首帧叠影清零 + 品牌/箭头重绘 + 排版文案清理 + 冷启动 + 体检 + 发版。

## 一、本轮改动

| 项 | 前 | 后 | commit |
|---|---|---|---|
| 冷启动 | 4215ms（构造 2596ms） | 空闲中位 1618ms（构造 630ms），≤2000ms | `6345c48`(P1) |
| R1 内容栅格 | 1920 铺满 1600 宽 | 四档封顶 1120 居中、正文限宽、窄屏预览 16:9 不消失 | `dd5302f` |
| R2 品牌/箭头 | 字符 '‹'/'›'、app.ico | 16×16 矢量 chevron、logo 与窗口图标统一 app-512 2×DPR | `7f9507f` |
| R3 首帧叠影 | 双快照交叉淡变、同帧两页残影 | flush→setIndex→≤120ms 单页淡入，0/72 叠影帧 | `c08d90f` |
| R4 排版溢出 | 复刻页 3 处文字裁切 | QFontMetrics 自适应，0 溢出 | `241ebc8` |
| R5 开关文案 | On 与 关 并存 | 统一取值点，中文无 On/Off、英文无 开/关 | `f3f6a70` |
| R6 容器层级 | 设置页白卡套白卡 | 透明化子导航，层级 ≤2 | `f3f6a70` |
| R8 体检脚本 | — | `scripts/ui_health_check.py`，八项一条命令输出 | `fb66b91` |

## 二、验收数字（R8 体检，八项全 PASS）

- 文字溢出 0；语言混排 0（中/英双向）；可见白卡最大层级 1（≤2）。
- 四档内容列居中：1024 实际 874 / 1280 1120 / 1440 1114 / 1920 1120，均 ≤1120。
- 首帧 33 张截图（11 视图×3 帧）；叠影 0/72（6 场景×12 帧）。
- 无 hover/press 三态按钮 0；切页 switch_mean 29.54ms / max 51.22ms。
- 冷启动合计 1876ms（体检环境）；机器空闲串行中位 1618ms。

## 三、全量测试

`pytest tests -q` 复跑：**17 failed / 2272 passed / 5506 subtests**。失败集合 ⊆ 14 条既有白名单 + 3 条已记录 flaky（history_cleanup active_ledger、settings_card_layout heading、video_creation duration fill）+ 1 条新增 flaky（`test_startup_perf` 构造预算，长跑抖动；单跑 4 passed、空闲构造 630ms ≪ 1200ms 预算，附举证）。无白名单外真失败，无代码回归。详见 `docs/review/verdict-v385-20261209.md`。

## 四、红线核对

- 未改配置读写、证书、安装器 AppId 与四页行为（`installer.iss` 仅随 `/DAppVersion=3.8.5` 改版本号）。
- 未用隐藏区块/缩字号/删文案过检查；窄屏预览保持 16:9 且不消失。
- 懒加载无切页错位/空白/重复构建；测试断言更新均保持或增强检查强度（chevron spy、AST 透明锁、像素基线）。
- 不 force push、不改 origin。

## 五、产物

| 产物 | 大小 | SHA256 | 形态 |
|---|---|---|---|
| `packaging/dist/YanlinMatrix-Setup-3.8.5.exe` | 74,920,583 B（71.43 MiB） | `fe5ced07d4f8b38552779d366788a1d25b31667a168e7eb648cc902ceb0a75c2` | 主发布：Inno Setup 向导安装（许可/模式/路径/完成四页，简体中文 + EULA） |
| `packaging/dist/YanlinMatrix-v3.8.5-win64-portable.zip` | 103,894,289 B（99.06 MiB） | `31b5425939a8b2c072ae21b378ec08f7a7d327cc5da67991ca5c6cfb75d24cd9` | 免安装便携包 |

> Inno 产物名由 `OutputBaseFilename=YanlinMatrix-Setup-{#AppVersion}` 拼出，版本号经 `/DAppVersion=3.8.5` 注入。
> IExpress 备选资产（`YanlinMatrix-Setup-3.8.4-iexpress.exe`）本轮**不随 release 发布**：其自解压壳继承 IE 版本资源，易被安全软件误判。

校验：`certutil -hashfile <文件> SHA256` 应与上表一致。两个产物与 `update-manifest.json` 均在 `.gitignore`，不入库。便携包 SHA256 与 `update-manifest.json` 完全吻合（交叉验证通过）。

## 六、声明

- **未签名**：`YANLIN_SIGN_COMMAND` 未配置，Setup exe 与 zip 内 exe 均未签名，Windows SmartScreen 会提示「未知发布者」——请自行加信任，正式发布前须配置签名证书。
- **Win11 待补**：真机冒烟（界面缩放 / 断点 / 玻璃三项）尚未在 Win11 验证。
- **卸载保留数据**：卸载默认保留 `%APPDATA%\Yanlin`（用户配置与历史记录）。
- **IExpress 备选资产不随 release 发布**：其自解压壳继承 IE 版本资源（属性页显示 Internet Explorer），易被安全软件误判；主发布为 Inno Setup 向导安装器。
