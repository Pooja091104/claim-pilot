# ClaimPilot AI - One-Command Windows Runner
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$PgBin = "C:\Program Files\PostgreSQL\16\bin"
$PgData = Join-Path $Root ".pgdata"
$pgListening = Get-NetTCPConnection -LocalPort 5432 -State Listen -ErrorAction SilentlyContinue

# Try PostgreSQL if a complete installation is available; otherwise use zero-config SQLite automatically
if (-not $pgListening -and (Test-Path "$PgBin\pg_ctl.exe") -and (Test-Path "C:\Program Files\PostgreSQL\16\lib\dict_snowball.dll")) {
    try {
        if (-not (Test-Path (Join-Path $PgData "PG_VERSION"))) {
            Write-Host "[ClaimPilot] Initializing local PostgreSQL 16 cluster..." -ForegroundColor Cyan
            & "$PgBin\initdb.exe" -D $PgData -U postgres --auth=trust --encoding=UTF8 | Out-Null
        }
        & "$PgBin\pg_ctl.exe" -D $PgData -l (Join-Path $PgData "postgres.log") -o "-p 5432" start | Out-Null
        Start-Sleep -Seconds 2
        $exists = & "$PgBin\psql.exe" -h localhost -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='claimpilot'"
        if ($exists -ne "1") {
            & "$PgBin\createdb.exe" -h localhost -U postgres claimpilot
        }
    } catch {
        Write-Host "[ClaimPilot] PostgreSQL unavailable; using built-in SQLite database (db/claimpilot.db)." -ForegroundColor Yellow
    }
}

$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
    Write-Host "[ClaimPilot] Creating Python .venv and installing dependencies..." -ForegroundColor Cyan
    python -m venv .venv
    & $Py -m pip install -r requirements.txt
}

$env:DATABASE_URL = if ($env:DATABASE_URL) { $env:DATABASE_URL } else { "postgresql://postgres:postgres@localhost:5432/claimpilot" }
Write-Host "[ClaimPilot] Starting ClaimPilot AI at http://localhost:8000" -ForegroundColor Green
Set-Location (Join-Path $Root "backend")
& $Py -m uvicorn main:app --reload --port 8000
