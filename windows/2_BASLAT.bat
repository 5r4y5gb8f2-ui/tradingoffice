@echo off
cd /d "%~dp0\.."
if not exist ".venv\Scripts\pythonw.exe" (
  echo Once 1_KUR.bat calistirilmali.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m app
