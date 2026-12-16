@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
call "%~dp0一键启动.bat" --dry-run %*
set "rc=%errorlevel%"
if not "%rc%"=="0" if "%~1"=="" pause
exit /b %rc%
