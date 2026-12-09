# 合并执行令（唯一版本）· 2026-12-09

> 起草：lead（审核）｜执行：WorkBuddy｜基线：`main @ 8cbfd74`，v3.8.2
> 本令整合：① 主题收敛方案 A ② 最后一轮旧 UI 补漏 ③ V17–V23 收尾 ④ 测试与交付。
> 执行顺序：T1 → T2 → T3 → T4，每步一提交，最后统一打包 v3.8.3。

---

## T1 主题收敛为 3 档（真删 + 迁移）

### T1.1 数据收敛 `ui/palettes.py`
- `THEMES` 只留 `dark`、`light`；删 `midnight/graphite/nebula/abyss/dusk/mist/sand/aurora`（8 套，含 light 家族的 mist/sand/aurora）。
- `THEME_ORDER = ['dark', 'light']`。
- `combo_choices()` 返回 3 项：`['dark','light','auto']` / `['深色','浅色','跟随系统']`。
- `resolve()`：`auto/system` → 按系统明暗；其余未知 id（含已删 8 个）→ `light`。
- 保留 `accent/accent2/accent_rgb` 字段。

### T1.2 强调色改「颜色覆盖」`ui/materials.py` + `settings_page.py`
- 新增 `set_accent_override(rgb|None)`；`accent_rgb()/accent_color()/accent2_color()` 优先返回覆盖值；
  `apply_theme_tokens()` 末尾自动应用（切主题不丢）。
- 设置页四球改绑颜色：`#2563EB 经典蓝`、`#6366F1 靛蓝`、`#A855F7 星云紫`、`#0D9488 青绿`；
  点击写 `appearance.accent`；缺省 = 主题默认；选中态按「当前 accent == 球色」判定。
- 四球只出现在「设置中心」，外观页不放。

### T1.3 配置迁移 `core/config_manager.py`
- 新增 `r13_theme_pair`（仿 r10，幂等）：
  ```
  LEGACY = {'midnight':('dark','#6366F1'), 'nebula':('dark','#A855F7'), 'abyss':('dark','#0D9488'),
            'graphite':('dark','#B8743F'), 'dusk':('dark','#EA580C'),
            'mist':('light','#2F6FED'), 'sand':('light','#B06E2C'), 'aurora':('light','#4A8DFF')}
  ```
  命中 → `appearance.theme=明暗`，`appearance.accent=强调色`（已有 accent 不覆盖）；写 `migrations.r13_theme_pair=True`。

### T1.4 文案与词条清理（本次遗漏，必须做）
- `settings_page.py:2117` 旧 tooltip「9 套主题 + 跟随系统：深色（深空 / 午夜 / 石墨 / 星云 / 深海 / 暮色），浅色（白玉 / 晨雾 / 暖沙）…」
  → 改为「3 档：深色 / 浅色 / 跟随系统，切换立即生效」；
- `core/i18n_catalog.py:672` 同上旧串、`:675-684` 十条主题名词条 → 删除（无引用即删）；
- `core/i18n_extra.py:20`「深海军蓝底，专注夜间创作」保留（描述深色卡，可用）但需与新文案一致；
  `:27`「星云紫」→ 改「紫色强调」（不再绑主题）；
- 门槛：`grep -rn "深空\|午夜\|石墨\|星云\|深海\|暮色\|白玉\|晨雾\|暖沙\|霞光" ui/ core/` 只剩必要的迁移表/说明，界面文案为 0。

### T1.5 两处入口合并
- 「外观与语言」主题下拉 3 项；「设置中心」三卡作快捷入口，二者走同一 `_set_theme` 出口并双向同步；
- 断言：改任一处，另一处显示同步；`appearance.theme` 只有 `auto/light/dark` 三个合法值。

---

## T2 旧 UI 最后一轮补漏（本次新查出的 4 个文件 + 2 处硬编码）

| 文件 | 现状 | 要求 |
|---|---|---|
| `ui/widgets/task_queue_panel.py`（323 行） | **从未改动** | 空态换 `EmptyStateWidget`；行高 38、徽章 20、滚动条 6px；`surface.card` |
| `ui/widgets/log_drawer.py`（162 行） | **从未改动** | 抽屉容器 `surface.card`、标题 12/18、等宽字体、滚动条 6px |
| `ui/components/model_selector.py`（355 行） | **从未改动** | 下拉/按钮 28 高、选中项字重 600、`surface.card.subtle` 弹层 |
| `ui/components/submission_dialog.py`（289 行） | **从未改动** | 改 `surface.floating`（与 U7-a 其余 11 个对话框一致） |
| `ui/components/match_dialog.py:175` | `FIF.PHOTO.icon(Theme.DARK)` 硬编码 | 改 `palette()['text2']` 动态取色（浅色主题下当前会错色） |
| `ui/widgets/workspace_surface.py:216` | 同上 | 同上 |

门槛：`grep -rn "Theme.DARK)" ui/` 为 0。

---

## T3 V 收尾（上一轮遗留）

1. **V17 统计卡深色填充**：`ink(14)` → `surface.card`（dark `#171C25` @92%）；断言 alpha≥200、与背景 ΔL≥4。
2. **V18 空态孤儿行**：说明文本 `setMaximumWidth(px(360))` 或压到 22 字内；「任务队列 0 个任务 产品 0/0」与右侧按钮组基线对齐。
3. **V19 侧栏 `≡` 触发器**：三组统一；`≡` 改 16px + `text3`；tooltip 写「展开『创作中心』分组」。
4. **V22 对话框实拍**：匹配详情 / 平台预览 / 删除历史 / 图片灯箱 × dark+light 共 8 张，附 `glass=False` 时 alpha==255、圆角 16 断言。
5. **V21 豁免登记**：`SwitchButton` 指示器 42×22、`SpinBox` 箭头 10×10 按「宿主热区」豁免；
   写进 `docs/review/` 豁免表，测试断言改判「有效热区 = 宿主矩形」。
6. **V23 标题重复**（按审核建议 a 执行）：chrome 只留品牌 + 全局状态；页面标题只由 `PageHeader` 承担；
   若你不同意再回退为 b，先按 a 落。

---

## T4 测试迁移与交付

### T4.1 测试批量迁移（23 个文件引用 `combo_choices/THEME_ORDER`，不许 skip）
- 重点：`test_theme_consistency.py`(11 处)、`test_u4_u5_fixes.py`(6 处)、`test_surface_fallback.py`(5 处)、
  `test_u2_layout_fixes.py`(8 处)、`test_release_layout_matrix.py`(13 处)；
- 策略：先改 `palettes` + 迁移 → 跑全量 → 按失败清单逐条把"遍历 10 套主题"的循环改成 `['dark','light']`；
- 新增断言：`THEMES.keys()=={'dark','light'}`、`combo_choices()` 长 3、LEGACY 8 条逐条迁移正确、
  `appearance.accent` 覆盖后 `accent_rgb()` 生效、旧 tooltip 文案不再出现。

### T4.2 交付物
- 截图：8 页 × dark/light；设置中心 / 外观与语言各 1 张（dark+light）；四球点选 1 张；
  四个对话框 8 张；64/240 双态各 1 张；
- `grep` 证据：旧主题中文名 0、`Theme.DARK)` 0、`style_controls(` 1；
- 全量 `pytest`：失败集合 ⊆ 14 条白名单且不新增，**附 FAILED 原文**；
- 版本 **3.8.3**，包 `YanlinMatrix-v3.8.3-win64-portable.zip`；
- 提交拆分：`refactor: 主题收敛 3 档（T1）`、`feat: 旧 UI 补漏 4 个组件（T2）`、`fix: V17–V23 收尾（T3）`、`test/docs: 测试迁移与证据（T4）`。

---

## 红线

1. 不许「假删」：`ui/` 里不得再出现旧主题 id 分支（除 `LEGACY` 迁移表）。
2. accent 覆盖必须走 `materials` token 层，不许全局 QSS hack。
3. 不动 `core/` 业务逻辑；`config_manager` 只加迁移段、`i18n_catalog` 只删/改文案。
4. 不许 skip 测试，不许删测试文件；旧断言只能迁移不能丢失覆盖。
5. 提交前 `pytest tests/test_design_tokens.py tests/test_button_audit.py tests/test_theme_consistency.py` 必须全绿。

## 判断项（本包不做，登记）

- `ui/window_backdrop.py`（220 行，DWM 旧窗口层）仍是旧实现：功能可用、外观看不出旧痕。
  若后续要做「窗口层整壳化」（自绘圆角 + bg.aura 一致），单独立项 P2。
