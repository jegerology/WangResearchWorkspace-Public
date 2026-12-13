@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% neq 0 (
  echo Python 3.11 is required for this SOURCE preview.
  pause
  exit /b 1
)
py -3 app.py
pause
