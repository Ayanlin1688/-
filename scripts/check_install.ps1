<#
.SYNOPSIS
    YanlinMatrix v3.8.4 门 6-a（中文+空格安装路径）/ 门 6-b（便携模式）自动化断言。

.DESCRIPTION
    全部断言基于环境变量覆盖 + 目录模拟，不建系统账户、不插真 U 盘、不需要 GUI 授权。
    A4/B1 以 QT_QPA_PLATFORM=offscreen 启动主程序，无需可见窗口。

.PARAMETER InstallDir
    安装目录（含中文与空格）。默认 D:\测试 用户\YanlinMatrix。
.PARAMETER PortableDir
    模拟 U 盘的程序目录（脚本会在 B0 重建、B3 删除）。默认 temp\usb_sim\YanlinMatrix，相对路径以仓库根目录为基准。
.PARAMETER SilentInstaller
    可选。要执行的静默安装器路径，可为 Setup exe 或 install.cmd。
    脚本会设置 YANLIN_INSTALL_DIR=<InstallDir> 与 YANLIN_SILENT_INSTALL=1 后执行。
    留空则跳过安装、仅校验当前状态。
.PARAMETER LaunchWaitSeconds
    A4 offscreen 存活观察秒数。默认 5。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\check_install.ps1 `
        -SilentInstaller "packaging\iexpress\payload\install.cmd"

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\check_install.ps1 `
        -InstallDir "C:\Users\Administrator\测试 用户\YanlinMatrix" `
        -SilentInstaller "packaging\iexpress\payload\install.cmd"

.NOTES
    退出码：全部 PASS = 0；任一 FAIL = 1。
    兼容性：PowerShell 5.1+（仅使用 Join-Path / Test-Path -LiteralPath / Get-ItemProperty -LiteralPath）。
#>
[CmdletBinding()]
param(
    [string]$InstallDir = 'D:\测试 用户\YanlinMatrix',
    [string]$PortableDir = 'temp\usb_sim\YanlinMatrix',
    [string]$SilentInstaller = '',
    [int]$LaunchWaitSeconds = 5
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::GetEncoding([System.Globalization.CultureInfo]::CurrentCulture.TextInfo.ANSICodePage) } catch { }

$script:PassCount = 0
$script:FailCount = 0

function Assert-Result {
    param([string]$Name, [bool]$Ok, [string]$Actual)
    $tag = if ($Ok) { 'PASS' } else { 'FAIL' }
    Write-Output ('{0}  {1}  {2}' -f $tag, $Name, $Actual)
    if ($Ok) { $script:PassCount++ } else { $script:FailCount++ }
}

function Write-Info {
    param([string]$Text)
    Write-Output ('INFO  ' + $Text)
}

function Remove-EnvVar {
    param([string]$Name)
    [System.Environment]::SetEnvironmentVariable($Name, $null, 'Process')
}

function Remove-Tree {
    param([string]$Path)
    if ([System.IO.Directory]::Exists($Path)) {
        try { [System.IO.Directory]::Delete($Path, $true) } catch { }
    } elseif ([System.IO.File]::Exists($Path)) {
        try { [System.IO.File]::Delete($Path) } catch { }
    }
}

function Get-RelativeFileList {
    param([string]$Root)
    if (-not (Test-Path -LiteralPath $Root -PathType Container)) { return @() }
    $prefix = $Root.TrimEnd('\')
    @(Get-ChildItem -LiteralPath $Root -Recurse -File -Force -ErrorAction SilentlyContinue |
      ForEach-Object { $_.FullName.Substring($prefix.Length) })
}

# ---------- 路径解析 ----------
$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not [System.IO.Path]::IsPathRooted($InstallDir)) { $InstallDir = Join-Path -Path $RepoRoot -ChildPath $InstallDir }
if (-not [System.IO.Path]::IsPathRooted($PortableDir)) { $PortableDir = Join-Path -Path $RepoRoot -ChildPath $PortableDir }
$InstallDir = $InstallDir.TrimEnd('\')
$PortableDir = $PortableDir.TrimEnd('\')
$Exe = Join-Path -Path $InstallDir -ChildPath 'YanlinMatrix.exe'
$AppdataYanlin = Join-Path -Path $env:APPDATA -ChildPath 'Yanlin'
$FormalCfg = Join-Path -Path $AppdataYanlin -ChildPath 'config.json'

Write-Info ("InstallDir=$InstallDir")
Write-Info ("PortableDir=$PortableDir")
Write-Output ('=' * 72)

# ---------- 可选：静默安装 ----------
if ($SilentInstaller -and $SilentInstaller.Trim()) {
    if (-not (Test-Path -LiteralPath $SilentInstaller)) {
        Write-Info ("静默安装器不存在：$SilentInstaller（跳过安装，继续校验现有状态）")
    } else {
        $insPath = (Resolve-Path -LiteralPath $SilentInstaller).Path
        Write-Info ("执行静默安装：$insPath -> $InstallDir")
        $prevDir = $env:YANLIN_INSTALL_DIR
        $prevSilent = $env:YANLIN_SILENT_INSTALL
        $env:YANLIN_INSTALL_DIR = $InstallDir
        $env:YANLIN_SILENT_INSTALL = '1'
        try {
            $workDir = Split-Path -Parent $insPath
            if ($insPath.EndsWith('.exe', [System.StringComparison]::OrdinalIgnoreCase)) {
                $insProc = Start-Process -FilePath $insPath -WorkingDirectory $workDir -Wait -PassThru
            } else {
                $insArgs = '/c "' + $insPath + '" /SILENT'
                $insProc = Start-Process -FilePath $env:ComSpec -ArgumentList $insArgs -WorkingDirectory $workDir -Wait -PassThru -WindowStyle Hidden
            }
            Write-Info ("安装脚本退出码=$($insProc.ExitCode)（详细日志 %TEMP%\YanlinSetup.log）")
        } catch {
            Write-Info ("安装脚本执行异常：$($_.Exception.Message)")
        } finally {
            if ($null -eq $prevDir) { Remove-EnvVar 'YANLIN_INSTALL_DIR' } else { $env:YANLIN_INSTALL_DIR = $prevDir }
            if ($null -eq $prevSilent) { Remove-EnvVar 'YANLIN_SILENT_INSTALL' } else { $env:YANLIN_SILENT_INSTALL = $prevSilent }
        }
    }
} else {
    Write-Info '未指定 -SilentInstaller，跳过安装步骤，仅校验当前状态。'
}

# ================= 门 6-a：中文 + 空格路径 =================
$dirOk = Test-Path -LiteralPath $InstallDir -PathType Container
$exeOk = Test-Path -LiteralPath $Exe -PathType Leaf
Assert-Result 'A1 安装目录与主程序存在' ($dirOk -and $exeOk) "InstallDir=$InstallDir; DirExists=$dirOk; ExeExists=$exeOk"

# A2 开始菜单快捷方式（按 TargetPath 匹配，不依赖中文 lnk 名称）
$lnkDir = [Environment]::GetFolderPath('Programs')
$lnkFound = ''
$lnkTarget = ''
$lnkErr = ''
try {
    $shell = New-Object -ComObject WScript.Shell
    foreach ($item in (Get-ChildItem -LiteralPath $lnkDir -Filter '*.lnk' -File -ErrorAction SilentlyContinue)) {
        $shortcut = $shell.CreateShortcut($item.FullName)
        $targetPath = [string]$shortcut.TargetPath
        if ($targetPath -and [string]::Equals($targetPath.TrimEnd('\'), $Exe.TrimEnd('\'), [System.StringComparison]::OrdinalIgnoreCase)) {
            $lnkFound = $item.FullName
            $lnkTarget = $targetPath
            break
        }
    }
} catch { $lnkErr = $_.Exception.Message }
Assert-Result 'A2 开始菜单快捷方式指向安装目录主程序' (-not [string]::IsNullOrEmpty($lnkFound)) "Lnk=$lnkFound; TargetPath=$lnkTarget; LnkDir=$lnkDir; Err=$lnkErr"

# A3 卸载注册表
$unKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\YanlinMatrix'
$unProp = Get-ItemProperty -LiteralPath $unKey -ErrorAction SilentlyContinue
$installLocation = if ($unProp) { [string]$unProp.InstallLocation } else { '' }
$uninstallString = if ($unProp) { [string]$unProp.UninstallString } else { '' }
$a3Ok = [string]::Equals($installLocation, $InstallDir, [System.StringComparison]::OrdinalIgnoreCase) -and
        ($uninstallString.Length -gt 0) -and $uninstallString.Contains($InstallDir)
Assert-Result 'A3 卸载注册表 InstallLocation/UninstallString' $a3Ok "InstallLocation=$installLocation; UninstallString=$uninstallString"

# A4 offscreen 启动 5 秒不崩溃
$alreadyRunning = @(Get-Process -Name 'YanlinMatrix' -ErrorAction SilentlyContinue)
if ($alreadyRunning.Count -gt 0) {
    $alreadyRunning | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 600
}
$prevQt = $env:QT_QPA_PLATFORM
$prevCfgDir = $env:YANLIN_CONFIG_DIR
Remove-EnvVar 'YANLIN_CONFIG_DIR'
$env:QT_QPA_PLATFORM = 'offscreen'
$a4Ok = $false
$a4Actual = ''
try {
    $appProc = Start-Process -FilePath $Exe -WorkingDirectory $InstallDir -PassThru -ErrorAction Stop
    Start-Sleep -Seconds $LaunchWaitSeconds
    $appProc.Refresh()
    $hasExited = $appProc.HasExited
    if (-not $hasExited) { Stop-Process -Id $appProc.Id -Force -ErrorAction SilentlyContinue }
    $a4Ok = -not $hasExited
    $a4Actual = "PID=$($appProc.Id); HasExited=$hasExited; WaitSeconds=$LaunchWaitSeconds"
} catch {
    $a4Actual = "启动异常：$($_.Exception.Message)"
} finally {
    if ($null -eq $prevQt) { Remove-EnvVar 'QT_QPA_PLATFORM' } else { $env:QT_QPA_PLATFORM = $prevQt }
    if ($null -eq $prevCfgDir) { Remove-EnvVar 'YANLIN_CONFIG_DIR' } else { $env:YANLIN_CONFIG_DIR = $prevCfgDir }
}
Start-Sleep -Milliseconds 800
Assert-Result 'A4 offscreen 启动 5 秒未崩溃' $a4Ok $a4Actual

# A5 正式版 config.json 生成并记录 mtime
$a5Ok = Test-Path -LiteralPath $FormalCfg -PathType Leaf
$script:CfgMtimeA5 = $null
$mtimeText = 'N/A'
$sizeText = 'N/A'
if ($a5Ok) {
    $cfgItem = Get-Item -LiteralPath $FormalCfg
    $script:CfgMtimeA5 = $cfgItem.LastWriteTimeUtc
    $mtimeText = $script:CfgMtimeA5.ToString('o')
    $sizeText = $cfgItem.Length
}
Assert-Result 'A5 正式版 config.json 生成并记录 mtime' $a5Ok "Path=$FormalCfg; MtimeUtc=$mtimeText; Size=$sizeText"

# ================= 门 6-b：便携模式（模拟 U 盘） =================
# B0 复制安装目录到模拟 U 盘并放 portable.flag
if ([System.IO.Directory]::Exists($PortableDir)) { Remove-Tree $PortableDir }
New-Item -ItemType Directory -Path $PortableDir -Force | Out-Null
Get-ChildItem -LiteralPath $InstallDir -Force -ErrorAction SilentlyContinue |
    Copy-Item -Destination $PortableDir -Recurse -Force -ErrorAction SilentlyContinue
$flagPath = Join-Path -Path $PortableDir -ChildPath 'portable.flag'
New-Item -ItemType File -Path $flagPath -Force | Out-Null
$launcher = Join-Path -Path $PortableDir -ChildPath 'YanlinMatrix-portable.cmd'
$portableExe = Join-Path -Path $PortableDir -ChildPath 'YanlinMatrix.exe'
$b0Ok = (Test-Path -LiteralPath $launcher -PathType Leaf) -and
        (Test-Path -LiteralPath $portableExe -PathType Leaf) -and
        (Test-Path -LiteralPath $flagPath -PathType Leaf)
Assert-Result 'B0 模拟 U 盘目录与便携启动器就绪' $b0Ok "PortableDir=$PortableDir; Launcher=$(Test-Path -LiteralPath $launcher -PathType Leaf); Exe=$(Test-Path -LiteralPath $portableExe -PathType Leaf); Flag=$(Test-Path -LiteralPath $flagPath -PathType Leaf)"

# B1 便携启动器 offscreen 启动一次，生成独立 config.json
$prevQt = $env:QT_QPA_PLATFORM
$prevCfgDir = $env:YANLIN_CONFIG_DIR
$env:QT_QPA_PLATFORM = 'offscreen'
Remove-EnvVar 'YANLIN_CONFIG_DIR'
$portableCfg = Join-Path -Path $PortableDir -ChildPath 'data\config.json'
$b1Ok = $false
try {
    $launchArgs = '/c "' + $launcher + '"'
    Start-Process -FilePath $env:ComSpec -ArgumentList $launchArgs -WorkingDirectory $PortableDir -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 20; $i++) {
        if (Test-Path -LiteralPath $portableCfg -PathType Leaf) { $b1Ok = $true; break }
        Start-Sleep -Milliseconds 500
    }
} catch {
    Write-Info ("B1 启动异常：$($_.Exception.Message)")
} finally {
    Get-Process -Name 'YanlinMatrix' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
    if ($null -eq $prevQt) { Remove-EnvVar 'QT_QPA_PLATFORM' } else { $env:QT_QPA_PLATFORM = $prevQt }
    if ($null -eq $prevCfgDir) { Remove-EnvVar 'YANLIN_CONFIG_DIR' } else { $env:YANLIN_CONFIG_DIR = $prevCfgDir }
}
Assert-Result 'B1 便携启动器生成独立 config.json' $b1Ok "Path=$portableCfg; Exists=$(Test-Path -LiteralPath $portableCfg -PathType Leaf)"

# B2 正式版 config.json mtime 未变化
$newMtime = $null
if (Test-Path -LiteralPath $FormalCfg -PathType Leaf) { $newMtime = (Get-Item -LiteralPath $FormalCfg).LastWriteTimeUtc }
$afterText = if ($null -ne $newMtime) { $newMtime.ToString('o') } else { 'N/A' }
$b2Ok = ($null -ne $script:CfgMtimeA5) -and ($null -ne $newMtime) -and ($script:CfgMtimeA5.Ticks -eq $newMtime.Ticks)
Assert-Result 'B2 正式版 config.json mtime 未变化' $b2Ok "Before=$mtimeText; After=$afterText"

# B3 删除模拟 U 盘后正式数据目录无新增文件
$beforeList = Get-RelativeFileList -Root $AppdataYanlin
if ([System.IO.Directory]::Exists($PortableDir)) { Remove-Tree $PortableDir }
Start-Sleep -Milliseconds 500
$afterList = Get-RelativeFileList -Root $AppdataYanlin
$addedList = @($afterList | Where-Object { $beforeList -notcontains $_ })
Assert-Result 'B3 删除模拟 U 盘后正式数据目录无新增文件' ($addedList.Count -eq 0) "BeforeCount=$($beforeList.Count); AfterCount=$($afterList.Count); Added=$($addedList -join ',')"

# ---------- 汇总 ----------
Write-Output ('=' * 72)
Write-Output ('汇总：PASS={0}  FAIL={1}  总计={2}' -f $script:PassCount, $script:FailCount, ($script:PassCount + $script:FailCount))
if ($script:FailCount -gt 0) { exit 1 }
exit 0
