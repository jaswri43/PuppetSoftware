@echo off
rem Flash the Arduino. Arguments pass through, e.g. upload_firmware.bat -Port COM3
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0upload_firmware.ps1" %*
if "%~1"=="" pause
