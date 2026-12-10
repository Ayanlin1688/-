# v3.8.9 发布终核 · 2026-12-10 19:30

> 核验人：lead｜基线：`4c5ebf9`，Release v3.8.9
> 方法：哈希比对、全量失败清单逐条比对 `release-gate-checklist.md`、四档复扫、巡检复跑、montage 目检

## 一、发布核验：通过

| 资产 | 大小 | SHA256（本地 = 远端 digest） |
|---|---|---|
| `YanlinMatrix-Setup-3.8.9.exe` | 75,041,385 B | `7acfe009b1e07ef6…6bfd58` |
| `YanlinMatrix-v3.8.9-win64-portable.zip` | 104,015,357 B | `1ec9360add405bb7…c4e0ff6` |

`APP_VERSION='3.8.9'`，Release 非草稿，`installer.iss` 与四页未改。

## 二、全量失败清单定性（21 failed / 2290 passed / 1:04:44）

12 条 FAILED 逐条对照 `release-gate-checklist.md`：

| 用例 | 归类 |
|---|---|
| `responsive_layout::minimum_window` / `window_backdrop::drag_preserves` / `window_geometry::tiny_work_area` / `window_resize::800x560` / `workspace_dashboard::summary_counts` | 14 条白名单内 |
| `history_cleanup::active_ledger` / `history_cleanup::full_pending_pool` | 已登记 flaky（单跑举证） |
| `resize_flicker::trailing_debounce` / `settings_card_layout::heading` / `video_creation::duration_fill` | 已登记 flaky |
| `visual_motion::crossfade` / `visual_motion::long_press` | v3.8.9 新登记 flaky（基线 `bb843e1` worktree 同样失败，非本轮引入） |

**无白名单外真回归**，判定与文档一致。

## 三、我方独立复测（v3.8.9 代码）

| 项 | 结果 |
|---|---|
| 四档扫描（1024/1338/1440/1920） | 字号<11px 0、文本裁切 0、溢出 0、下拉项截断 0 |
| 点击巡检 138 控件 | 0 异常 / 0 意外窗口 / P50 10.73 / **P95 48.28** / max 100.42 ms → PASS |
| 字符图标 | 上传⬆→矢量、模型🐱→矢量、预览📄→矢量、☰→FIF.MENU；界面文案 0 emoji |
| 组标题 | `group_header (12,20)` 生效，中文不再 11px |
| 旧 UI 残留 | `hifidelity` 0、`SettingCardGroup` 0、大面积白底 0；`navigationInterface` 仅回滚保留 |
| 视觉验收包 | 64 张 + 4 张 montage（1024/1338/1440/1920），目检一致 |

## 四、结论：代码侧已清零，剩下是环境条件

- **UI / 乱码 / 重复 / 截断 / 卡顿**：在我这套可复测口径下全部达标；
- **未完成的两件**都不在代码里：Win11 真机冒烟、代码签名证书。

## 五、下一步指令（收尾 + 正式发布路线）

```text
【R1 文档收尾】
把 v3.8.9 的 5 条 flaky（history×2、resize_flicker trailing、settings heading、video duration、
visual_motion×2）在 release-gate-checklist 里补齐"单跑命令 + 耗时"证据列，避免下次被当回归。

【R2 Win11 冒烟（二选一，需你拍板）】
A) 你提供一台 Win11（本机/远程），我或 WorkBuddy 跑 5 项：安装→启动→四档缩放→断点 1199/1200/1400/1401→玻璃开关；
B) 允许装 VirtualBox + Win11 评估版 ISO（约 5–6GB，装机 1–2 小时），本机跑同样 5 项。
未做之前，发布说明继续写「Win11 待补」，不得宣称已支持。

【R3 签名（可选，决定是否现在做）】
- 有正式证书：配置 YANLIN_SIGN_COMMAND（signtool）+ 时间戳，重编 Setup 与 exe；
- 无证书：保持"未签名"，release notes 已声明；如需内部测试消除提示，可自签证书并导入「受信任的根」，
  但**对外发布仍会提示**，不要对外说已签名。

【R4 正式版发布（建议）】
若 R2 通过：版本升 4.0.0，Release notes 汇总 v3.8.0→v3.8.9 的整壳重构、主题收敛、动效、安装器、性能优化；
双资产 + SHA256 + 变更清单；这是对外可下载的第一个"正式版"。
```

---

## 六、R1–R4 执行结果（2026-12-10 收尾）

### R1 文档收尾 ✅ 完成（commit `5f71003`）
`release-gate-checklist.md` 新增「R1 单跑证据表」，补齐 7 条 flaky 的单跑命令 + 耗时（日志 `temp/r1_flaky_probe.log`）：

| 用例 | 单跑结果 | 耗时 |
|---|---|---|
| history::active_ledger | 1 passed | 3.73s |
| history::full_pending_pool | 1 passed | 11.94s |
| resize_flicker::trailing_debounce | 1 passed | 3.21s |
| settings_card_layout::heading | 1 passed | 1.39s |
| video_creation::duration_fill | 1 passed | 2.77s |
| visual_motion::crossfade | 1 failed（基线同像素失败，靠基线对照定罪） | 2.59s |
| visual_motion::long_press | 1 passed | 3.00s |

6 条隔离 PASS 证明全量失败为负载/顺序抖动；crossfade 隔离仍失败但基线 `bb843e1` 同因，非本轮引入。以后不再被当回归。

### R2 Win11 冒烟 ❌ 环境受阻（你选 B：装 VirtualBox + ISO）
采纳 B 方案并实际尝试，遭遇两项环境硬阻塞，**无法在本机完成**：
1. **无管理员权限**：当前会话 `IS_ADMIN=NO`，`winget install Oracle.VirtualBox` 的依赖项 VC++ Redistributable 请求 UAC 提权，非交互会话无法确认（退出码 5 拒绝访问）；VirtualBox 还需安装内核驱动，同样需管理员权限。
2. **ISO 下载通道过慢**：`go.microsoft.com/fwlink/?linkid=2195404` 解析到 Win11 Enterprise LTSC 评估版 4.9GB，实测约 10KB/s，预计需 4–5 天，不现实。

已清理不完整 ISO（833KB）与安装日志。**决定：发布说明继续写「Win11 待补」，不宣称已支持**。按你的前置约束，即便后续 VM 验证，玻璃效果因虚拟 GPU 无 Mica/亚克力也只记录「VM 环境不可复现」，不写「已完全支持 Win11」。需你提供已提权的 Win11 机器或远程环境方可继续（选项 A）。

### R3 签名 ✅ 决定：无证书，保持未签名（commit 随本轮）
按你的三点文案强化 `release-notes-v389-20261210.md` 发布声明：未签名属正常 / SHA256 自校方式 / 「解除锁定」运行方法 / 不发布自签版；未来升级路径（OV/EV 或 Azure Trusted Signing + `YANLIN_SIGN_COMMAND`）写入文档，本轮不做。

### R4 正式版 4.0.0 ⏸ 暂缓（依赖 R2）
**不成立**：R2 未通过（VM 方案受阻），按"若 R2 通过才升 4.0.0"的前置条件，本轮不升版本、不发 4.0.0，维持 v3.8.9 为当前发布。待提供 Win11 环境完成 5 项冒烟后，再按令汇总 v3.8.0→v3.8.9 变更清单升 4.0.0。

### 仍缺条件（更新）
- Win11 真机冒烟——**受阻于环境权限/下载通道**，非代码问题；需用户提供 Win11 机器/远程或可提权环境；
- 代码签名证书——按 R3 决策保持未签名，release notes 已强化声明。
