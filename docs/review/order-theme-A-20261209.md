# 执行令：方案 A（主题收敛为 3 档）· 2026-12-09

> 起草：lead（审核）｜执行：WorkBuddy｜基线：`main @ e854c85`，v3.8.2
> 目标：**真删 7 套主题**，`THEMES` 只留 `light / dark`，UI 只有「浅色 / 深色 / 跟随系统」，旧配置自动迁移。

## 0. 依赖面（已查清，按这个改，别漏）

| 依赖 | 位置 | 处理 |
|---|---|---|
| 主题表 | `ui/palettes.py` `THEMES`(10) / `THEME_ORDER` / `combo_choices()` | 收敛为 2 套 + 3 项下拉 |
| **强调色四球（关键）** | `ui/pages/settings_page.py:651-656`：`light/midnight/nebula/abyss` 四个 **主题 id** | 改为**颜色**，新增 accent override 机制（见 §2） |
| 设置中心三卡 | `settings_page.py` `theme_tiles = light/dark/auto` | 保留，作快捷入口，与下拉双向同步 |
| 配置默认/迁移 | `core/config_manager.py:109`（默认 `auto`）、`migrations` 段（r10/r6/r12） | 新增 `r13_theme_pair` 迁移 |
| `resolve()` | `ui/palettes.py` | 旧 id 一律回落 `light`/`dark`，不再保留 10 套 |
| 测试 | `tests/test_u4_u5_fixes.py:156/183/242`、`tests/test_theme_consistency.py`、`tests/test_surface_fallback.py` | 按 §5 迁移 |
| 截图脚本 | `scripts/capture_shell_screens.py` 已只跑 light/dark | 无需改 |

## 1. 主题数据收敛（`ui/palettes.py`）

```python
THEMES = {'dark': {...原样...}, 'light': {...原样...}}       # 删 midnight/graphite/nebula/abyss/dusk/mist/sand/aurora
THEME_ORDER = ['dark', 'light']
SYSTEM_OPTION = ('auto', '跟随系统')
```
- `combo_choices()` 返回 **3 项**：`['dark','light','auto']` / `['深色','浅色','跟随系统']`（与设置中心三卡文案一致）。
- `resolve()`：`auto/system` → 按系统明暗；其余未知 id（含已删的 8 个）→ `light`。
- 保留 `accent/accent2/accent_rgb` 字段，供 accent override 覆盖。

## 2. 强调色改为「颜色覆盖」而非主题 id（`ui/materials.py` + `settings_page.py`）

```python
# ui/materials.py
_ACCENT_OVERRIDE = None
def set_accent_override(rgb):
    """rgb=(r,g,b) 或 None；不为 None 时覆盖当前 THEME 的 accent/accent2/accent_rgb。"""
def accent_rgb(): ...   # 已有，改为优先返回 override
def accent_color(): ... # 同步
```
- `apply_theme_tokens()` 末尾自动应用 override（切主题不丢强调色）。
- 设置页四球改绑颜色（不再绑主题 id）：
  `('accent_blue', '#2563EB', '经典蓝')`、`('accent_indigo', '#6366F1', '靛蓝')`、
  `('accent_violet', '#A855F7', '星云紫')`、`('accent_teal', '#0D9488', '青绿')`；
  点击 → 写 `appearance.accent`（十六进制）；`appearance.accent=None/缺省` = 用主题默认。
- 选中态判据改成「当前 accent 与球色相等」，不再比较主题 id。

## 3. 配置迁移（`core/config_manager.py`，仿 r10 段）

```python
# r13_theme_pair：8 套已删主题 → (明暗, 强调色)
LEGACY = {
  'midnight': ('dark', '#6366F1'), 'nebula': ('dark', '#A855F7'),
  'abyss': ('dark', '#0D9488'),    'graphite': ('dark', '#B8743F'),
  'dusk': ('dark', '#EA580C'),     'mist': ('light', '#2F6FED'),
  'sand': ('light', '#B06E2C'),    'aurora': ('light', '#4A8DFF'),
}
```
- 命中旧 id：`appearance.theme = 明暗`，`appearance.accent = 强调色`（若 accent 已存在则不覆盖）；
- 非旧 id（`auto/light/dark/system`）：不动；
- 写 `migrations['r13_theme_pair']=True`，幂等。

## 4. 两处入口合并（消除不一致）

- 「外观与语言」页：主题下拉保留 **3 项**（深色/浅色/跟随系统），与设置中心三卡**双向同步**（`_set_theme` 统一出口）；
- 「设置中心」三卡：保留为快捷入口，点卡 = 改下拉；两处状态必须一致（断言：切任一处后另一处显示同步）；
- 强调色四球只出现在「设置中心」（外观页不放，避免二次重复）。

## 5. 测试迁移与新增断言

| 文件 | 处理 |
|---|---|
| `tests/test_u4_u5_fixes.py:156/183` | 四球断言从「主题 id」改为「accent 颜色」+ 选中态按颜色判定 |
| `tests/test_u4_u5_fixes.py:242` | `resolve()` 对旧 id（midnight/nebula/abyss/mist）断言回落 `light/dark` |
| `tests/test_theme_consistency.py` | 去掉旧主题 id 循环，只跑 dark/light |
| `tests/test_surface_fallback.py` | 删去 midnight…dusk 分支，只保留 dark/light（tint 分支保留 light） |
| **新增** | `THEMES.keys()=={'dark','light'}`；`combo_choices()` 长度 3；迁移表 8 条逐条断言；`appearance.accent` 覆盖后 `accent_rgb()` 生效 |

## 6. 门槛

```bat
grep -rn "'midnight'\|'graphite'\|'nebula'\|'abyss'\|'dusk'\|'mist'\|'sand'\|'aurora'" ui/ core/ tests/
:: 只允许出现在 config_manager 的 LEGACY 表 + 对应测试用例里，其余为 0
python -X utf8 -m pytest tests -q
:: 失败集合 ⊆ 14 条白名单且不新增；附 FAILED 原文
```

## 7. 交付

- 重拍：8 页 × dark/light；设置中心、外观与语言各 1 张（dark+light）；
- 强调色四球点选后截图 1 张（证明 accent 生效）；旧配置迁移用例 1 张（README 或测试日志）；
- 版本 3.8.3，包 `YanlinMatrix-v3.8.3-win64-portable.zip`；
- 提交说明：`refactor: 主题收敛为 3 档（删 7 套皮肤 + accent 覆盖机制 + r13 迁移）`。

## 8. 红线

- 不动 `core/` 之外的文件里与主题无关的逻辑；`config_manager` 只加迁移段。
- 不允许「假删」：`ui/` 里不得再出现旧主题 id 的残留分支（除 LEGACY 表）。
- 不许把 accent 覆盖做成全局 QSS hack；必须走 `materials` token 层。
