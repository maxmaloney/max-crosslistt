@echo off
rem Signs this PC's Max Crosslist server in to your ChatGPT plan. Start the server first (start-server.bat).
cd /d "%~dp0backend"
for /f "tokens=1,* delims==" %%a in ('findstr /b "APP_API_TOKEN=" .env') do set MAXCROSSLIST_TOKEN=%%b
.venv\Scripts\python tools\chatgpt_signin.py --server http://127.0.0.1:8000
pause
