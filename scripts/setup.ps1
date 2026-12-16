# ============================================================
#  FakeRun Hub 安装向导
#  1) 先让你选安装位置
#  2) 再把程序、Python 环境、adb、配置全部装进这个目录
# ============================================================
param([string]$Target = '')   # 留空 = 弹窗让你选；填了 = 直接装到这个位置（便于脚本化/测试）

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$projectRoot = Split-Path -Parent $PSScriptRoot
$interactive = -not $Target

function Title([string]$t) { Write-Host "`n========== $t ==========" -ForegroundColor Cyan }
function Ok([string]$t)    { Write-Host "  [OK] $t" -ForegroundColor Green }
function Warn([string]$t)  { Write-Host "  [!] $t" -ForegroundColor Yellow }
function Bad([string]$t)   { Write-Host "  [X] $t" -ForegroundColor Red }
function Info([string]$t)  { Write-Host "  $t" }

function Download-File([string]$url, [string]$out) {
    $ok = $false
    if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
        # 连不上或连续 30 秒低于 20 KB/s 就放弃，不让安装卡住
        & curl.exe -sS -L --connect-timeout 20 --speed-limit 20000 --speed-time 30 `
            --retry 2 --retry-delay 3 --max-time 300 -o $out $url
        if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $out) -and
            (Get-Item -LiteralPath $out).Length -gt 100000) { $ok = $true }
    }
    if (-not $ok) {
        try {
            Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing -TimeoutSec 300
            $ok = (Test-Path -LiteralPath $out) -and (Get-Item -LiteralPath $out).Length -gt 100000
        } catch { $ok = $false }
    }
    if (-not $ok -and (Test-Path -LiteralPath $out)) { [System.IO.File]::Delete($out) }
    return $ok
}

Write-Host ""
Write-Host "  FakeRun Hub 安装向导" -ForegroundColor White
Write-Host "  整个程序会装到你指定的一个文件夹里，以后只管那一个文件夹就行。" -ForegroundColor DarkGray

# ------------------------------------------------------------ 1. 选安装位置
Title "第 1 步 / 共 5 步：选择安装位置"
if (Test-Path 'D:\') { $suggest = 'D:\FakeRunHub' } else { $suggest = Join-Path $env:LOCALAPPDATA 'FakeRunHub' }
Info "建议位置：$suggest"

$target = $Target
if (-not $target) {
    try {
        $shell = New-Object -ComObject Shell.Application
        $rootDir = if (Test-Path 'D:\') { 'D:\' } else { $env:USERPROFILE }
        $picked = $shell.BrowseForFolder(0, "请选择 FakeRun Hub 的安装位置（建议：$suggest）", 0, $rootDir)
        if ($picked -and $picked.Self) { $target = $picked.Self.Path }
    } catch {
        Info '（没有弹出选择窗口，改为手动输入）'
    }
}

if (-not $target) {
    Write-Host ''
    $input = Read-Host "请输入安装位置（直接回车用 $suggest，输入 q 取消）"
    if ($input -eq 'q') { Warn '已取消安装'; exit 0 }
    $target = if ([string]::IsNullOrWhiteSpace($input)) { $suggest } else { $input }
}

$target = [System.IO.Path]::GetFullPath($target.Trim('"'))
if ($target.TrimEnd('\') -eq $projectRoot.TrimEnd('\')) {
    Bad "不能装在源码目录里，请换一个位置"; Read-Host "按回车关闭"; exit 1
}
$drive = [System.IO.Path]::GetPathRoot($target)
if (-not (Test-Path $drive)) { Bad "盘符不存在：$drive"; Read-Host "按回车关闭"; exit 1 }
if (Test-Path -LiteralPath $target) {
    $n = (Get-ChildItem -LiteralPath $target -Force -ErrorAction SilentlyContinue | Measure-Object).Count
    if ($n -gt 0) {
        Warn "这个文件夹里已经有 $n 个文件/文件夹，继续会覆盖同名文件。"
        $ans = Read-Host "继续吗？（y = 继续 / 其他 = 取消）"
        if ($ans -ne 'y') { Warn '已取消安装'; exit 0 }
    }
}
New-Item -ItemType Directory -Force -Path $target | Out-Null
Ok "安装位置：$target"

# ------------------------------------------------------------ 2. 复制程序
Title "第 2 步 / 共 5 步：复制程序文件"
$items = @('server.py', 'requirements.txt', 'README.md', 'config.yaml', 'fakerun', 'web', 'routes', 'dist', 'tools', 'scripts', 'tests')
foreach ($item in $items) {
    $src = Join-Path $projectRoot $item
    if (-not (Test-Path -LiteralPath $src)) { continue }
    $dst = Join-Path $target $item
    if ((Get-Item -LiteralPath $src).PSIsContainer) {
        robocopy $src $dst /E /XD __pycache__ .git build .gradle /NFL /NDL /NJH /NJS /NP | Out-Null
    } else {
        Copy-Item -LiteralPath $src -Destination $dst -Force
    }
}
Ok "程序文件已复制（server.py / fakerun / web / routes / dist / tools）"
Info "安卓源码（android/）不复制，需要重新编译时用源码目录即可。"

# ------------------------------------------------------------ 3. Python 环境
Title "第 3 步 / 共 5 步：创建独立的 Python 环境并装依赖"
$runEnvPy = 'C:\wangyaheng\Software\Anaconda\envs\run\python.exe'
$cands = @(
    @{ name = 'py -3.13'; exe = 'py'; args = @('-3.13') },
    @{ name = 'py -3.12'; exe = 'py'; args = @('-3.12') },
    @{ name = 'python';    exe = 'python'; args = @() },
    @{ name = 'py -3.11'; exe = 'py'; args = @('-3.11') },
    @{ name = 'py -3.10'; exe = 'py'; args = @('-3.10') },
    @{ name = 'py -3.14'; exe = 'py'; args = @('-3.14') }
)
if (Test-Path -LiteralPath $runEnvPy) {
    # 本机已有的 run 环境（Python 3.13，依赖齐全）排到最前，最稳
    $cands = @(@{ name = '本机 run 环境'; exe = $runEnvPy; args = @() }) + $cands
}
$venvPy = Join-Path $target 'venv\Scripts\python.exe'
$installed = $false
foreach ($c in $cands) {
    try {
        $extra = $c.args
        $ver = & $c.exe @extra -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $ver) { continue }
        $parts = $ver.Split('.')
        if ([int]$parts[0] -lt 3 -or [int]$parts[1] -lt 10) { continue }
    } catch { continue }

    Info "尝试用 $($c.name)（Python $ver）创建环境 ..."
    try {
        $extra = $c.args
        & $c.exe @extra -m venv (Join-Path $target 'venv') 2>&1 | Out-Null
        if (-not (Test-Path -LiteralPath $venvPy)) { continue }
        & $venvPy -m pip install --upgrade pip --quiet 2>&1 | Out-Null
        $reqFile = Join-Path $target 'requirements.txt'
        $mirror = if ($env:FAKERUN_PIP_INDEX) { $env:FAKERUN_PIP_INDEX } else { 'https://pypi.tuna.tsinghua.edu.cn/simple' }
        & $venvPy -m pip install -r $reqFile --quiet --disable-pip-version-check -i $mirror 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Warn "镜像源装失败，改用官方源重试 ..."
            & $venvPy -m pip install -r $reqFile --quiet --disable-pip-version-check 2>&1 | Out-Null
        }
        & $venvPy -c "import fastapi, uvicorn, yaml, pymobiledevice3" 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) { $installed = $true; Ok "Python 环境就绪（$($c.name) → $venvPy）"; break }
        Warn "这个 Python 装依赖失败，换下一个"
    } catch { Warn "这个 Python 不可用，换下一个" }
}
if (-not $installed) {
    Bad "没有找到可用的 Python 3.10 以上，或依赖安装失败。"
    Write-Host "  请先安装 Python 3.12：https://www.python.org/downloads/" -ForegroundColor Yellow
    Write-Host "  安装时务必勾选 Add python.exe to PATH，然后重新运行本向导。" -ForegroundColor Yellow
    if ($interactive) { Read-Host "`n按回车关闭" }
    exit 1
}

# ------------------------------------------------------------ 4. adb + 配置
Title "第 4 步 / 共 5 步：准备 adb 并写配置"
$adbExe = Join-Path $target 'tools\platform-tools\adb.exe'
if (-not (Test-Path -LiteralPath $adbExe)) {
    Info '正在下载 Android Platform Tools（约 8 MB）...'
    $zip = Join-Path $target 'tools\platform-tools.zip'
    $urls = @(
        'https://dl.google.com/android/repository/platform-tools-latest-windows.zip',
        'https://redirector.gvt1.com/edgedl/android/repository/platform-tools-latest-windows.zip'
    )
    $got = $false
    foreach ($u in $urls) {
        if (Download-File $u $zip) { $got = $true; break }
        Warn "下载失败，换一个地址重试 ..."
    }
    if ($got) {
        try { Expand-Archive -Path $zip -DestinationPath (Join-Path $target 'tools') -Force }
        catch { Warn "解压失败：$($_.Exception.Message)" }
        if (Test-Path -LiteralPath $zip) { [System.IO.File]::Delete($zip) }
    } else {
        Warn 'adb 下载失败'
    }
}

$adbConfig = 'adb'
if (Test-Path -LiteralPath $adbExe) {
    $adbConfig = 'tools/platform-tools/adb.exe'
    Ok "adb：$adbExe"
} elseif (Get-Command adb -ErrorAction SilentlyContinue) {
    $adbExe = (Get-Command adb).Source
    Warn "没能装进安装目录，改用电脑上已有的 adb：$adbExe"
} else {
    Warn '没有 adb，安卓手机暂时连不上（iPhone 不受影响）；之后重新运行本向导即可补装'
}

# 配置：adb 指向装好的那一份
$cfgPath = Join-Path $target 'config.yaml'
if (Test-Path -LiteralPath $cfgPath) {
    $cfg = Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8
    $cfg = $cfg -replace '(?m)^adb:.*$', "adb: $adbConfig"
    [System.IO.File]::WriteAllText($cfgPath, $cfg, (New-Object System.Text.UTF8Encoding($false)))
}
Ok "配置已写入 $cfgPath"

# ------------------------------------------------------------ 5. 启动器 + 安卓 App
Title "第 5 步 / 共 5 步：生成启动器（并给安卓手机装 App）"
$launcher = Join-Path $target '启动.bat'
$launcherText = @"
@echo off
chcp 65001 >nul
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo 需要管理员权限（iPhone 建隧道用），正在弹出授权窗口，请点「是」...
    > "%TEMP%\fakerun_elev.vbs" echo CreateObject("Shell.Application").ShellExecute "%~f0", "", "", "runas", 1
    wscript "%TEMP%\fakerun_elev.vbs"
    exit /b
)
cd /d "%~dp0"
echo FakeRun Hub 启动中，浏览器会自动打开...
"%~dp0venv\Scripts\python.exe" "%~dp0server.py" %*
pause
"@
[System.IO.File]::WriteAllText($launcher, $launcherText, (New-Object System.Text.UTF8Encoding($false)))
Ok "启动器：$launcher"

try {
    $lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'FakeRun Hub.lnk'
    $wsh = New-Object -ComObject WScript.Shell
    $sc = $wsh.CreateShortcut($lnk)
    $sc.TargetPath = $launcher
    $sc.WorkingDirectory = $target
    $sc.Description = 'FakeRun Hub'
    $sc.Save()
    Ok "桌面快捷方式：$lnk"
} catch { Warn "没有创建桌面快捷方式（可以手动双击 $launcher）" }

$apk = Join-Path $target 'dist\fakegps-debug.apk'
if ((Test-Path -LiteralPath $adbExe) -and (Test-Path -LiteralPath $apk)) {
    $devs = & $adbExe devices | Select-String -Pattern '\sdevice$'
    if ($devs) {
        Ok "检测到安卓设备，正在安装 FakeGPS ..."
        & $adbExe install -r $apk
        Write-Host "  手机上还要做两步：" -ForegroundColor Yellow
        Write-Host "    1) 开发者选项 → 选择模拟位置信息应用 → 选 FakeGPS" -ForegroundColor Yellow
        Write-Host "    2) 打开一次 FakeGPS，授予「位置」权限" -ForegroundColor Yellow
    } else {
        Info "没有检测到安卓设备（用 iPhone 的话忽略；以后插上手机再运行一次本向导即可装 App）"
    }
}

# ------------------------------------------------------------ 完成
Title "安装完成"
Write-Host "  安装位置：$target" -ForegroundColor Green
Write-Host "  启动方式：双击桌面「FakeRun Hub」图标，或双击 $launcher" -ForegroundColor Green
Write-Host ""
Write-Host "  iPhone 用户：Windows 必须装有 iTunes（或 Apple 设备驱动）；" -ForegroundColor Yellow
Write-Host "  手机上要打开 设置 → 隐私与安全性 → 开发者模式（会重启一次）。" -ForegroundColor Yellow
Write-Host "  详细步骤见 README.md，或界面右上角「使用帮助」。" -ForegroundColor Yellow
if ($interactive) { Read-Host "`n按回车关闭" }