# Win11 冒烟执行手册（交给另一台电脑的 DeepSeek Harness 直接执行）

> 目标：在 Windows 11 真机上验证 **LIN AIGC 自动化客户端 v3.8.9** 的安装、启动、缩放、断点、开关、升级与卸载，
> 产出可核验的证据包（截图 + 报告）。执行者可以是 AI Agent，也可以是照着做的人。
> 版本指纹：安装包 75,041,385 字节，SHA256 `7acfe009b1e07ef639923831fec9a68409bf1af5b6bd185da1bfe495be6bfd58`。

---

## 0. 一次性准备（所有证据放这里）

```powershell
$E = "C:\Win11Smoke\evidence"
New-Item -ItemType Directory -Force $E | Out-Null
$dir = "C:\Win11Smoke"
```

截图函数（后面每一步都用它，参数是截图名）：

```powershell
function Shot([string]$name) {
  Add-Type -AssemblyName System.Windows.Forms,System.Drawing
  $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
  $bmp.Save("$E\$name.png"); $g.Dispose(); $bmp.Dispose()
  "shot: $name"
}
```

---

## 1. 采集环境（写入 env.txt）

```powershell
$os  = Get-CimInstance Win32_OperatingSystem
$gpu = (Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join ' / '
$dpi = (Get-ItemProperty 'HKCU:\Control Panel\Desktop\WindowMetrics' -Name AppliedDPI -ErrorAction SilentlyContinue).AppliedDPI
@(
  "系统: $($os.Caption) $($os.Version) Build $($os.BuildNumber)",
  "显卡: $gpu",
  "DPI : $dpi",
  "会话: $([Environment]::UserInteractive)",
  "时间: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
) | Tee-Object "$dir\env.txt"
```

**判定**：`Build` 必须 ≥ 22000（Win11）；`会话: True` 表示有交互桌面，能截图。

---

## 2. 取安装包并校验

> ⚠️ **仓库当前是私有（private=true），Release 直链对未登录者返回 404**，远程机无法直接下载。
> 因此本步骤只走「物理传输」：用 ToDesk/向日葵文件传输，或微信/QQ 文件传输助手，把安装包传到 `C:\Win11Smoke\`。
> 若将来把仓库改为公开，才可用 `https://github.com/Ayanlin1688/-/releases/download/v3.8.9/YanlinMatrix-Setup-3.8.9.exe`。

（可选）同网段时可由审阅方临时开启 HTTP 分发：

```powershell
$exe = "$dir\YanlinMatrix-Setup-3.8.9.exe"
if (-not (Test-Path $exe)) {
  Invoke-WebRequest -Uri "http://192.168.0.223:8099/YanlinMatrix-Setup-3.8.9.exe" -OutFile $exe -TimeoutSec 600
}
$size = (Get-Item $exe).Length
$hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLower()
"大小: $size"; "哈希: $hash"
if ($size -eq 75041385 -and $hash -eq '7acfe009b1e07ef639923831fec9a68409bf1af5b6bd185da1bfe495be6bfd58') { "校验: PASS" } else { "校验: FAIL" }
```

**若下载失败**（不在同一网段/被防火墙拦）：请人工用远程工具（ToDesk/向日葵）把同一个 exe 传到 `C:\Win11Smoke\`，再执行上面的校验三行。
**校验 FAIL 就不要继续**，重传一次。

安装前先解除网络标记（未签名文件的常规处理）：

```powershell
Unblock-File -LiteralPath $exe
```

---

## 3. 安装（两种方式，二选一）

### 方式 A｜自动装（快，但拿不到四页截图）
```powershell
Start-Process $exe -ArgumentList '/VERYSILENT','/NORESTART','/SUPPRESSMSGBOXES',"/DIR=$env:LOCALAPPDATA\Programs\YanlinMatrix" -Wait
Test-Path "$env:LOCALAPPDATA\Programs\YanlinMatrix\YanlinMatrix.exe"
```

### 方式 B｜正常装并抓四页（推荐，证据完整）
```powershell
Start-Process $exe
Start-Sleep -Seconds 6
Shot "01_mode"      # 「选择安装模式」小窗：应默认高亮“为所有用户安装”，选“仅为我安装”
```
然后由人（或 UI Automation）依次点击，每步截图：
- 选「仅为我安装」→ `02_path`（默认路径应为 `C:\Users\<你>\AppData\Local\Programs\YanlinMatrix`，且**不弹 UAC**）
- 许可页先点「我不同意」→ `03_license_reject`（下一步应为灰色不可点）；再点同意 → `04_license_accept`
- 完成页：取消勾选「运行」→ `05_finish`

### 安装结果核验（两种方式都要做）
```powershell
$app = "$env:LOCALAPPDATA\Programs\YanlinMatrix"
"exe: "   + (Test-Path "$app\YanlinMatrix.exe")
"快捷方式: " + (Test-Path "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\LIN AIGC 自动化客户端.lnk")
$k = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix_is1"
"卸载项: " + (Test-Path $k)
"版本: "  + (Get-ItemProperty $k -ErrorAction SilentlyContinue).DisplayVersion
```
期望：exe 存在、快捷方式存在、卸载项存在、版本 **3.8.9**。

---

## 4. 启动与界面检查

```powershell
Start-Process "$env:LOCALAPPDATA\Programs\YanlinMatrix\YanlinMatrix.exe"
Start-Sleep -Seconds 8
Shot "06_workspace"
```

要看的点（每点一张截图）：
1. `07_about`：打开「关于」（左下 关于 或 侧栏底部 ⓘ）→ 版本必须是 **v3.8.9**；
2. 依次点左侧 8 项，各截一张：`08_image`、`09_video`、`10_replica`、`11_media`、`12_ecommerce`、`13_history`、`14_settings`；
3. 四处字符图标必须为**矢量细线**（不是方块/彩色块）：
   - 图片生成页上传区的上箭头
   - 「模型」标题前的图标
   - 视频页「作品预览」标题图标
   - 标题栏左上菜单图标
   放大截一张：`15_icons_zoom`；
4. 设置 → 外观与语言：两个开关文案必须是中文「开 / 关」，不能出现 On/Off → `16_switches`。

---

## 5. 四档缩放（人工操作，Agent 记录）

Windows 设置 → 系统 → 显示 → 缩放：依次切 **100% / 125% / 150% / 175%**。
**每切一档，关闭并重启应用**，然后截图：
`17_scale100`、`18_scale125`、`19_scale150`、`20_scale175`

每档检查：侧栏文字、页头标题、卡片标题不重叠不被裁；按钮文字不挤成两行；表格列头与内容对齐。

---

## 6. 断点一致性（可用脚本自动拖动窗口宽度）

```powershell
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class W {
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr a, int x, int y, int cx, int cy, uint f);
}
"@
$p = Get-Process YanlinMatrix -ErrorAction SilentlyContinue | Select-Object -First 1
foreach ($w in 1199,1200,1400,1401) {
  [W]::SetWindowPos($p.MainWindowHandle, [IntPtr]::Zero, 60, 60, $w, 800, 0x0004) | Out-Null
  Start-Sleep -Milliseconds 800
  Shot ("21_w$w")
}
```
判定：`w1199` 侧栏折叠（约 64px）、`w1200/1400/1401` 展开（约 240px）；把同一宽度来回进出 3 次，状态必须一致。
再补一张最小尺寸：把窗口拖到 `800×560`，截图 `22_min_size`。

---

## 7. 玻璃与动效

设置 → 外观与语言：
- 打开「高斯模糊玻璃」→ 截图 `23_glass_on`；关闭 → `24_glass_off`；切换过程不得闪白/残影；
- 打开「减弱动效」→ 切一次页面，应为瞬时切换无动画 → `25_reduce_motion`。

> **远程桌面限制**：如果当前是 RDP/远程会话，高斯模糊可能被系统关闭，此时记录「远程会话限制，玻璃未生效」，不算失败；其余项照常。

---

## 8. 升级与卸载

```powershell
# 卸载（静默）
$un = "$env:LOCALAPPDATA\Programs\YanlinMatrix\unins000.exe"
if (Test-Path $un) { Start-Process $un -ArgumentList '/VERYSILENT','/NORESTART','/SUPPRESSMSGBOXES' -Wait }
Start-Sleep -Seconds 3
"目录已删: " + (-not (Test-Path "$env:LOCALAPPDATA\Programs\YanlinMatrix"))
"用户数据保留: " + (Test-Path "$env:APPDATA\Yanlin\config.json")
"卸载项已删: " + (-not (Test-Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix_is1"))
```
截图：`26_after_uninstall`

升级验证（可选）：先装 3.8.8 再装 3.8.9，对比 `%APPDATA%\Yanlin\config.json` 的 `LastWriteTime` 不变 → `27_upgrade_config`。

---

## 9. 产出报告（写到 C:\Win11Smoke\report.md）

```markdown
# Win11 冒烟报告 v3.8.9

## 环境
- 系统：<Caption + Build>
- 显卡：<GPU>
- 默认缩放：<DPI>%

## 结论
| 项 | 结果 | 证据 |
|---|---|---|
| 安装（模式/许可/路径/完成） | PASS/FAIL | 01–05 |
| 应用版本 v3.8.9 | PASS/FAIL | 07 |
| 8 页可打开、无方块图标 | PASS/FAIL | 08–16 |
| 四档缩放不重叠不裁字 | PASS/FAIL | 17–20 |
| 断点 1199/1200/1400/1401 三次一致 | PASS/FAIL | 21, 22 |
| 玻璃开关 / 减弱动效 | PASS/FAIL（远程会话则注明限制） | 23–25 |
| 卸载清理 / 用户数据保留 | PASS/FAIL | 26 |

## 异常
- <页面 + 操作 + 现象 + 截图号>（没有就写“无”）
```

最后把 `C:\Win11Smoke\evidence\*.png` 与 `report.md`、`env.txt` 一起回传。

---

## 10. 红线

1. 不改系统设置以外的任何代码；不动 `%APPDATA%\Yanlin` 里的真实配置（只读取时间戳，不修改）；
2. 校验 FAIL 时**停止**，不许继续安装；
3. 所有结论必须有截图对应，不接受"看起来没问题"；
4. 未签名属已知情况，SmartScreen 提示不算缺陷。

---

## 11. 实机回传修正（2026-12-10，Win11 150% 实测）

远程 Win11（Build 26300，DPI 144 = 150%）跑完 12 项后，对本手册的修正：

| 项 | 手册原写法 | 实际情况 |
|---|---|---|
| 安装路径 | 默认 `%LOCALAPPDATA%\Programs\YanlinMatrix` | 可在「目标位置」页改（实测装到了 `D:\YanlinMatrix`）；改到盘根通常需要 UAC，需记录 |
| 卸载注册表键 | `...\Uninstall\YanlinMatrix_is1` | Inno 实际写 `...\Uninstall\{5E8A2C41-9F3B-4D7E-A6C2-7B1D3E5F8A90}_is1` |
| 开始菜单 | 直接一个 .lnk | 实际是子文件夹 `LIN AIGC 自动化客户端\` 下放快捷方式 |
| 向导顺序 | 模式 → 许可 → 路径 | 实际：启动弹「选择安装模式」小窗 → 许可 → 路径 → 附加任务 → 安装 → 完成 |
| 断点数值 | 1199/1200 窗口宽度 | 报的是**逻辑像素**；150% 缩放下 1200 逻辑 ≈ 1800 物理。用物理宽度测会误判为"未展开" |

新增实测缺陷（已转产品工单）：关于对话框首开白屏、设置里「系统 DPI」恒显 100%、125% 档设置子导航末项被裁。
---

## 12. 补充：仓库已转公开（2026-12-10）

> 第 2 步里"仓库私有、直链 404"的说明**已作废**。实测：

- `gh api repos/Ayanlin1688/-` → `private=false visibility=public`
- 直链 `Invoke-WebRequest -Method Head` → **200**，`Content-Length = 75,041,385`（与本地一致）

现在任意机器可直接下载：

```powershell
curl.exe -L -o "$HOME\Downloads\YanlinMatrix-Setup-3.8.9.exe" "https://github.com/Ayanlin1688/-/releases/download/v3.8.9/YanlinMatrix-Setup-3.8.9.exe"
(Get-Item "$HOME\Downloads\YanlinMatrix-Setup-3.8.9.exe").Length
(Get-FileHash -LiteralPath "$HOME\Downloads\YanlinMatrix-Setup-3.8.9.exe" -Algorithm SHA256).Hash.ToLower()
```

大小应为 `75041385`，SHA256 应为 `7acfe009b1e07ef639923831fec9a68409bf1af5b6bd185da1bfe495be6bfd58`。
若该机器访问 GitHub 受限，再用第 2 步的物理传输作为回退。