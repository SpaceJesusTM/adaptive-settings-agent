. (Join-Path $PSScriptRoot 'gameplan_config.ps1')

$listeners = Get-NetTCPConnection -LocalPort $gameplan.port -State Listen -ErrorAction SilentlyContinue
if (-not $listeners) {
    Write-Host "Port $($gameplan.port) is already free."
    exit 0
}

$failed = $false
foreach ($processId in ($listeners.OwningProcess | Sort-Object -Unique)) {
    Write-Host "Stopping listener PID $processId and its process tree on port $($gameplan.port)."
    & taskkill.exe /PID $processId /T /F
    if ($LASTEXITCODE -ne 0) { $failed = $true }
}
if ($failed) { exit 1 }
Write-Host "Stopped GamePlan on port $($gameplan.port)."
