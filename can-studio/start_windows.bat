@echo off
REM Karma CAN Studio - Windows launcher
cd /d "%~dp0"
if not exist .venv (
  echo First run: creating Python environment, please wait...
  py -3 -m venv .venv || python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python run.py
if errorlevel 1 pause
