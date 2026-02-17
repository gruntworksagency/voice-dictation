@echo off
echo =========================================
echo Voice Dictation Tool - Windows Setup
echo =========================================
echo.

echo Checking permissions...
net session >nul 2>&1
if %errorLevel% == 0 (
    echo Running with administrator privileges.
) else (
    echo WARNING: Not running as administrator.
    echo Some apps will not receive text input.
    pause
)

echo.
echo Step 1: Checking Python installation...
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH
    echo Please install Python 3.8+ from https://python.org
    pause
    exit /b 1
)
python --version

echo.
echo Step 2: Creating virtual environment...
if exist venv (
    echo Virtual environment already exists
) else (
    python -m venv venv
    echo Created virtual environment
)

echo.
echo Step 3: Activating virtual environment...
call venv\Scripts\activate.bat

echo.
echo Step 4: Installing dependencies...
echo This may take several minutes...
pip install --upgrade pip
pip install -r requirements.txt

echo.
echo =========================================
echo Setup Complete!
echo =========================================
echo.
echo To run the dictation tool:
echo    python dictation.py
echo.
echo Or from WSL, use:
echo    voice
echo.
pause
