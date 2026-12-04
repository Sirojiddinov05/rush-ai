@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    echo First run "Setup Rush AI.cmd" in this folder.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" rush_start.py --live
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
