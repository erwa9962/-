param(
    [string]$TaskName = "ValueInvestDailyMonitor",
    [string]$At = "18:30"
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$runner = Join-Path $root "scripts\run_monitor.ps1"
if (-not (Test-Path -LiteralPath $runner)) { throw "Runner not found: $runner" }
$arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arguments -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Description "Refresh index valuations after close and email the daily report" -Force | Out-Null
Write-Output "Registered $TaskName: Monday-Friday at $At (local time). Configure .env.monitor before the first real run."
