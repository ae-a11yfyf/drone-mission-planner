# Drone Mission Planner

Application de bureau Windows pour **préparer, vérifier et transférer des missions de vol** vers des drones
multirotors et des ailes volantes (firmware **iNav**), exporter des missions **ArduPilot / Mission Planner**,
et piloter en intérieur un micro‑drone **Betaflight sans GPS** à partir d'une séquence de mouvements.

> ⚠️ **Ce logiciel commande de vrais aéronefs.** Une mission erronée peut provoquer un crash, des dégâts
> matériels ou des blessures. Lisez les [consignes de sécurité](#consignes-de-sécurité-avant-chaque-vol)
> avant tout vol. Le logiciel est fourni « en l'état », sans garantie ; le télépilote reste seul responsable
> du vol et du respect de la réglementation.

---

## Fonctionnalités

### Missions GPS — Drone (multirotor) & Aile volante
- Carte **IGN Géoplateforme** (orthophotos, plan IGN, ombrage du relief) et **OpenStreetMap**, recherche d'adresse.
- Tracé **point par point**, **à main levée** (simplifié par Ramer‑Douglas‑Peucker), **polygone / rectangle**
  (quadrillage de survol automatique), **point d'intérêt** caméra, **point de départ**.
- **Altitude réelle** : relief IGN (RGE ALTI, repli Open‑Meteo / Open‑Elevation), hauteur sol par point
  + marge de sécurité obstacles, **coupe altimétrique** sol / trajectoire.
- Stationnaire (multirotor) ou **orbite** (aile), photo par point ou par distance, répétition du parcours,
  fin de mission **RTH**, **orbite infinie** ou **atterrissage**.
- **Aile volante** : vitesse de décrochage, pentes de montée / descente maximales, **virages lissés au rayon
  réel** (vitesse et inclinaison), cercles d'orbite.
- **Autonomie** : distance, durée, consommation et pire retour au départ (RTH), répétitions comprises.
- **Profils d'appareils** enregistrables (batterie, vitesse, marges, paramètres d'aile).

### Transfert & exports
| Sortie | Format | Unités |
|---|---|---|
| Envoi direct USB vers la FC **iNav** | MSP `MSP_SET_WP` (v1, somme XOR ; v2 / CRC8 pour les réglages) | lat/lon en **degrés × 10⁷**, altitude en **cm**, vitesse en **cm/s** |
| Fichier **`.mission`** | XML iNav Configurator / mwp | degrés décimaux, altitude en **m** (entiers) |
| Fichier **`.waypoints`** (mission MAVLink) | `QGC WPL 110`, séparateur tabulation | degrés décimaux, altitude en **m** ; Home ligne 0 en AMSL (repère 0), points en relatif départ (repère 3) |

Le fichier MAVLink utilise l'extension standard **`.waypoints`** (Mission Planner, ArduPilot, QGroundControl).
L'envoi USB est **relu point par point** dans la FC avant la sauvegarde EEPROM.

### Séquenceur intérieur — Drone sans GPS (Betaflight)
- Blocs en **unités physiques** : décollage / altitude (m, m/s), avancer / reculer / crabe (m, m/s),
  rotation (°, °/s), stationnaire (s), atterrissage + désarmement.
- **Modèle cinématique calibrable** (gaz de stationnaire, gain de montée, vitesse par degré d'inclinaison,
  compensation de tension) converti en voies RC **1000–2000 µs** envoyées en `MSP_SET_RAW_RC` à 50 Hz.
- Vue de dessus (m), profil de hauteur avec **plafond**, timeline, **simulation à blanc**.
- **Arrêt d'urgence** (barre Espace / Échap), **homme mort** (coupure si l'interface se tait 1,5 s),
  vérification **armé + mode ANGLE** avant tout gaz.

### Guides intégrés
Un guide pas à pas (matériel, flashage, paramétrage iNav / Betaflight, commandes CLI copiables) est intégré
sous chaque onglet.

---

## Garde‑fous bloquants

Aucune mission n'est **exportée** ni **envoyée** à la carte de vol si :
- la mission est vide, ou un point (départ, waypoint, POI) a des coordonnées nulles `(0, 0)` ;
- le **point de départ** n'est pas défini (les altitudes envoyées sont relatives au décollage) ;
- le relief n'a pas pu être obtenu pour tous les points ;
- la trajectoire passe **sous la marge de sécurité** (tronçons entre points, départ et retour compris) ;
- aile volante : vitesse sous **1,3 × la vitesse de décrochage**, ou **pente** de montée / descente excessive.

Après un envoi USB, la mission n'est **sauvegardée en EEPROM** que si la relecture point par point est
identique et que la FC la déclare valide et complète. Sinon, rien n'est sauvegardé et l'application affiche
« NE PAS VOLER » : redémarrez la FC pour effacer la mission restée en mémoire vive.

Le séquenceur refuse toute séquence qui dépasse le plafond, l'inclinaison ou les gaz maximum, qui ne se
termine pas par un atterrissage, ou qui fait chuter les gaz sous la moitié du stationnaire.

---

## Installation (Windows 10 / 11)

1. Téléchargez la dernière version sur la page
   **[Releases](https://github.com/ae-a11yfyf/drone-mission-planner/releases/latest)** :
   `Drone-Mission-Planner-v1.0.1-windows-x64.exe` et son fichier `.sha256`.
2. *(Recommandé)* Vérifiez l'intégrité du fichier dans PowerShell, puis comparez au contenu du `.sha256` :
   ```powershell
   Get-FileHash .\Drone-Mission-Planner-v1.0.1-windows-x64.exe -Algorithm SHA256
   ```
3. Lancez directement **`Drone-Mission-Planner-v1.0.1-windows-x64.exe`** : c'est un fichier unique et autonome,
   rien à décompresser ni à installer. Le premier démarrage prend quelques secondes (décompression interne).
4. L'exécutable n'est pas signé : si Windows SmartScreen s'affiche, cliquez sur *Informations complémentaires*
   puis *Exécuter quand même*. Certains antivirus peuvent signaler à tort un exécutable PyInstaller non signé :
   vérifiez alors l'empreinte SHA-256 ci-dessus.

L'application utilise le composant **Microsoft Edge WebView2**, déjà présent sur Windows 11 et sur les
Windows 10 à jour. Une connexion Internet est nécessaire pour les fonds de carte et le relief.

---

## Consignes de sécurité avant chaque vol

- Respectez la réglementation de votre pays (en France : catégorie ouverte, **120 m** max, zones interdites,
  vol à vue). Vérifiez les zones sur **Géoportail – Restrictions UAS**.
- **Vérifiez la mission sur la carte et sur la coupe** : aucun tronçon rouge, aucune alerte bloquante.
- Placez le **point de départ** à l'endroit exact du décollage ; gardez le point 1 à moins de 100 m.
- Après l'envoi, **relisez la mission dans INAV Configurator** (*Mission Control*) avant le premier vol.
- Attendez le **fix GPS 3D** (au moins 6 satellites) ; testez le **RTH** et le **failsafe** au préalable.
- Gardez la radiocommande en main et le doigt sur l'interrupteur de **reprise manuelle** pendant tout le vol.
- Séquenceur intérieur : premiers essais **sans hélices**, puis hélices protégées, pièce dégagée, personne à
  proximité, interrupteur **MSP OVERRIDE** prêt à être coupé (désarmement immédiat).
- Batterie : décollez seulement si le pire retour au départ reste sous le seuil d'alerte (75 % par défaut).

---

## Utiliser depuis les sources

```powershell
git clone https://github.com/ae-a11yfyf/drone-mission-planner.git
cd drone-mission-planner
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

python run.py             # application de bureau
python run.py --browser   # interface dans le navigateur (développement)
python -m pytest          # suite de tests (échec au moindre avertissement)
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1   # tests + exe unique de release (dossier release\)
```
Python **3.11 ou plus récent** ; développé et testé avec **Python 3.14** sous Windows 11.

### Architecture
```
run.py                 serveur local FastAPI (127.0.0.1, jeton de session) + fenêtre PyWebView
backend/
  geo/                 géodésie, simplification RDP, quadrillage, relief, virages, géocodage
  mission/             altitudes, profil, garde-fous, batterie, aile volante, conversion iNav, exports
  fc/                  protocole MSP v1/v2, ports COM, client iNav, gestion de la liaison
  indoor/              séquenceur : modèles, cinématique, trames RC, exécution temps réel, état FC
  routes/              API HTTP locale
frontend/              interface (HTML/CSS/JS modules, Leaflet, Chart.js, polices embarquées)
tests/                 pytest : unités, FC simulée, bout en bout (fichiers et trames comparés valeur par valeur)
```

---

## Confidentialité

- Aucune télémétrie, aucun compte, aucune donnée envoyée au développeur.
- Pour calculer le relief et afficher la carte, l'application interroge des services publics :
  **IGN Géoplateforme** (tuiles, altimétrie, géocodage), **Open‑Meteo** et **Open‑Elevation** (altimétrie de
  repli), **OpenStreetMap** (tuiles). Les **coordonnées de vos points** leur sont transmises à cette fin.
- Les profils d'appareils sont stockés localement dans `%APPDATA%\Drone Mission Planner\profiles.json`,
  le journal dans `%LOCALAPPDATA%\Drone Mission Planner\`.
- Le serveur interne n'écoute que sur `127.0.0.1` et exige un jeton de session aléatoire.

---

## Licences & crédits

- Fonds de carte et altimétrie © **IGN** – Géoplateforme ; © contributeurs **OpenStreetMap**.
- [Leaflet](https://leafletjs.com) (BSD‑2‑Clause), [Chart.js](https://www.chartjs.org) (MIT).
- Polices [Inter](https://rsms.me/inter/) et [JetBrains Mono](https://www.jetbrains.com/lp/mono/)
  (SIL Open Font License 1.1, textes dans `frontend/fonts/`).
- Python : FastAPI, Uvicorn, Pydantic, httpx, pyserial, pywebview, PyInstaller.

**Licence du projet :** [MIT](LICENSE) — utilisation, modification et redistribution libres, sans aucune garantie (voir l'avertissement de sécurité en tête de ce document).
