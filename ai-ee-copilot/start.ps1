<#
.SYNOPSIS
    AI EE Copilot — One-Click Start (PowerShell)
.DESCRIPTION
    Checks environment, runs setup if needed, starts backend + frontend.
    Usage: .\start.ps1           (Start all services)
           .\start.ps1 -Stop     (Stop all services)
#>
param([switch]$Stop)

$ErrorActionPreference = "Continue"
$Root = $PSScriptRoot
Set-Location $Root

$BackendPort  = 8777
$FrontendPort = 5173

# ============================================================
# STOP mode
# ============================================================
if ($Stop) {
    Write-Host ""
    Write-Host "=== Stopping all services ===" -ForegroundColor Cyan

    Get-Process python -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowTitle -match "AI-EE" } |
        Stop-Process -Force
    Get-Process node -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowTitle -match "AI-EE" } |
        Stop-Process -Force

    foreach ($port in @($BackendPort, $FrontendPort)) {
        $conn = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
        if ($conn) {
            $conn | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
        }
    }

    Write-Host "  All services stopped." -ForegroundColor Green
    Write-Host ""
    exit 0
}

# ============================================================
# Banner
# ============================================================
Write-Host ""
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  AI EE Copilot - One-Click Start"                       -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host ""

# ============================================================
# [1/4] Check Python
# ============================================================
Write-Host "[1/4] Checking Python..." -ForegroundColor Yellow

try {
    $pyVersion = python -c "import sys; print(sys.version.split()[0])" 2>&1
    $pyMajor = [int]$pyVersion.Split('.')[0]
    $pyMinor = [int]$pyVersion.Split('.')[1]
    if ($pyMajor -lt 3 -or ($pyMajor -eq 3 -and $pyMinor -lt 10)) {
        Write-Host "  [FAIL] Python >= 3.10 required, found: $pyVersion" -ForegroundColor Red
        Write-Host "         Download: https://python.org/downloads/" -ForegroundColor Gray
        Read-Host "Press Enter to exit"
        exit 1
    }

    $VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path $VenvPython) {
        $PythonExe = $VenvPython
        Write-Host "  [ OK ] Python $pyVersion (project .venv)" -ForegroundColor Green
    } else {
        $PythonExe = "python"
        Write-Host "  [ OK ] Python $pyVersion (system, .venv will be created by setup)" -ForegroundColor Green
    }
} catch {
    Write-Host "  [FAIL] Python not found or not in PATH" -ForegroundColor Red
    Write-Host "         Download: https://python.org/downloads/" -ForegroundColor Gray
    Read-Host "Press Enter to exit"
    exit 1
}

# ============================================================
# [2/4] Check Node.js
# ============================================================
Write-Host "[2/4] Checking Node.js..." -ForegroundColor Yellow

try {
    $nodeVersion = node --version 2>&1
    Write-Host "  [ OK ] Node.js $nodeVersion" -ForegroundColor Green
} catch {
    Write-Host "  [FAIL] Node.js not found or not in PATH" -ForegroundColor Red
    Write-Host "         Download: https://nodejs.org/" -ForegroundColor Gray
    Read-Host "Press Enter to exit"
    exit 1
}

# ============================================================
# [3/4] Check Dependencies
# ============================================================
Write-Host "[3/4] Checking dependencies..." -ForegroundColor Yellow

$NeedSetup = $false

# Check Python key packages
$pyCheck = & $PythonExe -c "import fastapi,uvicorn,sqlalchemy,chromadb; print('ok')" 2>&1
if ($pyCheck -notmatch "ok") {
    Write-Host "  [WARN] Python packages missing" -ForegroundColor Yellow
    $NeedSetup = $true
}

# Check node_modules
if (-not (Test-Path "node_modules")) {
    Write-Host "  [WARN] node_modules missing" -ForegroundColor Yellow
    $NeedSetup = $true
}

# Run setup if needed
if ($NeedSetup) {
    Write-Host ""
    Write-Host "==========================================================" -ForegroundColor Yellow
    Write-Host "  Environment incomplete. Running: python setup_env.py"     -ForegroundColor Yellow
    Write-Host "==========================================================" -ForegroundColor Yellow
    Write-Host ""

    python setup_env.py
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  [FAIL] Setup failed. Check output above." -ForegroundColor Red
        Read-Host "Press Enter to exit"
        exit 1
    }
}

Write-Host "  [ OK ] Dependencies ready" -ForegroundColor Green

# ============================================================
# [4/4] Start Services
# ============================================================
Write-Host "[4/4] Starting services..." -ForegroundColor Yellow

# --- Kill existing port holders ---
foreach ($port in @($BackendPort, $FrontendPort)) {
    try {
        $conn = Get-NetTCPConnection -LocalPort $port -ErrorAction Stop
        if ($conn) {
            $conn | ForEach-Object {
                Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
            }
            Write-Host "  Released port $port" -ForegroundColor DarkGray
        }
    } catch {
        # Get-NetTCPConnection fails without admin on some Windows versions
        # Fallback: use netstat via cmd
        $netstat = cmd /c "netstat -ano 2>nul | findstr `":$port `" | findstr LISTENING" 2>&1
        if ($netstat -match '\s+(\d+)\s*$') {
            $procId = [int]$Matches[1]
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
            Write-Host "  Released port $port (PID $procId)" -ForegroundColor DarkGray
        }
    }
}

# --- Start Backend ---
Write-Host "  Starting backend (FastAPI)..." -ForegroundColor Yellow

$BackendDir = Join-Path $Root "backend"
$BackendPy  = Join-Path $BackendDir "main.py"

$null = Start-Process -FilePath $PythonExe `
    -ArgumentList $BackendPy `
    -WorkingDirectory $BackendDir `
    -WindowStyle Minimized `
    -PassThru

# --- Wait for Backend ---
Write-Host "  Waiting for backend..." -ForegroundColor DarkGray
$retries = 0
$backendReady = $false
do {
    Start-Sleep -Seconds 1
    $retries++
    try {
        $ProgressPreference = "SilentlyContinue"
        $null = Invoke-WebRequest -Uri "http://localhost:$BackendPort/health" `
            -TimeoutSec 2 -UseBasicParsing -ErrorAction Stop
        $backendReady = $true
    } catch {
        # Still waiting
    }
} while (-not $backendReady -and $retries -lt 30)

if ($backendReady) {
    Write-Host "  [ OK ] Backend ready (http://localhost:$BackendPort)" -ForegroundColor Green
} else {
    Write-Host "  [WARN] Backend may still be starting (waited ${retries}s)" -ForegroundColor Yellow
    Write-Host "         Check http://localhost:$BackendPort/health manually" -ForegroundColor Yellow
}

# --- Start Frontend ---
Write-Host "  Starting frontend (Electron + React)..." -ForegroundColor Yellow

$null = Start-Process -FilePath "cmd" `
    -ArgumentList "/c", "cd /d `"$Root`" && pnpm dev" `
    -WindowStyle Normal

# ============================================================
# Done
# ============================================================
Write-Host ""
Write-Host "==========================================================" -ForegroundColor Green
Write-Host "  Startup complete!"                                      -ForegroundColor Green
Write-Host ""
Write-Host "  Backend:  http://localhost:$BackendPort"                 -ForegroundColor White
Write-Host "  MCP:      http://localhost:$BackendPort/mcp/tools"       -ForegroundColor White
Write-Host "  Frontend: http://localhost:$FrontendPort"                 -ForegroundColor White
Write-Host "  API Docs: http://localhost:$BackendPort/docs"            -ForegroundColor White
Write-Host ""
Write-Host "  First time? Open Settings (gear icon) to set API Key"   -ForegroundColor DarkGray
Write-Host "  Knowledge base: Settings -> Knowledge -> Import seed"    -ForegroundColor DarkGray
Write-Host "  To stop all: .\start.ps1 -Stop"                         -ForegroundColor DarkGray
Write-Host "==========================================================" -ForegroundColor Green
Write-Host ""

Read-Host "Press Enter to exit this launcher (services keep running)"
