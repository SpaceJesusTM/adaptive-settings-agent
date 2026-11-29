. (Join-Path $PSScriptRoot 'gameplan_config.ps1')

$model = & $python -c "from dotenv import dotenv_values; print(dotenv_values('.env').get('OLLAMA_MODEL') or '')"
if ($LASTEXITCODE -ne 0 -or -not $model) { throw 'Set OLLAMA_MODEL in .env before warming.' }

$body = @{
    model = $model
    messages = @(@{ role = 'user'; content = 'Ready?' })
    stream = $false
    think = $false
    options = @{ num_ctx = 8192 }
    keep_alive = '30m'
} | ConvertTo-Json -Depth 4
$result = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:11434/api/chat' -ContentType 'application/json' -Body $body -TimeoutSec 180
Write-Host ("{0}: load {1:F3} s, total {2:F3} s" -f $model, ($result.load_duration / 1e9), ($result.total_duration / 1e9))
$ollama = Get-Command ollama.exe -ErrorAction SilentlyContinue
if ($ollama) {
    & $ollama.Source ps
} else {
    & (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe') ps
}
exit $LASTEXITCODE
