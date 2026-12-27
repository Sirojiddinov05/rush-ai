@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if exist ".venv\Scripts\pythonw.exe" if exist ".venv\Lib\site-packages\playwright" goto open
if exist ".venv\Scripts\python.exe" goto deps
echo First start: installing Rush AI. This takes a few minutes.
py -3.13 -m venv .venv && goto deps
python -c "import sys; sys.exit(sys.version_info[:2] != (3, 13))" && python -m venv .venv && goto deps
echo Install Python 3.13 64-bit from python.org for Windows, then open this file again.
goto failed
:deps
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
".venv\Scripts\python.exe" -m playwright install chromium || goto failed
".venv\Scripts\python.exe" -c "import openai, keyring, rapidfuzz, rush_agent_v10_115 as a; from playwright.sync_api import sync_playwright; p=sync_playwright().start(); b=p.chromium.launch(); b.close(); p.stop(); assert len(a.rush_preview_templates())==118" || goto failed
:open
start "" ".venv\Scripts\pythonw.exe" rush_menu.py
popd
exit /b 0
:failed
echo Setup did not finish. See the message above, then open this file again.
popd
pause
exit /b 1
