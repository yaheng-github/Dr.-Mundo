@echo off
chcp 65001 >nul

:: iPhone 建隧道需要管理员权限：不是管理员就弹窗提权
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo 需要管理员权限，正在弹出授权窗口，请在弹窗里点「是」...
    > "%TEMP%\fakerun_elev.vbs" echo CreateObject("Shell.Application").ShellExecute "%~f0", "", "", "runas", 1
    wscript "%TEMP%\fakerun_elev.vbs"
    exit /b
)

cd /d "%~dp0"

:: 选 Python：一键安装记下的 > 环境变量 > 本机 run 环境 > 系统 python
set "PY=python"
if exist ".python-path" set /p PY=<".python-path"
if defined FAKERUN_PYTHON set "PY=%FAKERUN_PYTHON%"
if not exist ".python-path" if exist "C:\wangyaheng\Software\Anaconda\envs\run\python.exe" set "PY=C:\wangyaheng\Software\Anaconda\envs\run\python.exe"

echo ====================================
echo   FakeRun Hub 启动中，浏览器会自动打开
echo   只想看界面不连手机：加 --dry-run
echo ====================================
"%PY%" server.py %*
pause