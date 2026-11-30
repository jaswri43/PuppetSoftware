@echo off
rem Flash the Arduino. Arguments pass through, e.g. upload_firmware.bat -Port COM3
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\upload_firmware.ps1" %*
if errorlevel 1 goto upload_failed
echo Starting the live show. Controls: q rest, Enter full show, 1-3 scenes, 4 sleep/wave/mimic, 5 Puppeteer, 6 sliders, 7 automatic show.
if /i "%~1"=="-Port" (
  call "%~dp0run.bat" --backend serial --port "%~2"
) else (
  call "%~dp0run.bat" --backend serial
)
set "APP_EXIT=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %APP_EXIT%

:upload_failed
if "%~1"=="" pause
exit /b 1
