@echo off
setlocal EnableExtensions
cd /d "%~dp0"
chcp 65001 >nul
title Install Telegram Bot
echo ========================================
echo       INSTALL TELEGRAM BOT
echo ========================================
echo.

set "PY_EXE="
call :detect_python
if defined PY_EXE goto :run

echo Python 3.11+ not found.
echo Downloading Python 3.11.9...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe' -OutFile ($env:TEMP + '\python_installer.exe') } catch { exit 1 }"
if errorlevel 1 goto :download_error

echo Installing Python 3.11.9 (for current user, no admin rights)...
"%TEMP%\python_installer.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1
if errorlevel 1 goto :install_error
del "%TEMP%\python_installer.exe" >nul 2>&1

call :refresh_path
call :detect_python
if not defined PY_EXE goto :python_error

:run
echo Python: %PY_EXE%
echo.
"%PY_EXE%" "%~dp0install_bot.py" %*
if errorlevel 1 goto :install_failed

echo.
echo ========================================
echo INSTALLATION COMPLETE
echo ========================================
echo.
echo Edit bot\.env: set BOT_TOKEN and ADMIN_PASSWORD.
echo Existing bot\.env is never modified.
echo Run: start_bot.bat
echo.
pause
exit /b 0

:download_error
echo ERROR: Failed to download Python 3.11.9
echo Download manually: https://www.python.org/downloads/
pause
exit /b 1

:install_error
del "%TEMP%\python_installer.exe" >nul 2>&1
echo ERROR: Failed to install Python 3.11.9
echo Install Python 3.11+ manually and run this script again.
pause
exit /b 1

:python_error
echo ERROR: Python 3.11+ still not found after installation.
echo Close this window, open a new one and run install_bot.bat again.
pause
exit /b 1

:install_failed
echo.
echo INSTALLATION FAILED. See errors above.
pause
exit /b 1

:detect_python
set "PY_EXE="
for /f "delims=" %%P in ('where python 2^>nul') do (
    call :try_python "%%P"
    if defined PY_EXE exit /b 0
)
for /f "delims=" %%P in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do (
    call :try_python "%%P"
)
if defined PY_EXE exit /b 0
for %%D in (
    "%LOCALAPPDATA%\Programs\Python\Python3*\python.exe"
    "%ProgramFiles%\Python3*\python.exe"
    "C:\Python3*\python.exe"
) do (
    if exist "%%~D" call :try_python "%%~D"
)
exit /b 0

:try_python
if defined PY_EXE exit /b 0
REM The Store alias python.exe returns 0 and prints nothing,
REM so the exit code alone is not enough - require a real 3.11+ version.
set "PY_VER_FILE=%TEMP%\uris_py_version.txt"
"%~1" -c "import sys; print('URISPY', sys.version_info[0], sys.version_info[1])" > "%PY_VER_FILE%" 2>nul
set "PY_VER="
set /p PY_VER=<"%PY_VER_FILE%"
del "%PY_VER_FILE%" >nul 2>&1
for /f "tokens=1,2,3" %%A in ("%PY_VER%") do (
    if "%%A"=="URISPY" if %%B GTR 3 set "PY_EXE=%~1"
    if "%%A"=="URISPY" if %%B EQU 3 if %%C GEQ 11 set "PY_EXE=%~1"
)
exit /b 0

:refresh_path
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%P;%PATH%"
exit /b 0
