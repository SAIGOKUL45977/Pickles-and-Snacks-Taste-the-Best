@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Creating your private Python environment...
  py -3.12 -m venv .venv 2>nul
  if errorlevel 1 python -m venv .venv
  if errorlevel 1 goto :fail
)
"%PY%" -c "import sys,struct; sys.exit(0 if sys.version_info[:2]==(3,12) and struct.calcsize('P')==8 else 1)"
if errorlevel 1 (
  echo This build needs Python 3.12 64-bit. See README.md.
  goto :fail
)
if not exist ".venv\jaadi-04-launcher-ready" (
  echo Installing the local app and PostgreSQL. Internet required once.
  "%PY%" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
  if errorlevel 1 goto :fail
  "%PY%" -m pip check
  if errorlevel 1 goto :fail
  echo ready>".venv\jaadi-04-launcher-ready"
)
"%PY%" -u app_local.py --choose-payment
if errorlevel 1 goto :fail

exit /b 0
:fail
echo Unable to complete the requested action. See the first error above.
pause
exit /b 1
