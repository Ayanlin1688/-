# v4.0.0 监管收尾报告（8 轮）· 2026-12-11 08:16

> 结论：**4.0.0 未开工**（`APP_VERSION=3.8.11`，`packaging/dist` 无 4.0.0 产物，README/CHANGELOG 未改）。
> 监管侧准备已 100% 完成，剩余为执行方动作；阻塞原因是投递通道不可用（详见第五节）。

## 一、当前事实（末轮实测）

| 项 | 值 |
|---|---|
| 最新提交 | `fe56ffd`（我方发版清单） |
| `APP_VERSION` | `3.8.11` |
| `packaging/dist/*4.0.0*` | 无 |
| README/CHANGELOG 最后改动 | `25bb3d6`（3.8.0 时期），未更新到 4.0.0 |
| 工作区 | 干净 |

## 二、监管侧已交付的物料（全部可直接使用）

| 物料 | 文件 | 覆盖内容 |
|---|---|---|
| README 替换块 | `docs/review/proposed-readme-and-changelog-v400.md` | 定位、能力、下载与校验、未签名说明、系统要求、四图位、FAQ、免责 |
| CHANGELOG 条目 | 同上 | 4.0.0 / 3.8.11 / 3.8.10 三条 + 历史标注修正说明 |
| Release notes 正文 | `docs/review/proposed-release-notes-v400.md` | 八节，可直接 `--notes-file` |
| 发版十步 | `docs/review/release-steps-v400.md` | 改版本→贴文档→门禁→构建→提交→tag→发布→回填→自检→失败处理 |
| 一键核验 | `temp/verify_400.ps1` | 版本/token/行为/对称/巡检/资产哈希/README 七类 |
| 三件核验脚本 | `temp/check_tokens_3811.py`、`temp/verify_3811.py`、`scripts/ui_symmetry_check.py` | token 6 项、行为 8 项、五类清单 |

## 三、已核验的 v3.8.11 基线（4.0.0 的起点是干净的）

| 项 | 结果 |
|---|---|
| 双资产 SHA256 ↔ 远端 digest | 逐位一致（`148f7460…` / `b3ced39d…`） |
| token 一致性 | 6 PASS / 0 FAIL |
| 行为断言 | 8 PASS / 0 FAIL（F1 96/120/240、A2 重复归零、A4 ≥160、I2 0 偏差、B1 4→4、E2 0×0） |
| `ui_symmetry_check.py` | 五类清单 0 条 |
| click_sweep | 139 控件 / FAIL 0 / P95 50.59 / max 101.09 PASS |
| Win11 真机 | 12 项 PASS（安装/启动/8 页/四档缩放/断点/玻璃），VM Mica 未验 |

## 四、发版最短路径（执行方照抄即可）

```powershell
cd D:\bendihua
# 1) 改版本号
python -X utf8 -c "import re,pathlib;p=pathlib.Path('core/version.py');s=p.read_text(encoding='utf-8');s=re.sub(r\"APP_VERSION = '[^']+'\",\"APP_VERSION = '4.0.0'\",s);p.write_text(s,encoding='utf-8')"
# 2) 贴三份文档（README/CHANGELOG/release notes），截图压到 ≤200KB 放 docs/assets/
# 3) 门禁
$env:QT_QPA_PLATFORM='offscreen'
python -X utf8 temp\check_tokens_3811.py ; python -X utf8 temp\verify_3811.py
python -X utf8 scripts\ui_symmetry_check.py ; python -X utf8 scripts\click_sweep.py
# 4) 构建 + 提交 + 发布（详见 release-steps-v400.md 第 4–6 步）
python -X utf8 packaging\build_release.py
python -X utf8 scripts\sync_github.py --message-file temp\msg_v400.txt
git tag -a v4.0.0 -m "v4.0.0 正式版" ; git push origin v4.0.0
gh release create v4.0.0 "packaging\dist\YanlinMatrix-Setup-4.0.0.exe" "packaging\dist\YanlinMatrix-v4.0.0-win64-portable.zip" --title "v4.0.0 正式版" --notes-file docs\review\proposed-release-notes-v400.md --latest
# 5) 回填 SHA256 后自检
pwsh -NoProfile -File temp\verify_400.ps1
```

## 五、阻塞原因（连续 4 轮同一条件）

1. **Agent HUD 本地服务关闭**：`list_sessions` 始终返回 `not listening`，我方无任何可用的投递通道；
2. **WorkBuddy 空闲**：8 轮内 `main` 只有我方文档提交，`ui/` 无改动，`~/.workbuddy` 无新审计活动；
3. **无 CLI 入口**：已排查 `~/.workbuddy/binaries`、`app`、PATH，均无命令行派单能力；本地端口为内部 RPC。

结论：**4.0.0 只能由你或 WorkBuddy 在能收到指令的一侧启动**；我方物料与核验已全部就绪，启动后即可闭环。

## 六、解除阻塞只需一步

在 Agent HUD 设置里打开「本地服务」，或直接把 `docs/review/NEXT-TASK.md` 的内容发给 WorkBuddy 一次 —— 之后我可以在下一轮值守里直接核验并推进。
