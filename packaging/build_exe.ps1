# Construit dist\SIDJILY\SIDJILY.exe (dossier autonome, sans Chromium embarqué : utilise celui du PC).
# Usage, depuis la racine du dépôt :  powershell -ExecutionPolicy Bypass -File packaging\build_exe.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
python -m pip install --quiet "pyinstaller>=6.10" "openpyxl>=3.1,<4" "playwright>=1.48,<2"
python -m PyInstaller --noconfirm --clean --windowed --name SIDJILY `
    --paths src `
    --collect-submodules sidjily `
    --collect-data playwright `
    --distpath dist --workpath build\pyinstaller --specpath build\pyinstaller `
    packaging\sidjily_launcher.py
Write-Host "Exe construit : $(Resolve-Path dist\SIDJILY\SIDJILY.exe)"
