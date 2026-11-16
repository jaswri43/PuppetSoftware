@echo off
rem Double-click or run from a terminal. Arguments pass through, e.g. setup.bat -Firmware
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %*
if "%~1"=="" pause
