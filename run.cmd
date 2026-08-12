@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>&1
if errorlevel 1 (
  echo Python launcher was not found.
  echo Install Python 3.10 or later, then try again.
  pause
  exit /b 1
)

py -3 -c "import sys, tkinter, openpyxl; assert sys.version_info >= (3, 10)" >nul 2>&1
if errorlevel 1 (
  echo Python 3.10 or later with Tkinter and openpyxl is required.
  echo Run: py -3 -m pip install -r requirements.txt
  pause
  exit /b 1
)

where pyw >nul 2>&1
if errorlevel 1 (
  echo The Python windowed launcher was not found.
  pause
  exit /b 1
)

start "" pyw -3 "%~dp0app.py"
