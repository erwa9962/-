param(
    [string]$Repository = "erwa9962/-",
    [string]$Workflow = "daily-valuation-monitor.yml",
    [string]$Ref = "main"
)

# Trigger the cloud workflow at the right local time. GitHub-hosted cron can be
# delayed by hours; this script only uses the already-logged-in Git credential
# helper and never stores or prints the token.
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$logDir = Join-Path $root "logs"; New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "github_dispatch.log"
$stamp = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss zzz")
$oldPrompt = $env:GIT_TERMINAL_PROMPT
try {
    $env:GIT_TERMINAL_PROMPT = "0"
    $credential = @("protocol=https", "host=github.com", "") -join "`n" | git credential fill 2>$null
    $token = (($credential | Where-Object { $_ -match '^password=' }) -replace '^password=', '')
    if (-not $token) { throw "GitHub credential helper returned no token" }
    $headers = @{
        Authorization = "Bearer $token"
        Accept = "application/vnd.github+json"
        "X-GitHub-Api-Version" = "2022-11-28"
    }
    $uri = "https://api.github.com/repos/$Repository/actions/workflows/$Workflow/dispatches"
    $payload = @{ ref = $Ref; inputs = @{ dry_run = "false"; force_send = "false" } } | ConvertTo-Json -Compress
    $response = Invoke-WebRequest -Method Post -Uri $uri -Headers $headers -Body $payload -ContentType "application/json" -TimeoutSec 40
    Add-Content -LiteralPath $log -Encoding utf8 -Value "$stamp dispatched HTTP $($response.StatusCode)"
    exit 0
} catch {
    Add-Content -LiteralPath $log -Encoding utf8 -Value "$stamp FAILED $($_.Exception.Message)"
    exit 1
} finally {
    $env:GIT_TERMINAL_PROMPT = $oldPrompt
}
