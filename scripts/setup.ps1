# Windows PowerShell 5.1 按 BOM 识别 UTF-8。发布时请保留文件头。
param(
    [string]$Target = '',
    [switch]$NoShortcut,
    [switch]$SkipDevice,
    [switch]$Force
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$root = Split-Path -Parent $PSScriptRoot
$interactive = -not $Target
$log = Join-Path $env:TEMP ("FakeRun-setup-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + ".log")
$transcribing = $false
$payload = Join-Path $root 'payload'
$offline = Test-Path -LiteralPath $payload
$stage = $null

function Select-InstallDirectory {
    $suggest = Join-Path $env:LOCALAPPDATA 'FakeRunHub'
    Write-Host "建议安装到 $suggest"
    try {
        $shell = New-Object -ComObject Shell.Application
        $picked = $shell.BrowseForFolder(0, '选择空文件夹或已有的 FakeRun Hub 安装目录。取消后可以输入路径。', 0x51, 0)
        if ($picked -and $picked.Self.Path) { return $picked.Self.Path }
    } catch { Write-Warning '无法打开选择窗口，请手动输入路径。' }
    $answer = Read-Host "请输入安装目录（回车使用建议位置，q 取消）"
    if ($answer -eq 'q') { return '' }
    if ([string]::IsNullOrWhiteSpace($answer)) { return $suggest }
    return $answer
}

function Find-BasePython {
    $choices = @()
    if ($env:FAKERUN_PYTHON) { $choices += @{exe=$env:FAKERUN_PYTHON; flags=@()} }
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        foreach ($ver in '3.13','3.12','3.11','3.10','3.14') {
            $choices += @{exe='py.exe'; flags=@("-$ver")}
        }
    }
    $choices += @{exe='python.exe'; flags=@()}
    foreach ($c in $choices) {
        try {
            $flags = $c.flags
            $found = & $c.exe @flags -I -c "import sys,venv; assert sys.version_info >= (3,10) and sys.maxsize > 2**32; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $found -and (Test-Path -LiteralPath $found)) { return $found }
        } catch { continue }
    }
    throw '源码安装需要 64 位 Python 3.10+，建议安装 Python 3.13 并勾选 Add to PATH，或直接使用离线安装包。'
}

function Install-Dependencies([string]$python, [string]$requirements) {
    $indexes = @('https://pypi.org/simple', 'https://pypi.tuna.tsinghua.edu.cn/simple')
    if ($env:FAKERUN_PIP_INDEX) { $indexes = @($env:FAKERUN_PIP_INDEX) }
    foreach ($index in $indexes) {
        & $python -m pip install --disable-pip-version-check --timeout 20 --retries 1 --prefer-binary --progress-bar off -i $index -r $requirements | Out-Host
        if ($LASTEXITCODE -eq 0) { return $true }
        Write-Warning "安装 $requirements 出错，请查看上面的 pip 信息。"
    }
    return $false
}

function Copy-AppFolder([string]$item, [switch]$Preserve) {
    $src = Join-Path $root $item
    $dst = Join-Path $Target $item
    $opts = @('/E','/XJ','/R:1','/W:1','/NFL','/NDL','/NJH','/NJS','/NP','/XD','__pycache__','.git','build','.gradle','platform-tools')
    if ($Preserve) { $opts += @('/XC','/XN','/XO') }
    & robocopy.exe $src $dst @opts | Out-Host
    if ($LASTEXITCODE -ge 8) { throw "复制 $item 失败，robocopy 返回 $LASTEXITCODE" }
}

function Get-PlatformTools {
    $local = Join-Path $Target 'tools\platform-tools\adb.exe'
    if (Test-Path -LiteralPath $local -PathType Leaf) { return $local }
    $src = Join-Path $payload 'platform-tools'
    $dst = Split-Path -Parent $local
    if (Test-Path -LiteralPath "$src\adb.exe") {
        Copy-Item -LiteralPath $src -Destination $dst -Recurse
        return $local
    }
    $existing = Get-Command adb.exe -ErrorAction SilentlyContinue
    if ($existing) { return $existing.Source }
    if ($offline) { throw '离线包缺少 platform-tools，请重新解压。' }
    Write-Host '正在下载 Android Platform Tools ...'
    $zip = Join-Path $stage 'adb.zip'
    $url = 'https://dl.google.com/android/repository/platform-tools-latest-windows.zip'
    if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
        & curl.exe -fsSL --connect-timeout 12 --max-time 120 -o $zip $url
        if ($LASTEXITCODE) { throw "下载 adb 失败（curl $LASTEXITCODE）" }
    } else {
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing -TimeoutSec 120
    }
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $stage)
    [IO.Directory]::Move((Join-Path $stage 'platform-tools'), $dst)
    return $local
}

function Move-RuntimeDirectory([string]$sourcePath, [string]$destinationPath) {
    # Windows may still hold a runtime DLL briefly after the Python self-check exits.
    for ($attempt = 0; $attempt -lt 12; $attempt++) {
        try {
            [IO.Directory]::Move($sourcePath, $destinationPath)
            return
        } catch [IO.IOException], [UnauthorizedAccessException] {
            if ($attempt -eq 11 -or [IO.Directory]::Exists($destinationPath)) { throw }
            Start-Sleep -Milliseconds 350
        }
    }
}

function Get-InstallerSha256([string]$file) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($file)
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') }
    finally { $stream.Dispose(); $sha.Dispose() }
}

function Remove-ObsoleteSamples {
    # 历史发布包里的两份原始样例（CRLF / LF）。保留任何修改过的文件。
    $routes = Join-Path $Target 'routes'
    $legacy = Join-Path $routes 'legacy'
    foreach ($folder in $routes,$legacy) {
        if (-not [IO.Directory]::Exists($folder) -or
            ([IO.File]::GetAttributes($folder) -band [IO.FileAttributes]::ReparsePoint)) { return }
    }
    $hashes = @{
        'dlut-dev-campus-3km.kml' = @('fecafeb1a55c458b29f490e12ed68a2e95a9bfb99cea284041413c57a9525b28',
                                     '77421ec025b95abb87fd6e1fedf8e1d86bb22a16594caf85cf535a12ebe8fa64')
        'dlut-main-campus-3km.kml' = @('ee510dc9d08d03e70cbe8489564175492fbc0839d9ac96e26bcca0e382bc783c',
                                      '0fd788abaeecbd9a00747dbcb74dd867a691ba4a159cf2138aeac619e97d4cf0')
    }
    foreach ($name in $hashes.Keys) {
        $file = Join-Path $legacy $name
        if ([IO.File]::Exists($file) -and
            -not ([IO.File]::GetAttributes($file) -band [IO.FileAttributes]::ReparsePoint) -and
            $hashes[$name] -contains (Get-InstallerSha256 $file)) {
            Remove-Item -LiteralPath $file
            Write-Host "已移除旧版内置样例 $name"
        }
    }
}

function Install-AndroidApp([string]$adb) {
    $devices = & $adb devices
    if ($LASTEXITCODE) { throw "adb devices 失败（$LASTEXITCODE）" }
    $serials = @($devices | ForEach-Object { if ($_ -match '^(\S+)\s+device\s*$') { $Matches[1] } })
    if ($serials.Count -ne 1) {
        Write-Host '请只连接一台已授权的安卓设备再运行向导，即可补装 App。'
        return
    }
    $serial = $serials[0]
    Write-Host "正在给 $serial 安装 FakeGPS ..."
    $result = & $adb -s $serial install -r (Join-Path $Target 'dist\fakegps-debug.apk')
    if ($LASTEXITCODE -or -not ($result -match '^\s*Success\s*$')) { throw "安装 APK 失败。$result" }
    $package = & $adb -s $serial shell dumpsys package com.langqi.fakegps
    if ($LASTEXITCODE -or -not ($package -match '\bversionCode=4\b') -or
            -not ($package -match '\bversionName=1\.0\.5\s*$')) {
        throw '未能在手机上确认 FakeGPS v1.0.5，请检查设备连接及手机上的安装提示。'
    }
    Write-Host '已安装电脑控制版 FakeGPS v1.0.5。请打开它授予精确位置权限，并在开发者选项中选择它作为模拟位置应用。'
    return $true
}

try {
    try { Start-Transcript -LiteralPath $log | Out-Null; $transcribing = $true }
    catch { Write-Warning '未能创建安装日志。' }
    Write-Host 'FakeRun Hub 安装向导' -ForegroundColor Cyan
    if ($interactive) { $Target = Select-InstallDirectory }
    if (-not $Target) { Write-Host '已取消安装。'; exit 0 }
    $Target = [IO.Path]::GetFullPath($Target.Trim().Trim('"')).TrimEnd('\')
    $drive = [IO.Path]::GetPathRoot($Target + '\')
    if ($interactive -and [IO.Directory]::Exists($drive) -and ($Target -eq $drive.TrimEnd('\') -or
        ([IO.Directory]::Exists($Target) -and -not (Test-Path -LiteralPath "$Target\server.py") -and
         (Get-ChildItem -LiteralPath $Target -Force | Select-Object -First 1)))) {
        $Target = [IO.Path]::Combine($Target + '\', 'FakeRunHub')
        Write-Host "将在所选位置使用子目录 $Target"
    }
    if ($Target -eq $drive.TrimEnd('\') -or -not [IO.Directory]::Exists($drive)) {
        throw '请选择有效磁盘上的独立文件夹，不能直接选盘符。'
    }
    $cmp = [StringComparison]::OrdinalIgnoreCase
    $inPlace = $offline -and $Target -eq $root
    if (-not $inPlace -and (($Target + '\').StartsWith($root + '\', $cmp) -or ($root + '\').StartsWith($Target + '\', $cmp))) {
        throw '请选择独立安装目录。离线包也可以直接选择解压目录本身。'
    }
    if (-not $inPlace -and [IO.Directory]::Exists($Target) -and (Get-ChildItem -LiteralPath $Target -Force | Select-Object -First 1)) {
        $known = (Test-Path -LiteralPath "$Target\server.py") -and (Test-Path -LiteralPath "$Target\fakerun\engine.py")
        if (-not $known) { throw '该文件夹非空且不是已有的安装目录，请选择一个空文件夹。' }
        if (-not $Force) {
            if (-not $interactive) { throw '升级已有安装请指定 -Force。' }
            if ((Read-Host '请先关闭程序。将保留配置与路线并更新程序，输入 y 继续') -ne 'y') { exit 0 }
        }
    }
    Write-Host "[1/5] 安装到 $Target"
    [IO.Directory]::CreateDirectory($Target) | Out-Null
    $stage = Join-Path $Target ('.install-' + [guid]::NewGuid().ToString('N').Substring(0,8))
    [IO.Directory]::CreateDirectory($stage) | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    Write-Host '[2/5] 准备独立 Python 环境'
    if ($offline) {
        $archive = Join-Path $payload 'runtime.zip'
        if (-not [IO.File]::Exists($archive) -or -not [IO.File]::Exists("$archive.sha256")) {
            throw '离线包不完整，缺少 payload 中的运行环境或校验文件。请完整解压 ZIP。'
        }
        $expected = (Get-Content -LiteralPath "$archive.sha256" -Raw).Trim()
        $actual = Get-InstallerSha256 $archive
        if ($actual -ne $expected) { throw '离线运行环境校验失败，请重新解压安装包。' }
        [IO.Compression.ZipFile]::ExtractToDirectory($archive, "$stage\runtime")
        $python = "$stage\runtime\python.exe"
    } elseif (Test-Path -LiteralPath "$Target\runtime\python.exe") {
        $python = "$Target\runtime\python.exe"
    } else {
        $base = Find-BasePython
        Write-Host "使用 $base 创建 venv"
        & $base -I -m venv "$Target\venv"
        if ($LASTEXITCODE) { throw '创建 venv 失败。请检查 Python 和磁盘空间。' }
        $python = "$Target\venv\Scripts\python.exe"
        if (-not (Install-Dependencies $python "$root\requirements-core.txt")) { throw '核心依赖未安装成功，请检查网络或使用离线包。' }
        if (-not (Install-Dependencies $python "$root\requirements.txt")) { Write-Warning 'iOS 依赖未装好，仍可使用预览和安卓。' }
    }
    Write-Host '[3/5] 复制程序并验证启动'
    if (-not $inPlace) {
        foreach ($name in 'server.py','README.md','requirements.txt','requirements-core.txt','LICENSE','一键启动.bat','预览模式.bat','config.yaml') {
            if ($name -eq 'config.yaml' -and (Test-Path -LiteralPath "$Target\$name")) { continue }
            Copy-Item -LiteralPath "$root\$name" -Destination "$Target\$name" -Force
        }
        foreach ($name in 'fakerun','web','scripts','tests','tools') { Copy-AppFolder $name }
        Copy-AppFolder 'routes' -Preserve
        [IO.Directory]::CreateDirectory("$Target\dist") | Out-Null
        Copy-Item -LiteralPath "$root\dist\fakegps-debug.apk" -Destination "$Target\dist\fakegps-debug.apk" -Force
    }
    Copy-Item -LiteralPath "$Target\一键启动.bat" -Destination "$Target\启动.bat" -Force
    Push-Location -LiteralPath $Target
    try {
        & $python -s -X utf8 -c "import sys; sys.path.insert(0,'.'); import server; app=server.create_app(True); app.state.store.get('bupt-main'); app.state.store.get('bupt-shahe')"
        if ($LASTEXITCODE) { throw '程序启动自检失败，详见上方错误。' }
        & $python -s -X utf8 -c "from pymobiledevice3.lockdown import create_using_usbmux; from pymobiledevice3.services.dvt.instruments.location_simulation import LocationSimulation"
        if ($LASTEXITCODE) {
            if ($offline) { throw '离线包 iOS 依赖校验失败。' }
            Write-Warning 'iOS 依赖不可用，暂时只能使用安卓或预览。'
        }
    } finally { Pop-Location }
    if ($offline) {
        $old = "$Target\runtime"
        if ([IO.Directory]::Exists($old)) { Move-RuntimeDirectory $old "$stage\previous" }
        try { Move-RuntimeDirectory "$stage\runtime" $old }
        catch {
            if ([IO.Directory]::Exists("$stage\previous")) { Move-RuntimeDirectory "$stage\previous" $old }
            throw
        }
    }
    try { Remove-ObsoleteSamples } catch { Write-Warning "旧版静态样例未清理。$($_.Exception.Message)" }
    Write-Host '[4/5] 检查安卓工具'
    $androidInstalled = $false
    try {
        $adbPath = Get-PlatformTools
        & $adbPath version | Select-Object -First 1
        if ($LASTEXITCODE) { throw 'adb 无法运行。' }
        if (-not $SkipDevice) { $androidInstalled = Install-AndroidApp $adbPath }
    } catch { Write-Warning "安卓部分未完成。$($_.Exception.Message)" }
    Write-Host '[5/5] 创建启动入口'
    if (-not $NoShortcut) {
        try {
            $link = Join-Path ([Environment]::GetFolderPath('Desktop')) 'FakeRun Hub.lnk'
            $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
            $shortcut.TargetPath = "$Target\启动.bat"
            $shortcut.WorkingDirectory = $Target
            $shortcut.Save()
            Write-Host "桌面快捷方式已创建 $link"
        } catch { Write-Warning "创建桌面快捷方式失败。$($_.Exception.Message)" }
    }
    try {
        $marker = Join-Path $root '.install-dir'
        if ($inPlace) {
            if ([IO.File]::Exists($marker)) { [IO.File]::Delete($marker) }
        } else {
            [IO.File]::WriteAllText($marker, $Target, [Text.UTF8Encoding]::new($false))
        }
    } catch { Write-Warning "无法记录安装位置，请从 $Target\启动.bat 启动。" }
    Write-Host "电脑端安装完成。双击 $Target\启动.bat 启动，或双击 预览模式.bat 体验。" -ForegroundColor Green
    if (-not $SkipDevice -and -not $androidInstalled) {
        Write-Warning '手机端未完成更新。请使用配套 APK 获取完整核验功能。只连接一台已授权设备再运行向导，或安装 dist\fakegps-debug.apk。'
    }
    exit 0
} catch {
    Write-Host "安装失败。$($_.Exception.Message)" -ForegroundColor Red
    Write-Host $_.ScriptStackTrace
    exit 1
} finally {
    if ($stage -and [IO.Directory]::Exists($stage) -and [IO.Path]::GetDirectoryName($stage) -eq $Target) {
        if ((Test-Path -LiteralPath "$stage\previous") -and -not (Test-Path -LiteralPath "$Target\runtime")) {
            Write-Warning "原运行环境保留在 $stage\previous"
        } else {
            Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    if ($transcribing) { Write-Host "安装日志 $log"; Stop-Transcript | Out-Null }
}
