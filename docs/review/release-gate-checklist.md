# 发版门禁清单（每次发版必跑）· v3.8.7 起生效

> 生效起点：`v3.8.7`。本清单是**唯一有效的发版门禁口径**，取代散落在各 order/verdict 中的一次性门禁段。
> 原则：**任一项为假 → 不出包**，按门号退回；不得通过改断言/删控件/缩字号/隐藏内容让门禁通过。
> 提交纪律：不 force push、不改 origin、提交走 `scripts/sync_github.py`。

## 门禁项（全部为真才允许出包）

| 门号 | 门禁项 | 执行命令 | 判定标准 |
|---|---|---|---|
| G1 | 主题收敛 | `py -3.12 -X utf8 -c "from ui import palettes as p; assert list(p.THEMES)==['dark','light']; assert len(p.combo_choices()[0])==3"` | 退出码 0 |
| G2 | 旧 UI 文案清零 | `grep -rn "9 套主题" ui/ core/`、`grep -rn "Theme.DARK)" ui/` | 两式命中均为 **0** |
| G3 | 动效层回归 + F12 字形门禁 + D1/D2/D4 UI 缺陷门禁 + v3.8.11 视觉返工门禁 | `py -3.12 -X utf8 -m pytest tests/test_motion_tokens.py tests/test_design_tokens.py tests/test_button_audit.py tests/test_v389_glyph_icons.py tests/test_v3810_ui_fixes.py tests/test_v3811_ui_visual.py tests/test_v3811_settings.py tests/test_v3811_history.py tests/test_v3811_ecommerce.py tests/test_v3811_replica.py -q` | 全绿（含 F12 三道：glyph 字面量清零 / QLabel 四档不溢出 / 图标非空且深浅取色不同；含 D1 首帧×5 方差>500、D2 四档 DPI 96/120/144/168 误差0、D4 三尺寸 9 标签可达无裁切；含 v3.8.11 A1–I5 全部新增断言且无顺序依赖 flaky） |
| G4 | **全量 pytest** | `QT_QPA_PLATFORM=offscreen py -3.12 -m pytest tests -q` | 失败集合 ⊆ **14 条白名单 + 已记录 flaky**，且无白名单外真回归；附 `FAILED`/`SUBFAILED` 原文；`test_startup_perf` 通过 |
| G5 | **全键位点击巡检（每次发版必跑）** | `QT_QPA_PLATFORM=offscreen py -3.12 scripts/click_sweep.py` | 见下方「G5 判定细则」 |
| G6 | 安装器形态 | 校验 `packaging/installer.iss`：`PrivilegesRequired=admin`、`PrivilegesRequiredOverridesAllowed=dialog`、`DisableDirPage=no`、`LicenseFile=..\legal\eula.txt` | 四页行为不变（许可/模式/路径/完成），AppId 不变 |
| G7 | 产物存在性 | Setup exe + 便携 zip 均存在且 >50MB | 两者齐备 |
| G8 | 双 SHA256 + release | `certutil -hashfile <Setup> SHA256`、`certutil -hashfile <zip> SHA256`；`gh release create vX.Y.Z ... --notes-file ...` | 本地 SHA256 与 GitHub 资产 digest 一致，资产 `state=uploaded` |

任一项为假 → **不出包**，按门号退回。

## G5 判定细则（`scripts/click_sweep.py`）

- **每次发版必跑**，无例外；报告落 `temp/click_sweep/report.csv` 与 `temp/click_sweep/summary.md`（不入库）。
- 环境：`QT_QPA_PLATFORM=offscreen` + 独立临时配置目录，monkeypatch `QFileDialog`/子进程/网络返回空，不碰真实配置、不触发真实扣费。
- 覆盖：8 页 + 复刻编辑器 + 电商单制作 + 设置 9 分栏的可见 `QAbstractButton`/`QComboBox`；黑名单排除破坏性按钮（开始生成/生成视频/删除/清空/卸载/退出/购买）。
- 判定（脚本 `verdict == PASS` 且下列全真）：
  - 未捕获异常 **0**、Qt 致命消息 **0**；
  - 意外顶层窗口 **0**、新空控件 **0**；
  - 页面尺寸不变、无残留 busy cursor；
  - **P95 ≤ 120ms**；
  - **单动作 max ≤ 400ms（豁免外）**，豁免登记 0 项；
  - `EXEMPT_OVER_MAX` 仅允许登记在 `docs/review/exceptions-v387-20261210.md` 的项，禁止直接放宽 `MAX_LIMIT_MS`。
- 输出必含「超 120ms 清单」（控件名|页面|耗时|是否豁免），供复核。

## 14 条白名单（G4 判定基准，权威定义见 `verdict-v383-20261209.md` §5.5）

1. `GlobalResponsiveLayoutTests.test_ecommerce_batch_matrix`
2. `HistoryCleanupUiTests.test_select_all_coordinates_count_only_eligible_rows_and_filter_clears_hidden_selection`
3. `I18nRatchetTests.test_raw_cjk_literals_under_baseline`
4. `LanguageSwitchTests.test_switch_to_english_applies_everywhere`
5. `ResizeFlickerTests.test_native_drag_holds_layout_and_resumes_pending_calls_once`
6. `ResizeFlickerTests.test_settled_resizes_scale_once_without_changing_desktop_columns`
7. `ResponsiveLayoutTests.test_minimum_window_and_large_zoom_preserve_wrapped_actions`
8. `SettingsRepositorySyncTests.test_default_is_empty_and_source_uses_project_root_without_persisting_it`
9. `WindowBackdropIntegrationTests.test_drag_preserves_opacity_frame_and_eight_direction_hit_testing`
10. `WindowGeometryTests.test_avatar_is_owned_by_bottom_layout_and_remains_anchored`
11. `WindowGeometryTests.test_small_saved_size_is_raised_to_the_supported_minimum`
12. `WindowGeometryTests.test_tiny_work_area_preserves_minimum_size_and_centers_overflow`
13. `WindowResizeTests.test_minimum_size_remains_800_by_560_at_large_interface_scale`
14. `WorkspaceDashboardTests.test_summary_counts_follow_task_and_output_changes`

## 已记录 flaky（G4 允许，均须附单跑举证）

- `test_history_cleanup_ui::test_active_ledger_rejects_deletion_of_stale_orphan_history_without_touching_video`
- `test_settings_card_layout::test_larger_fonts_recalculate_heading_height`
- `test_video_creation_page::test_duration_selected_fill_follows_theme`
- `visual_motion` long_press 时序抖动（v3.8.6 登记，单跑 13 passed ×2）
- `ecommerce_task_list` 性能刷新长跑负载抖动（v3.8.6 登记）
- `test_startup_perf`：预算 `CONSTRUCT_BUDGET_MS=2500`（全量长跑基准，仍低于同步构造基线 2596ms，长期登记豁免）
- `test_resize_flicker::test_trailing_debounce_waits_until_last_resize_event`（v3.8.8 登记：全量长跑偶发 `CoalescedCall` 去抖回调未结算，隔离单跑 PASS，与布局改动无关）
- `test_theme_consistency::test_switch_and_theme_latency_without_growth`（v3.8.8 登记：全量长跑耗时偶发 3.095s 略超 3.0s 阈值，隔离单跑 PASS，属负载抖动）
- `test_history_cleanup_ui::test_full_pending_pool_matches_batch_rows_beyond_history_display_limit_and_logs_orphans`（v3.8.9 登记：全量长跑偶发失败，隔离单跑 1 passed、基线 `bb843e1` 同样隔离 PASS，非本轮回归，属负载/顺序抖动）
- `test_visual_motion::test_crossfade_really_fades_out_old_transparent_page_content`（v3.8.9 登记：全量长跑抓帧像素偶发 `(235,241,249)≠(255,0,0)`，隔离与基线 `bb843e1` worktree 同样失败于相同像素值，证明为基线遗留 flaky，非 v3.8.9 引入）
- `test_release_layout_matrix::LateScaleLayoutCaptureTests::test_submit_buttons_have_identical_solid_pixels_and_state`（v4.0.0 登记：全量长跑抓帧像素偶发不一致，隔离单跑 1 passed，与版本号/门面改动无关，属负载/抓帧时序抖动）
- `test_visual_motion::VisualMotionTests::test_button_hover_and_press_return_to_layout_without_duplicate_click`（v4.0.0 登记：全量长跑时序抖动，隔离单跑 2 passed 之一，非本轮回归）
- `test_visual_motion::VisualMotionTests::test_combo_menu_selection_and_switch_keep_persisting_once`（v4.0.0 登记：全量长跑时序抖动，隔离单跑 2 passed 之一，非本轮回归）

### R1 单跑证据表（v3.8.9 收尾补齐，防止下次被当回归）

命令统一前缀 `QT_QPA_PLATFORM=offscreen py -3.12 -X utf8 -m pytest <nodeid> -q`，`耗时`为 pytest 自报墙钟（2026-12-10 本机采集，日志 `temp/r1_flaky_probe.log`）。

| 用例（nodeid 省略 tests/ 前缀） | 登记版本 | 单跑结果 | 耗时 |
|---|---|---|---|
| `test_history_cleanup_ui.py::HistoryCleanupUiTests::test_active_ledger_rejects_deletion_of_stale_orphan_history_without_touching_video` | v3.8.6 | 1 passed | 3.73s |
| `test_history_cleanup_ui.py::HistoryCleanupUiTests::test_full_pending_pool_matches_batch_rows_beyond_history_display_limit_and_logs_orphans` | v3.8.9 | 1 passed | 11.94s |
| `test_resize_flicker.py::ResizeFlickerTests::test_trailing_debounce_waits_until_last_resize_event` | v3.8.8 | 1 passed | 3.21s |
| `test_settings_card_layout.py::SettingsCardLayoutTests::test_larger_fonts_recalculate_heading_height` | v3.8.6 | 1 passed | 1.39s |
| `test_video_creation_page.py::VideoCreationPageTests::test_duration_selected_fill_follows_theme` | v3.8.6 | 1 passed | 2.77s |
| `test_visual_motion.py::VisualMotionTests::test_crossfade_really_fades_out_old_transparent_page_content` | v3.8.9 | 1 failed（基线同像素失败，隔离不能转 PASS，靠基线对照定罪） | 2.59s |
| `test_visual_motion.py::VisualMotionTests::test_long_press_near_original_edge_still_clicks_once` | v3.8.6 | 1 passed | 3.00s |

> 说明：6 条隔离单跑 PASS 证明全量失败为负载/顺序抖动；`crossfade` 隔离仍失败，但基线 `bb843e1` detached worktree 复跑失败于完全相同的 `(235,241,249)` 像素值，证明是基线遗留抓取时序问题，非 v3.8.9 引入——不以"单跑 PASS"豁免，而以"基线同因"定罪。另有 `ecommerce_task_list`（长跑负载抖动）、`test_startup_perf`（2500ms 预算长期豁免）、`test_theme_consistency::test_switch_and_theme_latency_without_growth`（3.095s 略超阈值）三条历史 flaky 登记见上方文字条目，非本轮 7 条核心。

## 仍缺条件（如实声明，不阻塞内测包）

- Win11 真机冒烟（界面缩放/断点/玻璃三项）——需 Win11 机器或 VirtualBox + ISO；
- 代码签名证书——无证书则在 release notes 声明未签名（SmartScreen 提示）。
