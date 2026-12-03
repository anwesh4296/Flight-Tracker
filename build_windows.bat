@echo off
REM Builds "Flight Tracker.exe" into the dist folder.
REM Double-click this file, or run it from a Command Prompt in this folder.
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.12 from python.org, tick "Add python.exe to PATH", then run this again.
  pause
  exit /b 1
)

if not exist .venv (
  echo Creating a private Python environment...
  py -3.12 -m venv .venv 2>nul || py -3 -m venv .venv
)
call .venv\Scripts\activate.bat

echo Installing libraries...
python -m pip install --no-cache-dir --upgrade pip >nul
python -m pip install --no-cache-dir -r requirements.txt pyinstaller
if errorlevel 1 goto :fail

tasklist /FI "IMAGENAME eq Flight Tracker.exe" 2>nul | find /I "Flight Tracker.exe" >nul
if not errorlevel 1 (
  echo Flight Tracker is still running, so it can't be replaced.
  echo Right-click its icon near the clock, choose Quit, then run this again.
  pause
  exit /b 1
)

echo Building the app...
pyinstaller --noconfirm --clean flight_tracker.spec
if errorlevel 1 goto :fail

echo.
echo Done. Your app is in:  dist\Flight Tracker\Flight Tracker.exe
echo Keep the whole "Flight Tracker" folder together; you can pin the .exe to Start or the taskbar.
pause
exit /b 0

:fail
echo.
echo The build failed. Scroll up for the first error message.
pause
exit /b 1
