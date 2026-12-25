@echo off
setlocal
cd /d "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -c "import sys; assert sys.version_info >= (3,10)" || goto need
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
if errorlevel 1 goto fail
set "P=.venv\Scripts\python.exe"
"%P%" -c "import numpy, websockets.sync.client" 2>nul
if errorlevel 1 (
 echo Installing dependencies for Crypto AI Brain 0.15.6.4. Internet required...
 "%P%" -m pip install --only-binary=:all: -r requirements.txt
 if errorlevel 1 goto fail
)
"%P%" app.py
if errorlevel 1 goto fail
exit /b
:need
echo Install Python 3.10+ x64 from python.org and enable PATH.
:fail
echo Check internet, Python and port 8765. See error above.
pause
