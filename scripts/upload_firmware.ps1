<#
Compile the firmware and flash it to the Arduino Uno. Run setup.bat -Firmware once first.

    .\upload_firmware.bat               finds the Arduino's port
    .\upload_firmware.bat -Port COM3    or name it

Close anything using the port first (run.bat, the bench tools, a serial monitor).
The Windows upload_firmware.bat wrapper starts the live show after a successful upload.
#>
param([string]$Port)

# Native commands are checked by exit code; with "Stop", Windows PowerShell 5.1
# would treat any stderr output (pip warnings) as fatal.
$ErrorActionPreference = "Continue"
# This script lives in scripts\; everything below runs from the project folder above it.
Set-Location (Split-Path $PSScriptRoot -Parent)
# Pick up arduino-cli even if setup installed it after this terminal was opened.
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
            [Environment]::GetEnvironmentVariable("Path", "User")

if (-not (Get-Command arduino-cli -ErrorAction SilentlyContinue)) {
    Write-Host "arduino-cli not found. Run: .\setup.bat -Firmware" -ForegroundColor Red; exit 1
}
if (-not $Port) {
    $Port = & .venv\Scripts\python.exe -c "from puppet.output.backends import find_arduino_port; print(find_arduino_port() or '')"
    if (-not $Port) { Write-Host "No Arduino found. Plug it in, or pass -Port COM3." -ForegroundColor Red; exit 1 }
}
Write-Host "Flashing the Arduino on $Port"
arduino-cli compile --fqbn arduino:avr:uno firmware/puppet_muscle
if ($LASTEXITCODE -ne 0) { exit 1 }
arduino-cli upload -p $Port --fqbn arduino:avr:uno firmware/puppet_muscle
if ($LASTEXITCODE -ne 0) { Write-Host "Upload failed. Is something else using $Port?" -ForegroundColor Red; exit 1 }
Write-Host "Done." -ForegroundColor Green
