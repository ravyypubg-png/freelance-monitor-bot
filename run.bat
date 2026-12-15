@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto check_env

echo [1/2] Creating virtual environment and installing dependencies...
python -m venv .venv
if errorlevel 1 goto install_failed
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto install_failed

:check_env
if exist ".env" goto run_bot
echo File .env not found. Copy .env.example to .env and set BOT_TOKEN.
pause
exit /b 1

:run_bot
echo [2/2] Starting bot. Press Ctrl+C to stop.
".venv\Scripts\python.exe" -X utf8 bot.py
pause
exit /b 0

:install_failed
echo Failed to install dependencies. Check Python and internet connection.
pause
exit /b 1
