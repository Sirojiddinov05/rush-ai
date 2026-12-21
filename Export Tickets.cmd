@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    echo First run "Setup Rush AI.cmd" in this folder.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" rush_export_tickets.py %*
set "result=%errorlevel%"
popd
pause
exit /b %result%
