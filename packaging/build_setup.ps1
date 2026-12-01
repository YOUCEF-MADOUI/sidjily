# Construit le setup de SIDJILY : exe (PyInstaller) + Chromium inclus + installateur Inno Setup.
# Usage, depuis la racine du dépôt :
#   powershell -ExecutionPolicy Bypass -File packaging\build_setup.ps1 [-OutputDir "D:\Code\Sidjily Installable"]
param(
    [string]$OutputDir = (Join-Path (Split-Path -Parent $PSScriptRoot) "dist")
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# 1. Exe (dossier dist\SIDJILY).
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "build_exe.ps1")
if ($LASTEXITCODE -ne 0) { throw "Construction de l'exe échouée." }

# 2. Chromium utilisé par cette version de Playwright, copié à côté de l'exe.
$browsers = Join-Path $root "dist\SIDJILY\ms-playwright"
if (Test-Path $browsers) { Remove-Item $browsers -Recurse -Force }
New-Item -ItemType Directory -Path $browsers | Out-Null
$locations = python -m playwright install --dry-run chromium |
    Select-String "Install location:\s+(.+)$" | ForEach-Object { $_.Matches[0].Groups[1].Value.Trim() } |
    Where-Object { $_ -notmatch "headless_shell" }
foreach ($location in $locations) {
    if (-not (Test-Path $location)) {
        python -m playwright install chromium
    }
    Copy-Item $location -Destination $browsers -Recurse
    Write-Host "Chromium inclus : $(Split-Path -Leaf $location)"
}

# 3. Version lue dans pyproject.toml.
$version = (Select-String -Path (Join-Path $root "pyproject.toml") -Pattern '^version\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value

# 4. Installateur.
$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 introuvable (winget install JRSoftware.InnoSetup)." }
New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
& $iscc /Qp "/DSourceDir=$(Join-Path $root 'dist\SIDJILY')" "/DOutputDir=$OutputDir" "/DAppVersion=$version" (Join-Path $PSScriptRoot "sidjily.iss")
if ($LASTEXITCODE -ne 0) { throw "Compilation du setup échouée." }
Write-Host "Setup construit : $(Join-Path $OutputDir "SIDJILY-Setup-$version.exe")"
