<#
.SYNOPSIS
    ViralForge AI Video — Automated Clean Setup Script for a New Machine (Windows PowerShell).
.DESCRIPTION
    1. Checks prerequisites (Python 3.12+, FFmpeg/FFprobe, Google Chrome or Microsoft Edge).
    2. Creates an isolated `.venv` inside the toolkit (git-ignored) and installs `requirements.txt`.
    3. Initializes a clean external Workspace OUTSIDE the repo (`..\viralforge-workspace` by default)
       with the neutral `demo-product` example and sets the default workspace pointer (`~/.viralforge/workspace`).
    4. Runs `vf workspace doctor` and `vf plan-validate demo-product` to verify everything works out of the box.
    Note: Does NOT auto-download external software or overwrite your existing `.env` / `flow_cookies.txt`.
.PARAMETER Workspace
    Target workspace path OUTSIDE this repository. Defaults to sibling folder `..\viralforge-workspace`.
.PARAMETER SkipVenv
    Use the current `python` on PATH instead of creating `.venv` inside the toolkit.
.PARAMETER NoSetDefault
    Do not write `~/.viralforge/workspace` default pointer.
#>
param(
    [string]$Workspace = "",
    [switch]$SkipVenv,
    [switch]$NoSetDefault
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ToolkitDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if ([string]::IsNullOrWhiteSpace($Workspace)) {
    $ParentDir = Split-Path -Parent $ToolkitDir
    $Workspace = Join-Path $ParentDir "viralforge-workspace"
}

Write-Host "==============================================================================" -ForegroundColor Cyan
Write-Host "  VIRALFORGE AI VIDEO — CLEAN SETUP CHO MAY MOI (TOOLKIT + WORKSPACE)" -ForegroundColor Cyan
Write-Host "==============================================================================" -ForegroundColor Cyan
Write-Host "  Toolkit (chi doc) : $ToolkitDir"
Write-Host "  Workspace (du lieu): $Workspace"
Write-Host ""

# 1. Check Python >= 3.12
Write-Host "[1/5] Kiem tra Python 3.12+..." -ForegroundColor Yellow
$PyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PyCmd) {
    Write-Host "  [LOI] Chua tim thay 'python' trong PATH. Hay cai Python 3.12+ tu https://www.python.org/downloads/ (nho tich 'Add python.exe to PATH')." -ForegroundColor Red
    exit 1
}
$PyVerStr = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
$Parts = $PyVerStr.Split(".")
if ([int]$Parts[0] -lt 3 -or ([int]$Parts[0] -eq 3 -and [int]$Parts[1] -lt 12)) {
    Write-Host "  [LOI] Phien ban Python hien tai la $PyVerStr (can >= 3.12)." -ForegroundColor Red
    exit 1
}
Write-Host "  [OK] Python $PyVerStr" -ForegroundColor Green

# 2. Check FFmpeg / FFprobe & Chrome / Edge (non-destructive check only)
Write-Host "[2/5] Kiem tra FFmpeg va Chrome/Edge..." -ForegroundColor Yellow
$HasFfmpeg = [bool](Get-Command ffmpeg -ErrorAction SilentlyContinue)
$HasFfprobe = [bool](Get-Command ffprobe -ErrorAction SilentlyContinue)
if ($HasFfmpeg -and $HasFfprobe) {
    Write-Host "  [OK] Da co ffmpeg & ffprobe trong PATH." -ForegroundColor Green
} else {
    Write-Host "  [CANH BAO] Chua co ffmpeg/ffprobe trong PATH. De ghep video 1.55x va xu ly am thanh, hay cai bang:" -ForegroundColor DarkYellow
    Write-Host "             winget install Gyan.FFmpeg   (sau do mo lai cua so PowerShell)" -ForegroundColor DarkYellow
}

$ChromePaths = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
)
if ($ChromePaths | Where-Object { Test-Path $_ }) {
    Write-Host "  [OK] Da phat hien trinh duyet Google Chrome / Microsoft Edge." -ForegroundColor Green
} else {
    Write-Host "  [CANH BAO] Chua tim thay Google Chrome hoac Microsoft Edge o duong dan mac dinh." -ForegroundColor DarkYellow
}

# 3. Create .venv & install requirements.txt
Write-Host "[3/5] Cai dat thu vien Python..." -ForegroundColor Yellow
$VenvPy = Join-Path $ToolkitDir ".venv\Scripts\python.exe"
if ($SkipVenv) {
    $TargetPy = (Get-Command python).Source
} else {
    if (-not (Test-Path $VenvPy)) {
        Write-Host "  -> Dang tao moi truong ao '.venv'..."
        & python -m venv (Join-Path $ToolkitDir ".venv")
    }
    $TargetPy = $VenvPy
}

$env:PYTHONDONTWRITEBYTECODE = "1"
& $TargetPy -m pip install --upgrade pip --quiet
& $TargetPy -m pip install -r (Join-Path $ToolkitDir "requirements.txt")
if ($LASTEXITCODE -ne 0) {
    Write-Host "  [LOI] Cai dat requirements.txt that bai." -ForegroundColor Red
    exit 1
}
Write-Host "  [OK] Da cai xong thu vien Python ($TargetPy)." -ForegroundColor Green

# 4. Initialize external Workspace
Write-Host "[4/5] Khoi tao Workspace tach biet ngoai repo..." -ForegroundColor Yellow
$InitArgs = @((Join-Path $ToolkitDir "vf.py"), "workspace", "init", $Workspace, "--with-example")
if (-not $NoSetDefault) {
    $InitArgs += "--set-default"
}
& $TargetPy @InitArgs
if ($LASTEXITCODE -ne 0) {
    Write-Host "  [LOI] Khoi tao workspace that bai." -ForegroundColor Red
    exit 1
}

# 5. Verify with workspace doctor & demo-product validation
Write-Host "[5/5] Chay kiem tra suc khoe he thong (workspace doctor & demo-product)..." -ForegroundColor Yellow
$VfCmd = Join-Path $Workspace "vf.cmd"
Push-Location $Workspace
try {
    & $VfCmd workspace doctor
    & $VfCmd plan-validate demo-product --no-sync-db
} finally {
    Pop-Location
}

Write-Host ""
Write-Host "==============================================================================" -ForegroundColor Green
Write-Host "  HOAN TAT CAI DAT! 4 BUOC DE BAT DAU TAO VIDEO TREN MAY NAY:" -ForegroundColor Green
Write-Host "==============================================================================" -ForegroundColor Green
Write-Host "  1. Dien API key ElevenLabs vao file .env cua Workspace:"
Write-Host "     notepad `"$Workspace\.env`"" -ForegroundColor White
Write-Host ""
Write-Host "  2. Chuyen vao thu muc Workspace (luon mo AI Agent tai day de giu Repo sach):"
Write-Host "     cd `"$Workspace`"" -ForegroundColor White
Write-Host ""
Write-Host "  3. Dang nhap Google Flow 1 lan duy nhat trong cua so Chrome rieng:"
Write-Host "     .\vf flow-login" -ForegroundColor White
Write-Host "     .\vf flow-doctor" -ForegroundColor White
Write-Host ""
Write-Host "  4. (Tuy chon) Bat giao dien Web Studio tai http://127.0.0.1:8765 :"
Write-Host "     `"$ToolkitDir\run_web_studio.bat`"" -ForegroundColor White
Write-Host "     (Mat khau 'admin' lan dau nam trong file `"$Workspace\.initial_admin_password`")"
Write-Host "==============================================================================" -ForegroundColor Green
