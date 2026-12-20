@echo off
setlocal enabledelayedexpansion
title Zypher Code AI Voice Assistant

set "ROOT=%~dp0.."
set "BACKEND=%ROOT%\backend"
set "FRONTEND=%ROOT%\frontend"

echo.
echo   ==========================================
echo     Zypher Code AI Voice Assistant
echo   ==========================================
echo.

where py >nul 2>nul
if %errorlevel%==0 (
    set "PY_CMD=py -3"
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set "PY_CMD=python"
    ) else (
        echo [ERROR] Python 3.11+ not found. Install from https://www.python.org/downloads/
        pause
        exit /b 1
    )
)

where npm >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Node.js / npm not found. Install from https://nodejs.org/
    pause
    exit /b 1
)

cd /d "%BACKEND%"
if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating Python virtual environment...
    %PY_CMD% -m venv .venv
    if %errorlevel% neq 0 exit /b 1
)

echo [2/4] Checking backend dependencies (including Floating Dot and offline voice)...
call ".venv\Scripts\python.exe" -m pip install -r requirements.txt -q
if %errorlevel% neq 0 exit /b 1

if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo [INFO] Created backend\.env (defaults to 100%% Offline Mode).
)

cd /d "%FRONTEND%"
if not exist "node_modules" (
    echo [3/4] Installing frontend dependencies...
    call npm.cmd install
    if %errorlevel% neq 0 exit /b 1
) else (
    echo [3/4] Frontend dependencies ready.
)

echo [4/4] Launching Zypher Code AI Voice Assistant...
start "JarvisOS Backend" cmd /k "cd /d "%BACKEND%" && .venv\Scripts\python.exe main.py"
start "JarvisOS Frontend" cmd /k "cd /d "%FRONTEND%" && npm.cmd run dev"

timeout /t 3 /nobreak >nul
start "" "http://localhost:5173"

echo.
echo   Zypher Code AI Voice Assistant is running at http://localhost:5173
echo   - Floating Companion Dot appears in the corner (click to talk, double-click for chat).
echo   - Hotkeys: Ctrl+Shift+Space (toggle voice) | Esc x 2 (emergency stop).
echo.
endlocal
