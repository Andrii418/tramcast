@echo off
rem Double-click to run TramCast. The first start installs the packages.
cd /d "%~dp0"
rem "py" is the official launcher. "python" can be an empty Microsoft Store shortcut.
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if not exist .venv\Scripts\python.exe python -m venv .venv
if not exist .venv\Scripts\python.exe goto failed
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt || goto failed
echo.
echo TramCast: http://localhost:8000
echo Keep this window open to collect data. Press Ctrl+C to stop.
echo.
start "" http://localhost:8000
.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
goto end
:failed
echo Could not install the packages. Check that Python 3.12 or newer is installed.
:end
pause
