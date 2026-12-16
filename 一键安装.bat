@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %*
set "rc=%errorlevel%"
popd
if "%~1"=="" pause
exit /b %rc%
