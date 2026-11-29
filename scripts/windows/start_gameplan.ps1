. (Join-Path $PSScriptRoot 'gameplan_config.ps1')

Write-Host "GamePlan URL: $url"
if ($gameplan.model) {
    Write-Host "Model: $($gameplan.model)"
} else {
    Write-Host 'Model: disabled (fallback)'
}
Write-Host "Reasoning mode: $($gameplan.reasoning)"
Write-Host "DB path: $($gameplan.db)"

if (Get-NetTCPConnection -LocalPort $gameplan.port -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "Port $($gameplan.port) is already listening; opening GamePlan."
    Start-Process $url
    exit 0
}

function Test-Ollama {
    try {
        $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/version' -TimeoutSec 2
        return $true
    } catch {
        return $false
    }
}

if ($gameplan.model -and -not (Test-Ollama)) {
    $ollamaApp = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama app.exe'
    if (-not (Test-Path -LiteralPath $ollamaApp)) { throw "Ollama was not found at $ollamaApp." }
    Start-Process -FilePath $ollamaApp -WindowStyle Hidden
    $deadline = [DateTime]::UtcNow.AddSeconds(60)
    while (-not (Test-Ollama)) {
        if ([DateTime]::UtcNow -ge $deadline) { throw 'Ollama did not respond within 60 seconds.' }
        Start-Sleep -Milliseconds 500
    }
}

$browser = Start-Job -ArgumentList $url -ScriptBlock {
    param($appUrl)
    $deadline = [DateTime]::UtcNow.AddMinutes(5)
    while ([DateTime]::UtcNow -lt $deadline) {
        try {
            $health = Invoke-WebRequest -UseBasicParsing -Uri ($appUrl + 'api/health') -TimeoutSec 2 -ErrorAction Stop
            if ($health.StatusCode -eq 200) {
                Start-Process $appUrl
                return
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }
}
try {
    & $python 'scripts/dev.py' --serve
    $exitCode = $LASTEXITCODE
} finally {
    Remove-Job -Job $browser -Force
}
exit $exitCode
