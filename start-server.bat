@echo off
rem Starts the Max Crosslist server on this PC. Double-click to run.
cd /d "%~dp0backend"
if not exist .venv\Scripts\python.exe (
  echo Setting up for the first time, this takes a minute...
  python -m venv .venv || goto :fail
  .venv\Scripts\python -m pip install -q -r requirements.txt || goto :fail
)
.venv\Scripts\python tools\start_local.py
pause
exit /b
:fail
echo.
echo Setup failed. Make sure Python 3.12 or newer is installed from python.org.
pause
