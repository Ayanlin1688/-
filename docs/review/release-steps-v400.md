# v4.0.0 发版操作清单（逐条可执行）· 2026-12-11 08:12

> 前置：物料齐备（README/CHANGELOG/Release notes 草案在 `docs/review/proposed-*.md`）。
> 原则：**每一步都有可验证的输出**，任何一步失败就停，不要带着错误往下走。

## 0. 开工前确认（30 秒）

```powershell
cd D:\bendihua
git status --short                 # 必须干净，或有你明确要提交的改动
git log --oneline -1               # 记下基线 hash
Select-String -Path core\version.py -Pattern APP_VERSION   # 应为 3.8.11
```

## 1. 改版本号（1 分钟）

```powershell
# 只改这一处：core/version.py 的 APP_VERSION
# 3.8.11 → 4.0.0
python -X utf8 -c "import re,pathlib;p=pathlib.Path('core/version.py');s=p.read_text(encoding='utf-8');s=re.sub(r\"APP_VERSION = '[^']+'\", \"APP_VERSION = '4.0.0'\", s);p.write_text(s,encoding='utf-8')"
Select-String -Path core\version.py -Pattern APP_VERSION   # 必须是 4.0.0
```

## 2. 应用三份门面文档（10 分钟）

| 文件 | 做法 |
|---|---|
| `README.md` | 用 `docs/review/proposed-readme-and-changelog-v400.md` 第一节替换顶部；截图放 `docs/assets/` 并压到 ≤200KB/张 |
| `CHANGELOG.md` | 用同文件第二节的三条贴到最上方；顺手把 `[3.4.1]/[3.4.0]/[3.3.0]` 的「未发布（开发中）」改为实际日期 |
| release notes | 用 `docs/review/proposed-release-notes-v400.md` 作为发版正文（不含本行以上的说明段） |

## 3. 门禁（约 8 分钟，必须全绿）

```powershell
$env:QT_QPA_PLATFORM='offscreen'
python -X utf8 temp\check_tokens_3811.py          # 期望 6 PASS / 0 FAIL
python -X utf8 temp\verify_3811.py                # 期望 8 PASS / 0 FAIL
python -X utf8 scripts\ui_symmetry_check.py       # 期望 五类清单 总计 0 条
python -X utf8 scripts\click_sweep.py             # 期望 验收判定：PASS
```

全量 pytest 按既有口径：失败集合 ⊆ 14 条白名单 + 已登记 flaky，且 `test_startup_perf` 通过。

## 4. 构建（约 6–10 分钟）

```powershell
python -X utf8 packaging\build_release.py         # 产出 dist 下 Setup 与 zip，并写 update-manifest.json
Get-ChildItem packaging\dist\YanlinMatrix*-4.0.0* | Select-Object Name, Length
Get-FileHash packaging\dist\YanlinMatrix-Setup-4.0.0.exe -Algorithm SHA256
Get-FileHash packaging\dist\YanlinMatrix-v4.0.0-win64-portable.zip -Algorithm SHA256
```

**检查点**：Setup 应 >70MB、zip 应 >100MB；版本号出现在文件名与文件属性里。

## 5. 提交（1 分钟）

```powershell
@'
feat: v4.0.0 正式版（版本号 + README/CHANGELOG 门面 + 发布说明）
'@ | Out-File -Encoding utf8 temp\msg_v400.txt
python -X utf8 scripts\sync_github.py --message-file temp\msg_v400.txt
git ls-remote origin refs/heads/main   # 必须等于本地 git rev-parse HEAD
```

## 6. 打 tag 与发布（3 分钟）

```powershell
git tag -a v4.0.0 -m "v4.0.0 正式版" ; git push origin v4.0.0
gh release create v4.0.0 `
  "packaging\dist\YanlinMatrix-Setup-4.0.0.exe" `
  "packaging\dist\YanlinMatrix-v4.0.0-win64-portable.zip" `
  --title "v4.0.0 正式版" `
  --notes-file docs\review\proposed-release-notes-v400.md `
  --latest
```

## 7. 回填 SHA256（2 分钟）

1. 打开发布页，复制两个资产的 SHA256；
2. 改 `docs/review/proposed-release-notes-v400.md` 第五节表格（或直接 `gh release edit v4.0.0 --notes-file ...`）；
3. **只改数字，不改结构**；改完再核对一遍本地 `Get-FileHash` 与页面是否逐位一致。

## 8. 发布后自检（2 分钟）

```powershell
pwsh -NoProfile -File temp\verify_400.ps1        # 期望 13 PASS / 0 FAIL
gh release view v4.0.0 --json isDraft,isLatest,assets -q '.isDraft, .isLatest, (.assets[] | "\(.name) \(.size) \(.digest)")'
```

期望：`isDraft=false`、`isLatest=true`、两资产 size 与本地一致、digest 与本地 SHA256 逐位一致。

## 9. 失败处理

| 现象 | 处理 |
|---|---|
| 门禁红 | 先修再构建；不许跳过或用 `-k` 屏蔽用例 |
| 构建缺 Inno | 确认 `%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe` 存在 |
| push 失败 | 保留本地提交，报告真实错误，不要 force push |
| 资产 digest 与本地不一致 | 删掉远端资产重传，不要改本地文件凑数 |
| 发布页 SHA256 写错 | `gh release edit` 更正，并在下个版本说明里注明 |

## 10. 红线

- 不改断点数值、不改 auto 缩放公式与 `test_interface_scaling.py`；
- 不改 AppId `{{5E8A2C41-9F3B-4D7E-A6C2-7B1D3E5F8A90}}` 与安装器四页；
- 不用删控件/缩字号/隐藏内容让断言通过；
- 不 force push、不新增 remote、不提交 config.json 与截图大图。
