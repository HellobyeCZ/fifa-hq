@echo off
rem Starts FIFA HQ on Windows. Stop with Ctrl+C.
cd /d "%~dp0"

set PY=python
where py >nul 2>nul && set PY=py -3

if not exist .venv\Scripts\python.exe (
  echo First run: setting up, takes a minute...
  %PY% -m venv .venv || goto nopython
)
.venv\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt
.venv\Scripts\python -m app.main
pause
exit /b

:nopython
echo FIFA HQ needs Python 3.10 or newer.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH", then run this again.
pause
