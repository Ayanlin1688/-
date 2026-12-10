# Win11 冒烟 · 一键取证向导（v3.8.9）
# 用法：把本脚本和 YanlinMatrix-Setup-3.8.9.exe 放在同一台 Win11 机器上，右键「使用 PowerShell 运行」。
# 作用：按 6 组检查逐项提示，自动截屏 + 采集环境 + 算哈希，最后吐出可直接回贴的 report.md。
# 不做任何修改性操作，只读 + 截图。

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$ErrorActionPreference = 'Continue'

$root = Join-Path $env:USERPROFILE ('Desktop\win11-smoke-' + (Get-Date -Format 'MMdd-HHmm'))
New-Item -ItemType Directory -Force -Path $root | Out-Null
$shot = 0

function Shot([string]$name) {
    $script:shot++
    $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen(0, 0, 0, 0, (New-Object System.Drawing.Size($b.Width, $b.Height)))
    $path = Join-Path $root ('{0:D2}_{1}.png' -f $script:shot, $name)
    $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose()
    Write-Host ("  截图 -> " + (Split-Path $path -Leaf)) -ForegroundColor Green
}

function Step([string]$title, [string]$hint) {
    Write-Host ""
    Write-Host ("=== " + $title + " ===") -ForegroundColor Cyan
    Write-Host $hint
    Read-Host "做完后按 Enter 截屏（跳过本组直接按 Ctrl+C 退出）" | Out-Null
    Shot ($title -replace '[^\w\u4e00-\u9fa5]', '')
}

Write-Host "Win11 冒烟取证开始，输出目录：$root" -ForegroundColor Yellow

# 0. 环境
$os = Get-CimInstance Win32_OperatingSystem
$gpu = Get-CimInstance Win32_VideoController
$dpi = (Get-ItemProperty 'HKCU:\Control Panel\Desktop\WindowMetrics' -Name AppliedDPI -ErrorAction SilentlyContinue).AppliedDPI
$isRemote = [bool](Get-Process rdpclip -ErrorAction SilentlyContinue)
$envLines = @(
    ("环境：Windows {0} Build {1}｜显卡 {2}（驱动 {3}）｜默认缩放 {4}%｜远程会话 {5}" -f
        $os.Caption, $os.BuildNumber, ($gpu.Name -join '/'), ($gpu.DriverVersion -join '/'),
        $(if($dpi){[math]::Round($dpi / 96 * 100)}else{'未知'}), $isRemote)
)

# 哈希
$setup = Get-ChildItem -Path $env:USERPROFILE -Recurse -Filter 'YanlinMatrix-Setup-3.8.9.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $setup) { $setup = Get-ChildItem -Path (Get-Location) -Filter 'YanlinMatrix-Setup-3.8.9.exe' -ErrorAction SilentlyContinue | Select-Object -First 1 }
$hashLine = '哈希：未找到安装包'
if ($setup) {
    $h = (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash.ToLower()
    $ok = ($h -eq '7acfe009b1e07ef639923831fec9a68409bf1af5b6bd185da1bfe495be6bfd58')
    $hashLine = "哈希：$h（与期望一致：$ok）"
}
$envLines + $hashLine | ForEach-Object { Write-Host $_ }

# 1-6 组
Step '安装四页' '双击 Setup：模式窗（仅为我安装）→ 许可页先点不同意确认下一步变灰→同意→路径页默认→完成页取消勾选运行。再截开始菜单 + 应用列表。'
Step '八页与图标' '启动应用 → 关于确认 v3.8.9 → 左侧 8 项逐个点开。重点看上传区上箭头/模型标题图标/作品预览图标/标题栏左上菜单图标是否细线矢量、无方块。'
Step '四档缩放_当前档' '依次切 100/125/150/175%（设置→系统→显示→缩放），每档关闭并重启应用，各跑一次本脚本或手工补截。本张为当前档。'
Step '断点_当前宽度' '把窗口宽度拖到 1199/1200/1400/1401 各停 2 秒：<1200 侧栏折叠 64px、>=1200 展开 240px；同一宽度来回进出 3 次状态一致；最小可拖 800x560。'
Step '升级与卸载' '覆盖升级：3.8.8→3.8.9，确认 %APPDATA%\Yanlin\config.json 修改时间不变；卸载后程序目录清空、开始菜单项消失，但 %APPDATA%\Yanlin 仍在。'
Step '玻璃与动效' '设置→外观与语言：高斯模糊玻璃 开/关各截一张（不闪白不残影）；减弱动效 开→切页与侧栏折叠变瞬时。'

# 报告
$report = Join-Path $root 'report.md'
$body = @(
    '# Win11 冒烟报告（v3.8.9）',
    '',
    ($envLines -join "`n"),
    ('证据目录：' + $root),
    '',
    '| 项 | 结果 | 证据 |',
    '|---|---|---|',
    '| 安装四页 + 开始菜单 + 应用列表 | PASS / FAIL | 01_* |',
    '| 8 页打开无方块、图标矢量化 | PASS / FAIL | 02_* |',
    '| 四档缩放不重叠不裁字 | PASS / FAIL | 03_* |',
    '| 断点 1199/1200/1400/1401 一致 | PASS / FAIL | 04_* |',
    '| 覆盖升级保留配置 / 卸载清理 | PASS / FAIL | 05_* |',
    '| 玻璃开关与减弱动效 | PASS / FAIL | 06_* |',
    '',
    '异常：<逐条写：页面 + 操作 + 现象 + 截图号>',
    '',
    '（判定人 / 时间：）'
) -join "`n"
[System.IO.File]::WriteAllText($report, $body, (New-Object System.Text.UTF8Encoding($true)))

Write-Host ""
Write-Host ("取证完成：$root") -ForegroundColor Yellow
Write-Host ("报告骨架：$report  —— 把 PASS/FAIL 填上即可回贴。") -ForegroundColor Yellow