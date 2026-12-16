@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "PY=python"
if exist ".python-path" set /p PY=<".python-path"
if defined FAKERUN_PYTHON set "PY=%FAKERUN_PYTHON%"
if exist "venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"
if exist "runtime\python.exe" set "PY=runtime\python.exe"
"%PY%" -s -X utf8 server.py --elevate %*
set "rc=%errorlevel%"
popd
if not "%rc%"=="0" (
    echo 启动失败。请检查上方错误，或重新运行一键安装。
    if "%~1"=="" pause
)
exit /b %rc%
