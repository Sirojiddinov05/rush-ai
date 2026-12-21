@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    echo First run "Setup Rush AI.cmd" in this folder.
    pause
    exit /b 1
)
echo Rush AI evals: real OpenAI requests, about 2-7 per case. Nothing is sent to Rush or Telegram.
".venv\Scripts\python.exe" rush_evals.py %*
set "result=%errorlevel%"
popd
pause
exit /b %result%
