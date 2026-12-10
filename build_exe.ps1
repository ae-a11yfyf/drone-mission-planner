# ---------------------------------------------------------------------------
# Construit l'exécutable autonome (un seul fichier) de Drone Mission Planner.
#
#   Sortie : release\Drone-Mission-Planner-v<version>-windows-x64.exe  (+ .exe.sha256)
#
# Pourquoi un fichier unique (--onefile) : un .zip téléchargé puis extrait par l'Explorateur marque chaque
# DLL « provenant d'Internet » ; .NET refuse alors de charger pythonnet (Python.Runtime.dll) et la fenêtre
# ne s'ouvre pas. L'exe unique décompresse lui-même ses DLL dans un dossier temporaire, sans cette marque.
#
# Prérequis : Python 3.11+ et  pip install -r requirements-dev.txt
# Seuls le code (backend/, run.py), frontend/ et LICENSE sont embarqués : aucun dossier data/, profil ni journal.
# La configuration PyInstaller est entièrement ici (le .spec généré est jetable et ignoré par Git).
# ---------------------------------------------------------------------------
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Name = "Drone-Mission-Planner"
$Version = (python -c "from backend.config import APP_VERSION; print(APP_VERSION)").Trim()
if ($LASTEXITCODE -ne 0 -or -not $Version) { throw "Version introuvable (backend/config.py)." }

Write-Host "== Tests ($Name v$Version) =="
python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests en échec : construction annulée." }

Write-Host "== Compilation PyInstaller (fichier unique) =="
foreach ($old in "build", "dist", "$Name.spec") { if (Test-Path $old) { Remove-Item $old -Recurse -Force } }
python -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name $Name `
    --add-data "frontend;frontend" `
    --add-data "LICENSE;." `
    --collect-all pythonnet `
    --collect-all clr_loader `
    --collect-all webview `
    --collect-submodules uvicorn `
    run.py
if ($LASTEXITCODE -ne 0) { throw "Échec PyInstaller." }

$Exe = "dist\$Name.exe"
if (-not (Test-Path $Exe)) { throw "Exécutable absent : $Exe" }

Write-Host "== Contrôle du contenu embarqué =="
$Listing = python -m PyInstaller.utils.cliutils.archive_viewer --list --recursive --brief $Exe
if ($LASTEXITCODE -ne 0) { throw "Lecture du contenu de l'exécutable impossible." }
# Seuls les fichiers de la section CArchive sont contrôlés : la section PYZ liste des modules Python
# (noms pointés comme « asyncio.log » ou « backend.mission »), qui ne sont pas des fichiers.
$Files = @()
$InFiles = $false
foreach ($line in $Listing) {
    if ($line -like "Contents of*") { $InFiles = $line -like "*(PKG/CArchive)*"; continue }
    if ($InFiles -and $line.StartsWith(" ")) { $Files += $line.Trim() }
}
$Required = "LICENSE", "frontend\index.html", "frontend\js\app.js", "pythonnet\runtime\Python.Runtime.dll",
    "webview\lib\Microsoft.Web.WebView2.Core.dll", "webview\lib\runtimes\win-x64\native\WebView2Loader.dll"
foreach ($req in $Required) { if ($Files -notcontains $req) { throw "Élément manquant dans l'exécutable : $req" } }
if (-not ($Files | Where-Object { $_ -like "clr_loader\ffi\dlls\amd64\ClrLoader.dll" })) { throw "Élément manquant : ClrLoader.dll" }
$Leaks = $Files | Where-Object { $_ -match '\.(mission|waypoints|mav|log|db|sqlite|env)$|profiles\.json$|^(data|tests|release|dist|build)\\' }
if ($Leaks) { throw "Fichiers indésirables embarqués : $($Leaks -join ', ')" }
Write-Host "Contenu vérifié : pythonnet, clr_loader, WebView2, frontend et LICENSE présents ; aucun fichier personnel."

Write-Host "== Fichier de release =="
New-Item -ItemType Directory -Force release | Out-Null
$Out = "release\$Name-v$Version-windows-x64.exe"
Copy-Item $Exe $Out -Force
$Hash = (Get-FileHash $Out -Algorithm SHA256).Hash.ToLower()
"$Hash  $(Split-Path $Out -Leaf)" | Out-File -Encoding ascii "$Out.sha256"

Write-Host "OK : $Out"
Write-Host "OK : $Out.sha256"
Write-Host "SHA-256 : $Hash"
