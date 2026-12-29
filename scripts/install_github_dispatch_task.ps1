param(
    [string]$TaskName = "ValueInvestGitHubDispatch",
    [string[]]$Times = @("18:30", "18:50", "19:30", "20:30")
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$runner = Join-Path $root "scripts\dispatch_github_monitor.ps1"
if (-not (Test-Path -LiteralPath $runner)) { throw "Dispatcher not found: $runner" }
$arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arguments -WorkingDirectory $root
$triggers = @($Times | ForEach-Object { New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $_ })
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings -Description "Wake the cloud valuation monitor at reliable local times; no email content or token stored in the task" -Force | Out-Null
Write-Output "Registered ${TaskName}: Monday-Friday at $($Times -join ', ') (Windows local time)."
