@echo off
setlocal EnableExtensions
cd /d "%~dp0"
chcp 65001 >nul
title Start Telegram Bot
echo ========================================
echo        START TELEGRAM BOT
echo ========================================
echo.

set "VENV_DIR="
if exist ".venv\Scripts\python.exe" call :try_venv ".venv"
if not defined VENV_DIR if exist "venv\Scripts\python.exe" call :try_venv "venv"

if not defined VENV_DIR (
    echo ERROR: .venv or venv not found, or its Python is broken.
    echo Run install_bot.bat first.
    pause
    exit /b 1
)
echo Environment: %VENV_DIR%

if not exist .env (
    echo ERROR: .env not found!
    echo Run install_bot.bat first.
    pause
    exit /b 1
)

findstr /R /C:"^BOT_TOKEN=YOUR_BOT_TOKEN_HERE" /C:"^BOT_TOKEN=YOUR_TOKEN_HERE" .env >nul 2>&1
if not errorlevel 1 (
    echo ERROR: Token not replaced in .env!
    echo Open .env and paste your token from @BotFather.
    pause
    exit /b 1
)

findstr /R /C:"^BOT_TOKEN=." .env >nul 2>&1
if errorlevel 1 (
    echo ERROR: BOT_TOKEN is empty in .env!
    pause
    exit /b 1
)

findstr /R /C:"^ADMIN_PASSWORD=." .env >nul 2>&1
if errorlevel 1 (
    echo WARNING: ADMIN_PASSWORD is not set - admin login in UI is unavailable.
)

if not exist Users\docs mkdir Users\docs

echo Starting bot...
echo ========================================
echo.

"%VENV_DIR%\Scripts\python.exe" bot.py

if errorlevel 1 (
    echo.
    echo Bot crashed with an error.
)

echo.
pause
exit /b 0

:try_venv
"%~1\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if not errorlevel 1 set "VENV_DIR=%~1"
exit /b 0
