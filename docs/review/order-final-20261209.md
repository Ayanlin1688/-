# 终版执行令（T4 收尾 + T5 清尾 + T6 发布）· 2026-12-09

> 起草：lead（审核）｜执行：WorkBuddy｜基线：`main @ 09d534d`，工作区有 T4 未提交改动
> 本令取代此前所有分散指令；做完这一份即视为整壳重构收口。

## 0. 现状核验（我实测，先给结论）

| 项 | 实测 | 判定 |
|---|---|---|
| 主题数据 | `THEMES=['dark','light']`、`THEME_ORDER` 2 项、`combo_choices()` = 深色/浅色/跟随系统 | ✅ 8 套已真删 |
| 强调色 | `accent_orbs` 键 = `blue/indigo/purple/teal`（颜色绑定）；设置中心显示「经典蓝/靛蓝/**紫色强调**/青绿」 | ✅ |
| 迁移 | `LEGACY_THEME_PAIR` 8 条 + `r13_theme_pair` 幂等迁移已接线；默认配置含 `appearance.accent` | ✅ |
| 旧文案 | 旧 tooltip 已改「3 档：深色 / 浅色 / 跟随系统」；`grep 深空/午夜/…` 仅剩描述句与示例文案（合理） | ✅ |
| 旧主题 UI | `hifidelity.py` 已删；`theme_tile`/`accent_orb` 调用 0 | ✅ |
| T2 补漏 | `task_queue_panel` / `log_drawer` / `model_selector` 已改；**`submission_dialog` 未改**（继承 StudioDialog，需视觉确认） | ⚠️ |
| V17 统计卡 | 四卡 tint 均 `#171c25`（surface.card 填充） | ✅ |
| V18 空态 | 说明两行「…自动扫描 / 并匹配参考图」，无单字孤儿行 | ✅ |
| V19 触发器 | `主工作台` 隐藏、`创作中心`/`系统` 可见（28px） | ⚠️ 需 tooltip 说明理由 |
| V23 标题 | chrome 显示品牌「LIN AIGC 自动化客户端」，页面标题只在 PageHead | ✅（符合 a） |
| UI 覆盖 | `ui/` 总计 37,065 行，未改动 29 文件 / 3,403 行 → **覆盖 90.8%** | 见 T5 |
| 版本 | 工作区 `APP_VERSION='3.8.3'`（未提交） | ⏳ |

## 1. T4 收尾（先做，30 分钟）

1. 提交当前未提交改动：`core/version.py`、`ui/i18n_extra.py`、`tests/test_surface_fallback.py`、
   `tests/test_u2_layout_fixes.py`、`tests/test_u4_u5_fixes.py`、新增 `tests/test_v383_theme_contract.py`；
2. 跑全量 `pytest tests -q`，**附 FAILED 原文**；失败集合 ⊆ 14 条白名单且不新增；
3. 打包 `YanlinMatrix-v3.8.3-win64-portable.zip`；
4. 提交说明：`test: T4 测试迁移与 3.8.3 证据`。

## 2. T5 清尾：仍未改动的 12 个**用户可见**组件

> 依据：`git diff --name-only 85910c2 -- ui/` 反查；剩余 29 个未改文件中 17 个是基础设施，以下 12 个会出现在界面上。

| 文件 | 行数 | 出现的界面 | 要求 |
|---|---|---|---|
| `components/submission_dialog.py` | 289 | 提交/恢复对话框 | 视觉确认已随 `StudioDialog` 拿到 `surface.floating`；若仍是旧自绘，显式改基类调用 |
| `components/platform_multi_select.py` | 246 | 电商页平台多选 | 选项 chip 高 28、选中 2px 主色描边 + ✓、间距 8 |
| `components/ecommerce_step_bar.py` | 173 | 电商单制作步骤条 | 步骤圆 ⌀24、连线 2px、当前步主色 + 文字 600 |
| `widgets/data_source_card.py` | 160 | 工作台「提示词/参考图/保存至」 | `surface.card.subtle`、行高 40、下拉 28 高 |
| `widgets/workspace_directory_bar.py` | 133 | 工作台目录条 | 与页头同基线、按钮 28 高 |
| `widgets/current_task_card.py` | 124 | 工作台「当前任务」 | 高 56、进度条 4px、右侧按钮 28 |
| `components/custom_widgets.py` | 116 | 多处小控件 | 统一 control_skin 入口，去旧 QSS |
| `components/brand_widgets.py` | 94 | 品牌 logo/头像 | logo 24/32 双档、头像 28、hover 提亮 120ms |
| `widgets/status_dot.py` | 55 | 状态点 | ⌀8、`success/warning/error` 语义色、带 2px 外环 |
| `components/model_options.py` | 54 | 模型选项行 | 行高 32、说明 12/18 |
| `components/platform_profiles.py` | 49 | 平台预设 | 与 platform_multi_select 同一 chip 语言 |
| `splash.py` | 46 | 启动闪屏 | 与 `bg.aura` 同色系、logo 48、无旧渐变 |

**不做**（基础设施，登记为不动）：`scaling.py` / `responsive.py` / `i18n_helpers.py` /
`model_catalog_controller.py` / `window_backdrop.py` / `image_async.py` / `history_cleanup.py` / `tokens.py`。

## 3. T6 三项小修 + 发布

1. **触发器说明**：`主工作台` 单项目分组不显示 `≡`，必须在 tooltip 写「本组仅一项」或在分组标题加提示，
   否则三组节奏不齐会被当成缺陷；
2. **`submission_dialog` 视觉确认**：打开一次截图（dark+light），确认圆角 16 + floating；
3. **豁免表落盘**：`SwitchButton` 指示器 42×22、`SpinBox` 箭头 10×10 按「宿主热区」豁免，
   写进 `docs/review/` 并让测试断言改判有效热区；
4. **冒烟**：按 `docs/review/R2_smoke_checklist.md` 11 项在真机跑（Win10 22H2 + Win11、100/125/150/175%、
   明亮/暗、glass=False、reduced_motion=True、中英切换、断点 1199/1200/1399/1400、记忆项）；
5. 全部通过后发 v3.8.3，回报四行（文件 / 测试 / 截图 / commit）。

## 4. 验收门槛（本令最终版）

```bat
:: 主题
python -X utf8 -c "from ui import palettes; assert list(palettes.THEMES)==['dark','light']; assert len(palettes.combo_choices()[0])==3"
:: 旧文案
grep -rn "9 套主题" ui/ core/            :: 必须 0
grep -rn "Theme.DARK)" ui/               :: 必须 0
:: 覆盖
git diff --name-only 85910c2 -- ui/ | wc -l   :: ≥ 45（当前 41）
:: 测试
python -X utf8 -m pytest tests -q        :: 失败 ⊆ 14 条白名单，附 FAILED 原文
```

## 5. 红线

1. 不新增主题、不回退 10 套；`appearance.theme` 只允许 `auto/light/dark`。
2. accent 覆盖走 `materials` token；不许 QSS hack。
3. `core/` 只允许迁移段与 i18n 文案；业务逻辑不动。
4. 不 skip、不删测试；旧断言只能迁移。
5. 每步一提交，提交说明用 `feat:/fix:/refactor:/test:/docs:` 前缀。

## 6. 收口判定

T4 提交 + T5 十二组件完成 + T6 三项 + 冒烟通过 = **整壳重构收口**，可对外发 v3.8.3。
若冒烟未过：只发内测包，问题清单按门号退回。
