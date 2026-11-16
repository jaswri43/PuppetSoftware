@echo off
rem Start the show. Arguments pass through, e.g. run.bat --backend serial
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Not set up yet. Run .\setup.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m puppet %*
