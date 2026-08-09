@echo off
REM Repeatable Windows build for Voice Dictation.
REM
REM NOT executed during development (TASK-315): no Windows host was available.
REM This script has never been run; treat its first execution as unverified.
REM
REM Produces dist\VoiceDictation\ (a folder the app runs from with no Python
REM installed), then optionally an installer if Inno Setup is present.

setlocal
cd /d "%~dp0\.."

if not exist venv (
    echo Creating the build environment...
    python -m venv venv || goto :failed
)

call venv\Scripts\activate.bat || goto :failed

echo Installing dependencies...
python -m pip install --upgrade pip || goto :failed
python -m pip install -r requirements.txt || goto :failed
python -m pip install pyinstaller pystray Pillow pywin32 || goto :failed

echo Running the test suite...
python -m pytest -q || goto :failed

echo Cleaning previous build output...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo Building...
pyinstaller packaging\voice-dictation.spec --noconfirm || goto :failed

echo.
echo Build complete: dist\VoiceDictation\VoiceDictation.exe

where iscc >nul 2>nul
if %errorlevel%==0 (
    echo Building the installer...
    iscc packaging\installer.iss || goto :failed
    echo Installer written to dist\installer\
) else (
    echo Inno Setup ^(iscc^) was not found on PATH; skipping the installer.
    echo Install it from https://jrsoftware.org/isdl.php to produce one.
)

endlocal
exit /b 0

:failed
echo.
echo BUILD FAILED
endlocal
exit /b 1
