<#
.SYNOPSIS
    Install (or update) the ViralForge Core at a fixed, read-only location, and optionally create a workspace.
.DESCRIPTION
    Idempotent: run it again to update the Core or repair an installation.
      1. Checks Python 3.10+, git (required); ffmpeg/ffprobe and Chrome/Edge (warnings only).
      2. Clones the Core into -CoreHome (default: $env:VF_HOME, else ~/.viralforge/core), or updates it there,
         at -Ref (a tag, branch or commit; default: the default branch of the source).
      3. Creates a virtual environment OUTSIDE the Core (default ~/.viralforge/venv) and installs requirements.txt.
      4. Seals the Core (.vf-install.json = SHA-256 of every file) and makes it read-only.
      5. With -Workspace: creates that workspace, or refreshes its launchers if it exists (`vf workspace upgrade`).
      6. Runs `vf verify`.
    Nothing is downloaded except the git clone/fetch of the source and the pip packages. No system setting is changed.
.EXAMPLE
    .\setup.ps1 -Workspace "$HOME\viralforge-workspaces\main" -WithExample -SetDefault
.EXAMPLE
    .\setup.ps1 -Ref v2.0.0          # update an existing Core to a tag
#>
param(
    [string]$CoreHome = "",
    [string]$Source = "",
    [string]$Ref = "",
    [string]$Venv = "",
    [string]$Workspace = "",
    [switch]$WithExample,
    [switch]$SetDefault,
    [switch]$SkipDeps
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function Step($text) { Write-Host "==> $text" -ForegroundColor Cyan }
function Warn($text) { Write-Host "    [canh bao] $text" -ForegroundColor DarkYellow }
function Fail($text) { Write-Host "    [loi] $text" -ForegroundColor Red; exit 1 }
function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { Fail "Lenh that bai ($LASTEXITCODE): $Exe $($Arguments -join ' ')" }
}

$UserDir = Join-Path $HOME ".viralforge"
if (-not $CoreHome) { $CoreHome = if ($env:VF_HOME) { $env:VF_HOME } else { Join-Path $UserDir "core" } }
if (-not $Venv) { $Venv = Join-Path $UserDir "venv" }
$CoreHome = [System.IO.Path]::GetFullPath($CoreHome)
$Venv = [System.IO.Path]::GetFullPath($Venv)
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

# 1. Prerequisites ---------------------------------------------------------------------------------------------
Step "Kiem tra Python, git, ffmpeg, Chrome/Edge"
$Py = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $Py) { $Py = (Get-Command py -ErrorAction SilentlyContinue) }
if (-not $Py) { Fail "Chua co Python 3.10+ trong PATH (https://www.python.org/downloads/)." }
$PyExe = $Py.Source
$PyVer = & $PyExe -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$PyVer -lt [version]"3.10") { Fail "Can Python 3.10+ (dang co $PyVer)." }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Fail "Chua co git trong PATH (https://git-scm.com/download/win)." }
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or -not (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
    Warn "Chua co ffmpeg/ffprobe trong PATH (can cho buoc ghep video). Vi du: winget install Gyan.FFmpeg"
}
$Browsers = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe")
if (-not ($Browsers | Where-Object { $_ -and (Test-Path $_) })) { Warn "Khong thay Google Chrome hoac Microsoft Edge (can cho Google Flow)." }

# 2. Core: clone or update at a fixed place ---------------------------------------------------------------------
if (-not $Source) {
    if ((Test-Path (Join-Path $ScriptDir ".git")) -and ([System.IO.Path]::GetFullPath($ScriptDir) -ne $CoreHome)) {
        $Source = $ScriptDir
    } elseif (Test-Path (Join-Path $CoreHome ".git")) {
        $Source = (& git -C $CoreHome remote get-url origin).Trim()
    } else {
        Fail "Khong biet lay Core tu dau: chay setup.ps1 tu ban clone cua repo, hoac truyen -Source <url-git>."
    }
}
if (Test-Path (Join-Path $ScriptDir "vf.py")) {
    $resolvedScript = [System.IO.Path]::GetFullPath($ScriptDir)
    if ($CoreHome.StartsWith($resolvedScript + [System.IO.Path]::DirectorySeparatorChar) -and $resolvedScript -ne $CoreHome) {
        Fail "CoreHome khong duoc nam trong repo phat trien ($resolvedScript)."
    }
}

if (Test-Path (Join-Path $CoreHome ".git")) {
    Step "Cap nhat Core tai $CoreHome"
    & attrib -R "$CoreHome\*" /S /D | Out-Null
    Invoke-Native git @("-C", $CoreHome, "remote", "set-url", "origin", $Source)
    Invoke-Native git @("-C", $CoreHome, "fetch", "--tags", "--force", "--prune", "origin")
} elseif (Test-Path $CoreHome) {
    if (Get-ChildItem -Force $CoreHome | Select-Object -First 1) { Fail "$CoreHome da ton tai va khong phai Core (khong co .git). Chon -CoreHome khac." }
    Step "Cai Core vao $CoreHome"
    Invoke-Native git @("clone", "--no-hardlinks", "--quiet", $Source, $CoreHome)
} else {
    Step "Cai Core vao $CoreHome"
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $CoreHome) | Out-Null
    Invoke-Native git @("clone", "--no-hardlinks", "--quiet", $Source, $CoreHome)
}
$Target = if ($Ref) { $Ref } else { "origin/HEAD" }
& git -C $CoreHome rev-parse --verify --quiet "origin/$Ref" 2>$null | Out-Null
if ($Ref -and $LASTEXITCODE -eq 0) { $Target = "origin/$Ref" }
Invoke-Native git @("-C", $CoreHome, "checkout", "--quiet", "--force", "--detach", $Target)
Invoke-Native git @("-C", $CoreHome, "clean", "-q", "-f", "-d", "-x")
$Commit = (& git -C $CoreHome rev-parse --short HEAD).Trim()
$Version = (Get-Content (Join-Path $CoreHome "VERSION") -Raw).Trim()
Write-Host "    Core $Version ($Commit)"

# 3. Python environment outside the Core -------------------------------------------------------------------------
$VenvPy = Join-Path $Venv "Scripts\python.exe"
if (-not $SkipDeps) {
    if (-not (Test-Path $VenvPy)) {
        Step "Tao moi truong Python tai $Venv"
        Invoke-Native $PyExe @("-m", "venv", $Venv)
    }
    Step "Cai thu vien Python (requirements.txt)"
    Invoke-Native $VenvPy @("-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", (Join-Path $CoreHome "requirements.txt"))
} elseif (-not (Test-Path $VenvPy)) {
    $VenvPy = $PyExe
    Warn "-SkipDeps: dung Python he thong $PyExe (chua cai thu vien)."
}

# 4. Seal and lock ---------------------------------------------------------------------------------------------------
Step "Niem phong Core va dat chi doc"
$env:PYTHONUTF8 = "1"
Remove-Item Env:VF_WORKSPACE -ErrorAction SilentlyContinue
Invoke-Native $VenvPy @("-B", (Join-Path $CoreHome "vf.py"), "check-clean", "--seal")
& attrib +R "$CoreHome\*" /S | Out-Null

# 5. Workspace ------------------------------------------------------------------------------------------------------
$Vf = Join-Path $CoreHome "vf.py"
if ($Workspace) {
    $Workspace = [System.IO.Path]::GetFullPath($Workspace)
    if (Test-Path (Join-Path $Workspace "workspace.json")) {
        Step "Lam moi workspace $Workspace"
        Invoke-Native $VenvPy @($Vf, "workspace", "upgrade", $Workspace)
    } else {
        Step "Tao workspace $Workspace"
        $InitArgs = @($Vf, "workspace", "init", $Workspace)
        if ($WithExample) { $InitArgs += "--with-example" }
        if ($SetDefault) { $InitArgs += "--set-default" }
        Invoke-Native $VenvPy $InitArgs
    }
    $env:VF_WORKSPACE = $Workspace
}

# 6. Verify ---------------------------------------------------------------------------------------------------------
if ($Workspace) {
    Step "Kiem tra cai dat (vf verify)"
    & $VenvPy $Vf verify
} else {
    Step "Kiem tra Core (vf check-clean)"
    & $VenvPy $Vf check-clean
}
$VerifyCode = $LASTEXITCODE
Write-Host ""
Write-Host "Core     : $CoreHome  (chi doc, $Version $Commit)"
Write-Host "Python   : $VenvPy"
if ($Workspace) { Write-Host "Workspace: $Workspace  (mo agent tai day, dung .\vf ...)" }
else { Write-Host "Tao workspace: & '$VenvPy' '$Vf' new-workspace <ten>" }
Write-Host "Cap nhat Core sau nay: chay lai setup.ps1 (co the kem -Ref <tag>)."
exit $VerifyCode
