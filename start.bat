@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\ready (
  echo First-time setup. This takes a few minutes.
  py -3 -m venv .venv || goto fail
  .venv\Scripts\python -m pip install -q -e . || goto fail
  .venv\Scripts\python -m misete setup || goto fail
  echo ok> .venv\ready
)
.venv\Scripts\python -m misete %*
if errorlevel 1 pause
exit /b
:fail
echo Setup failed. Please check that Python 3.10 or later is installed.
pause
