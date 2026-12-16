@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launch.ps1" %*
set "rc=%errorlevel%"
popd
if not "%rc%"=="0" (
    echo 启动失败。请检查上方错误，或重新运行一键安装。
    if "%~1"=="" pause
)
exit /b %rc%
