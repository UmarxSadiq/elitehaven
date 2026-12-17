@echo off
setlocal
cd /d "%~dp0"

title Blissful Abodes Hotel Booking System
echo ====================================================
echo   Blissful Abodes Hotel Booking System - Launcher
echo ====================================================
echo.

REM 1. Create .env from .env.example on first run if missing
if not exist ".env" (
    if exist ".env.example" (
        echo [Setup] Creating .env from .env.example...
        copy /Y ".env.example" ".env" >nul
    )
)

REM 2. Check that Python is available
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python was not found in PATH.
    echo Please install Python 3.10+ from https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

REM 3. Create virtual environment and install packages on first run
if not exist "venv\Scripts\python.exe" (
    echo [Setup] Creating virtual environment ^(first-time setup^)...
    python -m venv venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
    echo [Setup] Installing dependencies from requirements.txt...
    "venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies.
        pause
        exit /b 1
    )
) else (
    "venv\Scripts\python.exe" -c "import flask, boto3, dotenv" >nul 2>&1
    if errorlevel 1 (
        echo [Setup] Installing missing dependencies from requirements.txt...
        "venv\Scripts\python.exe" -m pip install -r requirements.txt
        if errorlevel 1 (
            echo [ERROR] Failed to install dependencies.
            pause
            exit /b 1
        )
    )
)

echo.
echo [Starting] Launching Flask server at http://127.0.0.1:5000
echo [Info] Press CTRL+C in this window to stop the server.
echo.

REM Open the browser after 2 seconds so Flask has time to bind port 5000
start "" /b cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:5000"

"venv\Scripts\python.exe" app.py

echo.
echo [Stopped] Server exited.
pause
