@echo off
cd /d "%~dp0"
if exist Wang.exe (
  Wang.exe --choose-dir
) else (
  py -3 app.py --choose-dir
)
