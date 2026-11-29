$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location -LiteralPath $repoRoot
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'GamePlan requires the project virtual environment at .venv\Scripts\python.exe.'
}

# Use the same dotenv precedence, defaults and path resolution as the server.
$settingsJson = & $python -c @'
import json
import sys

sys.path.insert(0, 'backend')
from app.config import get_settings

s = get_settings()
print(json.dumps(dict(port=s.backend_port, model=s.ollama_model,
                      reasoning=s.agent_reasoning_mode, db=str(s.db_path))))
'@
if ($LASTEXITCODE -ne 0) { throw 'Could not read GamePlan settings.' }
$gameplan = $settingsJson | ConvertFrom-Json
$url = "http://127.0.0.1:$($gameplan.port)/"
