@echo off
REM Runs the app without packaging it (useful while making changes).
REM Add "mock" to try it with made-up prices:   run_from_source.bat mock
setlocal
cd /d "%~dp0"
if not exist .venv (
  py -3.12 -m venv .venv 2>nul || py -3 -m venv .venv
  call .venv\Scripts\activate.bat
  pip install -r requirements.txt
) else (
  call .venv\Scripts\activate.bat
)
if /i "%1"=="mock" (
  set FLIGHT_TRACKER_MOCK=1
  set FLIGHT_TRACKER_DB=%~dp0demo.db
)
python app.py
