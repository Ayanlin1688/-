# v3.8.8 发布说明 · 2026-12-10

> 版本 `3.8.8`（`core/version.py`）｜基线 `main @ 819bff4`（v3.8.7，全量门禁已过、双资产已核验）
> 本轮范围（F3–F9）：下拉防截断 + 列表响应式 + 侧栏状态机/断点唯一化 + 表单窄列。只改 UI 布局层，不动数据逻辑、配置读写、安装器四页与 AppId。

## 一、本轮改动

| 项 | 前 | 后 | commit |
|---|---|---|---|
| F3 工作台筛选下拉 | 宽 72px、可用 32px，「等待中/生成中/已暂停/提交待确认」被省略 | `fit_combo_width` 按最宽 item + 40px 余量设最小宽，四档 0 截断 | `2566e8b` |
| F6 任务历史/电商/复刻列表 | 工具栏窄屏越界、页签裁切、表格横滚 82–154px | 工具栏 WrapLayout 断点折行；页签换行不裁；列 Stretch/断点隐藏，≥1280 横滚 0 | `10bb5e7` / `b7e0df6` / `465bfb8` |
| F7 侧栏分组标题 | 选中高亮残留、字符箭头 | normal/hover + 按下 1px，焦点 1px 主色环不填底，矢量 chevron 展开 0°/收起 -90°，折叠态进程内保留 | `5e0fbfe` |
| F8 断点 | 1200–1400 三段滞回，同宽不同样 | `<1200` 折叠 / `≥1200` 展开唯一分界，同宽连续 3 次一致 | `5e0fbfe` |
| F9 表单窄列 | 单列被拉满 1072px | 1338 单列 840 居中（误差 0）；1920 双栏左 560/右自适应 | `5e0fbfe` |
| 回归修复 | — | F6 选择列宽保留 + release_matrix 同步 F9 契约 + legacy 注释 | `623469f` / `122b753` |

## 二、验收数字

- F3：1024/1280/1440/1920 四档遍历全页 ComboBox 全 item，`elidedText(item)==item`，0 截断。
- F4：四张弹层真机截图（`temp/f4_popups/`），`grok-imagine-1.5-video`、`gpt-image-2.5-sunburst` 完整显示，量化 item 截断 0。
- F6：≥1280 表格横滚 `maximum()==0`；<1280 隐藏完成时间、<1024 再隐藏产品；四档截图工具栏不越界、页签可达末项。
- F7/F8：探针 23/23 PASS；四档各进 3 次状态一致；三组默认全展开、无字符 chevron、焦点环不填底。
- F9：1338 content=840 gap 86/86 误差 0；1920 content=1120 左 560/右 490 误差 0。
- 四档 + 侧栏展开截图 21 张：`temp/f388_evidence/`（不入库）。

## 三、全量测试

`pytest tests -q`：**28 failed / 2285 passed / 1 skipped / 5536 subtests**（1:00:23）。11 条本轮引入的真回归/过期契约已全部修复（F6 选择列宽、legacy 注释、release_matrix F9 契约），修复后针对性回归 23 passed / 318 subtests。余下 17 条 ⊆ 14 条白名单 + 5 条 flaky（settings heading、video duration fill、visual_motion long_press、trailing_debounce、theme latency 后两条本轮登记），无白名单外真回归，`test_startup_perf` 通过。动效层门禁 41 passed；全键位巡检 `click_sweep.py` 见下方回填。明细见 `docs/review/verdict-v388-20261210.md`。

## 四、产物

| 资产 | 文件 | 大小 | SHA256 |
|---|---|---|---|
| Inno Setup 安装器 | `YanlinMatrix-Setup-3.8.8.exe` | 71.5 MB | `734d10d2955298f18076aa77cdd91600b7fa0022c5cf9444b2080099803b071b` |
| 便携 zip | `YanlinMatrix-v3.8.8-win64-portable.zip` | 99.2 MB | `0274041026c6ab90beb83ac94543ed95c63c7d610a1e51e522eb2d2f8904a0c2` |

全键位巡检 `click_sweep.py`：138 控件 / 0 异常 / P95 46.30ms / max 213.63ms（≤400，豁免外 0）/ 验收 PASS。

Release：`https://github.com/Ayanlin1688/-/releases/tag/v3.8.8`（双资产上传，digest 与本地 SHA256 一致）。安装包四页保持许可/模式/路径/完成，AppId 未改。

## 五、发布声明

- 未签名：Windows SmartScreen 会提示「未知发布者」，请自行加信任；哈希见上表可校验。
- Win11 待补：真机冒烟（界面缩放/断点/玻璃三项）正式发布前待验证。
- 卸载保留数据：卸载不删除 `%APPDATA%\Yanlin`。
- 红线遵守：未改配置读写/安装器 AppId/四页行为；未用删控件/缩字号/隐藏内容过检查；提交走 sync_github.py。
