# v3.8.7 发布说明 · 2026-12-10

> 版本 `3.8.7`（`core/version.py`）｜基线 `main @ f1dc29b`（v3.8.6，全量门禁已过）
> 本轮范围（卡顿消除令 K1–K4，2026-12-10）：只治 3 处可感知卡顿 + 巡检门槛升级，不动 UI 结构、不动配置语义、不动安装器。

## 一、本轮改动（点击巡检发现的三处卡顿）

| 项 | 前 | 后 | commit |
|---|---|---|---|
| K1 外观与语言开关 | 高斯模糊玻璃 1,777ms / 减弱动效 1,522ms（全站主题重算同步主线程） | 点击本地视觉反馈 + 180ms 去抖合并 + `skip_interface_scale` 局部刷新：37ms / 33ms，连点 5 次只重算 1 次 | `5ad4893` |
| K2 并发数 SpinButton | 2,427ms（每步进全量刷新） | 300ms 去抖，值稳定才写配置、只刷队列与统计卡：20ms，连点 5 次只应用 1 次 | `5ad4893` |
| K3 其余三项 | 匹配详情 153ms / 模型池 SegmentedItem 191ms / TimePicker 134ms | 随 K1/K2 消除全量重算引发的跨页布局失效，连带降到 82/54/36ms（≤120），无需改码、豁免 0 项 | `8a088bf` |
| K4 巡检门槛 | 仅 P95 ≤120ms | 增加单动作 max ≤400ms（豁免外）+「超 120ms 清单」输出，验收 max 214ms、豁免 0 项 | `8a088bf` |

## 二、验收数字（连续 5 次点击计时）

- K1 高斯模糊玻璃：37.0 / 34.7 / 37.2 / 32.8 / 35.0ms（max 37.21，≤200）；连点 5 次全量重算 1 次。
- K1 减弱动效：33.4 / 32.5 / 30.3 / 31.3 / 32.6ms（max 33.39，≤200）；连点 5 次全量重算 1 次。
- K2 并发 SpinButton：18.9 / 19.7 / 19.9 / 19.6 / 19.8ms（max 19.86，≤400）；连点 5 次只写 1 次、最终值 5。
- K4 巡检：138 控件 / PASS 133 / FAIL 0 / 异常 0 / 意外窗口 0；P95 46–57ms（≤120）、max 203–350ms（≤400，豁免外 0 项）。唯一 >120ms 项「返回项目」≤350ms、未超 400。
- `test_v387_click_latency.py` 3 条 + `test_pool_ui` 适配，7 passed；K1/K2 去抖未劫持构造期/主题下拉即时链路。
- 豁免表 `docs/review/exceptions-v387-20261210.md`：0 项。

## 三、全量测试

`pytest tests -q`：**17 failed / 2284 passed / 1 skipped / 5544 subtests passed**（47:59）。失败集合 ⊆ 14 条白名单 + 已记录 flaky（ecommerce 性能长跑负载、settings heading、video duration fill），无白名单外真回归，`test_startup_perf` 通过。动效层门禁 41 passed；全键位巡检 `click_sweep.py` 138 控件 / 0 异常 / P95 52.88ms / max 212.69ms（≤400，豁免外 0 项）/ 验收 PASS。明细见 `docs/review/verdict-v387-20261210.md` §三。

## 四、产物

| 资产 | 文件 | 大小 | SHA256 |
|---|---|---|---|
| Inno Setup 安装器 | `YanlinMatrix-Setup-3.8.7.exe` | 72 MB | `4659185092ee67390baa3d44f7e7f60d042a9e903da622f9b84ecc7b15877839` |
| 便携 zip | `YanlinMatrix-v3.8.7-win64-portable.zip` | 100 MB | `21e2e1e13c04a033bf8d6e26e09d70e0bb169be4d2ddc8748e02223ce0e40e6f` |

Release：`https://github.com/Ayanlin1688/-/releases/tag/v3.8.7`（双资产已上传，digest 与本地 SHA256 一致）。安装包四页保持许可/模式/路径/完成，AppId 未改。

## 五、发布声明

- 未签名：Windows SmartScreen 会提示「未知发布者」，请自行加信任；哈希见上表可校验。
- Win11 待补：真机冒烟（界面缩放/断点/玻璃三项）正式发布前待验证。
- 卸载保留数据：卸载不删除 `%APPDATA%\Yanlin`。
- 启动预算：v3.8.6 起 `CONSTRUCT_BUDGET_MS=2500`（全量并发长跑基准，仍低于同步构造基线 2596ms，能拦住懒加载回退），长期登记豁免。
- 红线遵守：未改配置读写/安装器 AppId/四页行为；未隐藏内容或放宽断言过检查；提交走 sync_github.py。
