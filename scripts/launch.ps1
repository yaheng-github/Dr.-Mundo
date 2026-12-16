# Windows PowerShell 5.1。用 PowerShell 读取安装目录，保留中文、空格和特殊字符。
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$root = Split-Path -Parent $PSScriptRoot
$app = $root
$marker = Join-Path $root '.install-dir'

try {
    if ([IO.File]::Exists($marker)) {
        $installed = [IO.File]::ReadAllText($marker).Trim()
        if (-not [IO.Path]::IsPathRooted($installed) -or
            -not [IO.File]::Exists("$installed\server.py") -or
            -not [IO.File]::Exists("$installed\fakerun\engine.py")) {
            throw '原安装位置已移动或删除。请从新位置的 启动.bat 启动，或重新运行 一键安装.bat。'
        }
        $app = $installed
    } elseif ([IO.Directory]::Exists("$root\payload") -and -not [IO.File]::Exists("$root\runtime\python.exe")) {
        # 第一次直接从离线包启动时，原地展开环境，不创建快捷方式或操作手机。
        # 两次双击可能同时检查到尚无 runtime。只允许一个进程解压。
        $deadline = [DateTime]::UtcNow.AddMinutes(3)
        $lock = $null
        try {
            while (-not $lock) {
                try {
                    $lock = [IO.File]::Open("$root\.prepare.lock", 'OpenOrCreate', 'ReadWrite', 'None')
                } catch [IO.IOException] {
                    if ([DateTime]::UtcNow -ge $deadline) { throw '另一个窗口仍在准备运行环境，请查看该窗口的提示。' }
                    Start-Sleep -Milliseconds 300
                }
            }
            if (-not [IO.File]::Exists("$root\runtime\python.exe")) {
                Write-Host '首次启动，正在准备离线运行环境，请稍候 ...'
                & "$PSScriptRoot\setup.ps1" -Target $root -NoShortcut -SkipDevice -Force
                if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            }
        } finally {
            if ($lock) { $lock.Dispose() }
        }
    }

    $flags = @('-s', '-X', 'utf8')
    if ([IO.File]::Exists("$app\runtime\python.exe")) {
        $python = "$app\runtime\python.exe"
    } elseif ([IO.File]::Exists("$app\venv\Scripts\python.exe")) {
        $python = "$app\venv\Scripts\python.exe"
    } elseif ($app -ne $root -or [IO.Directory]::Exists("$root\payload") -or [IO.File]::Exists("$app\启动.bat")) {
        throw '未找到独立运行环境。请完整解压离线包并运行 一键安装.bat 修复。'
    } else {
        # 仅源码开发模式允许使用本机 Python。
        $flags = @('-X', 'utf8')
        $python = 'python.exe'
        if ([IO.File]::Exists("$app\.python-path")) { $python = [IO.File]::ReadAllText("$app\.python-path").Trim() }
        if ($env:FAKERUN_PYTHON) { $python = $env:FAKERUN_PYTHON }
    }
    Set-Location -LiteralPath $app
    Write-Host "启动位置 $app"
    & $python @flags "$app\server.py" --elevate @args
    exit $LASTEXITCODE
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
