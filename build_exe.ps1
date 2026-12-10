# ---------------------------------------------------------------------------
# Construit Drone-Mission-Planner.exe et l'archive de release.
#
#   Sortie : dist\Drone-Mission-Planner\Drone-Mission-Planner.exe   (dossier autonome, sans console)
#            release\Drone-Mission-Planner-v<version>-windows-x64.zip (+ .sha256)
#
# Prérequis : Python 3.11+ et  pip install -r requirements-dev.txt
# Seuls le code (backend/, run.py) et frontend/ sont embarqués : aucun dossier data/, profil ni journal.
# ---------------------------------------------------------------------------
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Name = "Drone-Mission-Planner"
$Version = (python -c "from backend.config import APP_VERSION; print(APP_VERSION)").Trim()
if ($LASTEXITCODE -ne 0 -or -not $Version) { throw "Version introuvable (backend/config.py)." }

Write-Host "== Tests ($Name v$Version) =="
python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests en échec : construction annulée." }

Write-Host "== Compilation PyInstaller =="
python -m PyInstaller --noconfirm --clean --windowed `
    --name $Name `
    --add-data "frontend;frontend" `
    --collect-submodules uvicorn `
    --hidden-import webview.platforms.edgechromium `
    --hidden-import webview.platforms.winforms `
    run.py
if ($LASTEXITCODE -ne 0) { throw "Échec PyInstaller." }

$Exe = "dist\$Name\$Name.exe"
if (-not (Test-Path $Exe)) { throw "Exécutable absent : $Exe" }

# Contrôle : rien d'autre que le frontend ne doit être embarqué comme données.
$Leaks = Get-ChildItem "dist\$Name" -Recurse -File | Where-Object {
    $_.Extension -in ".mission", ".waypoints", ".mav", ".log", ".db", ".sqlite", ".env" -or $_.Name -eq "profiles.json"
}
if ($Leaks) { throw "Fichiers personnels détectés dans le build : $($Leaks.FullName -join ', ')" }

Write-Host "== Archive de release =="
# Licence MIT (obligatoire avec toute copie distribuée) et consignes de sécurité à côté de l'exe.
Copy-Item LICENSE, README.md -Destination "dist\$Name" -Force
New-Item -ItemType Directory -Force release | Out-Null
$Zip = "release\$Name-v$Version-windows-x64.zip"
if (Test-Path $Zip) { Remove-Item $Zip -Force }
Compress-Archive -Path "dist\$Name" -DestinationPath $Zip
$Hash = (Get-FileHash $Zip -Algorithm SHA256).Hash.ToLower()
"$Hash  $(Split-Path $Zip -Leaf)" | Out-File -Encoding ascii "$Zip.sha256"

Write-Host "OK : $Exe"
Write-Host "OK : $Zip"
Write-Host "SHA-256 : $Hash"
