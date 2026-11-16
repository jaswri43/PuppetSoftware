<#
One-time setup on a Windows laptop. Safe to run again; it skips what's done.

    .\setup.bat              Python environment, packages, pose model, self-test
    .\setup.bat -Firmware    ...plus the Arduino toolchain, and compiles the firmware

Installs Python 3.11 and arduino-cli with winget if they're missing.
#>
param([switch]$Firmware)

# Native commands are checked by exit code; with "Stop", Windows PowerShell 5.1
# would treat any stderr output (pip warnings) as fatal.
$ErrorActionPreference = "Continue"
# This script lives in scripts\; everything below runs from the project folder above it.
$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root

function Step($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "`nSETUP FAILED: $msg" -ForegroundColor Red; exit 1 }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}
function Run($exe, [string[]]$argv) {
    & $exe @argv
    if ($LASTEXITCODE -ne 0) { Fail "$exe $($argv -join ' ') exited with $LASTEXITCODE" }
}

# mediapipe needs Python 3.11 or 3.12.
function Find-Python {
    foreach ($v in "3.11", "3.12") {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $exe = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { return $exe }
        }
    }
    foreach ($cmd in "python", "python3") {
        if (Get-Command $cmd -ErrorAction SilentlyContinue) {
            $ver = & $cmd -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ver -in "3.11", "3.12") {
                return (& $cmd -c "import sys; print(sys.executable)")
            }
        }
    }
    return $null
}

Step "Python 3.11 or 3.12"
$py = Find-Python
if (-not $py) {
    Write-Host "Not found; installing Python 3.11 with winget..."
    winget install --id Python.Python.3.11 -e --source winget --accept-source-agreements --accept-package-agreements
    Refresh-Path
    $py = Find-Python
    if (-not $py) { Fail "Python 3.11 still not found. Install it from python.org (tick 'Add to PATH'), then run setup again." }
}
Write-Host "using $py"

Step "Virtual environment (.venv)"
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) { Run $py @("-m", "venv", ".venv") } else { Write-Host "already exists" }

Step "Python packages"
# Antivirus (e.g. Norton) and some school networks re-sign HTTPS with their own
# certificate, which Windows trusts but pip doesn't. If pip can't connect,
# retry trusting exactly the certificates Windows trusts. (An offline
# `pip install --upgrade pip` still "succeeds", so test with a download.)
$probe = Join-Path $env:TEMP "puppet_pip_probe"
& $venvPy -m pip download pip --no-deps --quiet -d $probe 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "pip couldn't verify the connection; retrying with the certificates Windows trusts..."
    $pem = Join-Path $Root ".venv\windows_roots.pem"
    $sb = New-Object System.Text.StringBuilder
    foreach ($c in Get-ChildItem Cert:\LocalMachine\Root, Cert:\CurrentUser\Root) {
        [void]$sb.AppendLine("-----BEGIN CERTIFICATE-----")
        [void]$sb.AppendLine([Convert]::ToBase64String($c.RawData, "InsertLineBreaks"))
        [void]$sb.AppendLine("-----END CERTIFICATE-----")
    }
    [IO.File]::WriteAllText($pem, $sb.ToString())
    $env:PIP_CERT = $pem
    & $venvPy -m pip download pip --no-deps --quiet -d $probe 2>$null
    if ($LASTEXITCODE -ne 0) { Fail "pip can't reach pypi.org. Check the internet connection (or proxy) and try again." }
}
Remove-Item -Recurse -Force $probe -ErrorAction SilentlyContinue
Run $venvPy @("-m", "pip", "install", "--upgrade", "pip", "--quiet")
Run $venvPy @("-m", "pip", "install", "-e", ".[dev]", "--quiet")

Step "Pose model"
Run $venvPy @("tools/download_model.py")

Step "Self-test"
Run $venvPy @("-m", "pytest", "-q")

if ($Firmware) {
    Step "Arduino toolchain"
    if (-not (Get-Command arduino-cli -ErrorAction SilentlyContinue)) {
        winget install --id ArduinoSA.CLI -e --source winget --accept-source-agreements --accept-package-agreements
        Refresh-Path
        if (-not (Get-Command arduino-cli -ErrorAction SilentlyContinue)) { Fail "arduino-cli didn't install" }
    }
    Run arduino-cli @("core", "update-index")
    Run arduino-cli @("core", "install", "arduino:avr")
    Run arduino-cli @("lib", "install", "Servo", "FastLED@3.9.20")  # FastLED 3.10+ clashes with Servo

    Step "Compile firmware"
    Run arduino-cli @("compile", "--fqbn", "arduino:avr:uno", "firmware/puppet_muscle")
}

Write-Host "`nSetup complete." -ForegroundColor Green
Write-Host "  run.bat                       start the show (webcam, mock backend)"
Write-Host "  run.bat --backend serial      start it on the real rig"
if ($Firmware) { Write-Host "  upload_firmware.bat           flash the Arduino (close run.bat first)" }
else { Write-Host "  setup.bat -Firmware           also set up the Arduino toolchain" }
