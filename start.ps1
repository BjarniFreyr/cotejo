param(
    # File of the library, inside data\
    [string]$DbName = "meu_acervo.db"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$env:COTEJO_DB_PATH = Join-Path $Root "data\$DbName"

if (-not (Test-Path (Join-Path $Root "frontend\dist\index.html"))) {
    Write-Host "Building the interface for the first time... / Montando a interface pela primeira vez..." -ForegroundColor Cyan
    Push-Location (Join-Path $Root "frontend")
    bun install
    bun run build
    Pop-Location
}

Write-Host "Library / Acervo: $env:COTEJO_DB_PATH" -ForegroundColor Cyan
Write-Host "Open http://127.0.0.1:8000/ in the browser. Ctrl+C stops it. / Abra no navegador; Ctrl+C encerra." -ForegroundColor Yellow

Push-Location (Join-Path $Root "backend")
try { uv run python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 } finally { Pop-Location }
