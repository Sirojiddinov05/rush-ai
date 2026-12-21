@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    echo First run "Setup Rush AI.cmd" in this folder.
    pause
    exit /b 1
)
echo Rush AI control center. Keep this window open; close it to stop.
".venv\Scripts\python.exe" rush_control_center.py %*
set "result=%errorlevel%"
popd
pause
exit /b %result%
