@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
 echo Extract both files into the Rush AI folder containing .venv first.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" rush_check_connection.py
pause
