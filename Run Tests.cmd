@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    echo First run "Setup Rush AI.cmd" in this folder.
    pause
    exit /b 1
)
set "result=0"
for %%T in (selftest test118 test18) do (
    echo === %%T
    ".venv\Scripts\python.exe" rush_agent_v10_115.py %%T || set "result=1"
)
echo === control center
".venv\Scripts\python.exe" rush_control_center.py selftest || set "result=1"
if "%result%"=="0" (echo All tests passed.) else (echo Some tests FAILED. See the messages above.)
popd
pause
exit /b %result%
