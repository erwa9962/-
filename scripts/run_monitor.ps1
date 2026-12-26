param(
    [switch]$DryRun,
    [switch]$Offline,
    [switch]$ForceSend
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = $env:VALUATION_PYTHON
if (-not $python) {
    $candidates = @(
        (Join-Path $root ".venv\Scripts\python.exe"),
        (Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe")
    )
    $python = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if (-not $python) { throw "Python not found. Set VALUATION_PYTHON to a Python 3.12+ executable." }
$logDir = Join-Path $root "logs"; New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$argList = @("-m", "monitor.daily_run")
if ($DryRun) { $argList += "--dry-run" }
if ($Offline) { $argList += "--offline" }
if ($ForceSend) { $argList += "--force-send" }
Push-Location $root
try {
    $logFile = Join-Path $logDir "monitor.log"
    & $python @argList 2>&1 | Tee-Object -FilePath $logFile -Append
    $code = $LASTEXITCODE
} finally { Pop-Location }
exit $code
