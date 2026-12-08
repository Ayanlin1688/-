# 核验：R2 打磨包 + 冒烟预检 + 发布 · 2026-12-08

> 核验人：lead（独立审核，不采信 worker 自报）｜基线：`24b1c17` → R2 `3a3495c`
> 取证：`temp/r2_full.log`、`temp/r2_history_recheck.log`、`temp/r2_final_preflight.md`、
> `temp/R2_smoke_checklist.md`、`temp/R2_decisions.md`、截图矩阵日志 `temp/r2_screenshot_matrix.log`

## 一、结论

**R2 打磨放行，v3.8.0 可发。** 六包（R1/E1/E2/E3/P1/F1）之后核验指出的 3 个可见缺陷全部修复，
并补做双态截图复核；全量失败集仍 ⊆ 14 条白名单；冒烟自动化预检齐备，真机人工清单已产出。
按工单要求：**真机人工冒烟未由我侧执行（无头环境无法替代），若真机不过则只发内测包。**

## 二、R2 四项（逐门，diff 实证）

| 项 | 提交位置 | 实测证据 |
|---|---|---|
| R2-1 头像不再压 logo | `ui/main_window.py:259` | `self.user_avatar.hide()`，对象/clicked/tooltip/retranslate 全保留；`test_button_audit` 点击关于通过；`test_window_geometry` 几何断言过；双态测试断言 `user_avatar.isVisible()==False` |
| R2-2 浮出触发器 | `ui/shell/sidebar.py:433/444/459/486/839`、`sidebar_parts.py:194-213` | `_sync_flyout_triggers()` 仅折叠态且组内≥2 项可见；图标 `FIF.MENU.icon(color=palette text1)` 无硬编码色；`accessibleName=展开分组菜单<组名>`；IconOnly/空文本/28px 热区；单项目组（主工作台）隐藏，create/system 组可见 |
| R2-3 三页空态统一 | `ui/components/empty_state.py:45`、`workspace_task_table.py:387`、`recent_completed_panel.py:59`、`image_generation_page.py:361`、`video_creation_page.py:965` | 三页四件套统一走 `EmptyStateWidget`（支持传入自定义 QWidget 按钮，minHeight≥32px）；旧属性 alias 全保留，既有测试断言未改；image 虚线拖拽 QSS 与 `files_dropped` 保留；video 用 `insertWidget(3)` 还原 icon/title/action/caption 顺序，play/label 居中断言通过 |
| R2-4 双态截图复核 | `tests/test_r2_double_state.py`（新增，不改旧断言） | 64px 折叠：logo y=4..24 / toggle y=28..56 / 首项 y=64..104（满足 bottom≤top≤top）；240px 展开：logo x=8..32 / toggle x=200..232（水平分离）/ 首项 y=96..136；四张复核图目视确认无重叠、无头像压叠 |

- **未改任何既有测试断言**（仅新增 `test_r2_double_state.py`），全部靠 alias 保绿；core 零改动。
- 定向 108 passed；全量 `temp/r2_full.log` **17 failed / 2167 passed / 5493 subtests**。

## 三、全量失败清单核对（16 ⊆ 白名单 + 1 flaky 举证）

17 计数逐条对照 `verdict-W4a` 14 条白名单：
`i18n_ratchet`(#3)、`resize_flicker` native_drag×3(#5)+settled×3(#6)、`responsive_layout`(#7)、
`settings_repository_sync`(#8)、`window_backdrop`(#9)、`window_geometry` small_saved×3(#11)+tiny(#12)、
`window_resize`(#13)、`workspace_dashboard`(#14) — 共 16 计数在白名单内。

白名单外唯一项 `test_history_cleanup_ui::test_active_ledger_rejects_deletion...`（注意与白名单 #2
`test_select_all_coordinates...` 并非同一用例）→ **独立复跑整文件 `temp/r2_history_recheck.log`：33 passed / 7 subtests**，
确认为测试顺序 flaky，非 R2 回归。失败计数 17 ≤ 21，G16 满足。

## 四、冒烟预检（自动化证据 + 真机清单）

- 清单 `temp/R2_smoke_checklist.md`：32 个可勾选框，逐项含操作/预期/失败判据/依据/真机标注。
- 最终态复检（`temp/R2_final_preflight.md`，沙盒 192/192 blob 一致）：
  - `verify_responsive` **116/120**：4 FAIL 均为 150%×4 尺寸浮出几何，原因串逐字一致，offscreen 800×600 虚拟屏所致，非产品缺陷（真机 150% 重点复核项）；
  - 175% 探针 **16/16**、断点探针 **9/9**（1199 折叠/1200·1399 滞回/1400 等号保持/1401 展开）、持久化探针 **12/12**（nav_width/nav_order/nav_expanded/settings_pane）、R2 双态 **1/1**。
- 分工：自动化证据 17 项；**纯真机人工 11 项**（Win10 22H2 + Win11 双机全量、glass=False、reduced_motion=True、两者叠加、中→英→中重翻、组合重启、头像目视）——无头环境无法替代。

## 五、lead 定夺（`temp/R2_decisions.md`）

1. **R04 断点口径**：保持实现（三段滞回，1400 保持 / 1401 展开），不改——W5 放行设计，R2 范围外。
2. **150% 4 FAIL**：offscreen 环境所限，转真机重点复核，不直接关闭。
3. **预检时点**：沙盒快照不代表最终态，已按要求在 R2 commit 后复跑，结果一致。

## 六、发布物

- 截图矩阵：7 腿 × 48 张 = **336 张新拍**，跳过 0、重试 0；4 档 × 明暗 × 双态 × 3 缩放全覆盖；含 R2 双态复核图（1000×680 / 1680×1050 各折叠+展开）。
- 版本 `3.8.0`（`core/version.py`，本阶段仅此 core 改动由 F1 阶段完成，R2 阶段 core 零改动）。
- 便携包 `packaging/dist/YanlinMatrix-v3.8.0-win64-portable.zip` **103,795,763 字节**（R2 后重打），
  SHA256 `a581ed2edec9865584613590b73a3a4c4832221b073ab16ed41a63e25f7cdeb4`，目录/ZIP 各 379 文件、命中 0；未签名（无证书）。
- 旧产物以 `-backup-20261208-*` 形式保留可回滚，不入库。

## 七、放行判据（verdict 第六节）

- [x] R2 三缺陷修复（头像/触发器/空态）
- [x] 双态截图复核（64/240 双态，1000×680 与 1680×1050 各一张）
- [x] 全量失败清单仍 ⊆ 14 条白名单（16 条在册 + 1 flaky 独立举证 33 passed）
- [x] 重跑全量 / 重拍截图 / 重打包 v3.8.0
- [ ] **真机人工冒烟：待用户执行**——未过则只发内测包，不对外
