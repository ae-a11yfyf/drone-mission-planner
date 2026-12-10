# Publier Drone Mission Planner sur GitHub — procédure pas à pas

Objectif : un **nouveau dépôt public** `drone-mission-planner`, séparé de vos autres projets, avec le code
source et l'exécutable Windows publié dans **GitHub Releases**.

Toutes les commandes se lancent dans **PowerShell** et sont déjà adaptées au compte GitHub `ae-a11yfyf`
et au dépôt `ae-a11yfyf/drone-mission-planner`. Le code est publié sous licence **MIT** (fichier `LICENSE`).

---

## 0. Prérequis (une seule fois)

```powershell
git --version          # sinon : winget install --id Git.Git -e
gh --version           # sinon : winget install --id GitHub.cli -e
python --version       # Python 3.11 ou plus récent
```
Fermez puis rouvrez PowerShell après une installation via `winget`.

---

## 1. Créer le dépôt vierge sur GitHub

**Option A — site web**
1. Ouvrez <https://github.com/new>.
2. *Owner* : votre compte. *Repository name* : `drone-mission-planner`.
3. *Description* : `Planification de missions drone & aile volante (iNav, ArduPilot) et séquenceur intérieur Betaflight`.
4. Cochez **Public**.
5. **Ne cochez rien d'autre** (ni README, ni .gitignore, ni licence) : le dépôt doit être **vide**.
6. Cliquez sur **Create repository**.

**Option B — GitHub CLI**
```powershell
gh auth login                       # GitHub.com → HTTPS → navigateur
gh repo create drone-mission-planner --public --description "Planification de missions drone & aile volante (iNav, ArduPilot) et séquenceur intérieur Betaflight"
```

---

## 2. Se placer dans le projet et préparer l'identité Git

```powershell
Set-Location "$env:USERPROFILE\OneDrive\Documents\Claude\drone-mission-planner"
git init -b main
```

**Confidentialité :** chaque commit public contient le nom et l'e‑mail de son auteur. On utilise ici
l'adresse **anonyme** fournie par GitHub (`<identifiant>+ae-a11yfyf@users.noreply.github.com`),
calculée automatiquement à partir du compte connecté à `gh` :

```powershell
gh auth login                                   # seulement si « gh auth status » indique que vous n'êtes pas connecté
gh auth setup-git                               # git push utilisera la connexion de gh
$GhId = gh api user --jq .id
git config user.name  "ae-a11yfyf"
git config user.email "$GhId+ae-a11yfyf@users.noreply.github.com"
git config user.email                           # vérification : doit se terminer par @users.noreply.github.com
```
Ces réglages ne concernent que ce dépôt (votre configuration Git globale n'est pas modifiée).
Pour masquer aussi votre adresse sur le site : *Settings → Emails → Keep my email addresses private*.

---

## 3. Vérifier qu'aucune donnée personnelle ne part

```powershell
git add .
git status --short
```
Seuls doivent apparaître : `.gitignore`, `LICENSE`, `README.md`, `TUTO_GITHUB.md`, `build_exe.ps1`, `pytest.ini`,
`requirements.txt`, `requirements-dev.txt`, `run.py` et les dossiers `backend/`, `frontend/`, `tests/`.

Contrôles automatiques — **chaque commande doit n'afficher aucune ligne** :
```powershell
# Fichiers interdits (missions exportées, journaux, bases, builds, environnements, profils)
git ls-files | Select-String -Pattern '\.(mission|waypoints|mav|log|db|sqlite|bbl|env)$|(^|/)(data|dist|build|release|venv|\.venv|AppData)/|profiles\.json|\.coverage'

# Chemins personnels, adresses e-mail, secrets
git grep -n -I -i -e 'C:\\Users\\' -e '@gmail' -e '@outlook' -e 'password' -e 'api_key' -e 'ghp_' -- ':!TUTO_GITHUB.md'
```
Si une ligne s'affiche : **arrêtez**, retirez le fichier (`git rm --cached <fichier>`) ou corrigez-le,
puis recommencez cette étape.

---

## 4. Premier commit et envoi sur GitHub

```powershell
git commit -m "feat: première version publique de Drone Mission Planner v1.0.0"
git log --format="%an <%ae>" -1          # doit afficher votre pseudo et l'adresse noreply
git remote add origin https://github.com/ae-a11yfyf/drone-mission-planner.git
git push -u origin main
```
Rechargez la page du dépôt : le code et le README s'affichent.

---

## 5. Compiler l'exécutable Windows

Dans un environnement Python propre (recommandé) :
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```
Le script lance d'abord **toute la suite de tests** (il s'arrête au moindre échec), compile un
**exécutable unique**, vérifie son contenu (pythonnet, WebView2, interface, licence présents ; aucun fichier
personnel), puis produit :
- `release\Drone-Mission-Planner-v<version>-windows-x64.exe`
- son empreinte `release\Drone-Mission-Planner-v<version>-windows-x64.exe.sha256`

Pourquoi un fichier unique : un `.zip` téléchargé puis extrait par l'Explorateur marque chaque DLL
« provenant d'Internet » et .NET refuse alors de charger pythonnet (`Failed to resolve
Python.Runtime.Loader.Initialize`). L'exe unique décompresse lui-même ses DLL, sans cette marque.

Testez l'exécutable avant de le publier (lancement, carte, export d'une mission d'essai).
Les dossiers `.venv`, `dist`, `build` et `release` sont exclus par `.gitignore`.

---

## 6. Publier la version dans GitHub Releases (ex. v1.0.1)

```powershell
gh release create v1.0.1 `
  "release\Drone-Mission-Planner-v1.0.1-windows-x64.exe" `
  "release\Drone-Mission-Planner-v1.0.1-windows-x64.exe.sha256" `
  --repo ae-a11yfyf/drone-mission-planner `
  --target main `
  --title "Drone Mission Planner v1.0.1" `
  --notes "Exécutable unique autonome : téléchargez-le, vérifiez l'empreinte SHA-256 puis lancez-le (rien à décompresser). Corrige l'échec de démarrage de la v1.0.0 (Python.Runtime.dll bloquée après extraction du .zip). Lisez les consignes de sécurité du README avant tout vol."
gh release view v1.0.1 --repo ae-a11yfyf/drone-mission-planner --web
```

---

## 7. Versions suivantes

1. Modifiez `APP_VERSION` dans `backend/config.py` (ex. `1.0.2`) et les noms de fichiers du `README.md`.
2. `git add .` → `git commit -m "fix: ..."` → `git push`.
3. `powershell -ExecutionPolicy Bypass -File .\build_exe.ps1`
4. `gh release create v1.0.2` avec les deux fichiers `release\Drone-Mission-Planner-v1.0.2-windows-x64.exe(.sha256)`,
   comme à l'étape 6.
