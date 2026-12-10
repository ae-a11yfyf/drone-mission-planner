"""
Stockage des profils d'appareils (« Mon 5 pouces GPS », « Mon aile FPV »).

Un seul fichier JSON (%APPDATA%/Drone Mission Planner/profiles.json) : le nom d'un profil n'est
jamais utilisé comme chemin. Écriture atomique (fichier temporaire + os.replace) ;
un fichier corrompu est mis de côté (.bak) au lieu de faire planter l'application.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from .config import MAX_PROFILES
from .models import DeviceProfile

log = logging.getLogger(__name__)


class ProfileError(ValueError):
    """Opération sur les profils impossible."""


class ProfileStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()

    def _read(self) -> dict[str, dict]:
        if not self._path.exists():
            return {}
        try:
            text = self._path.read_text(encoding="utf-8")
        except OSError as exc:  # verrou temporaire (antivirus, OneDrive…) : surtout ne rien écraser
            raise ProfileError(f"Fichier de profils momentanément inaccessible : {exc}") from exc
        except UnicodeDecodeError:
            return self._quarantine("encodage invalide")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return self._quarantine("JSON invalide")
        return data if isinstance(data, dict) else self._quarantine("format inattendu")

    def _quarantine(self, reason: str) -> dict[str, dict]:
        """Met de côté un fichier réellement corrompu (sauvegarde horodatée, jamais écrasée)."""
        backup = self._path.with_name(f"{self._path.stem}.{datetime.now():%Y%m%d-%H%M%S-%f}.bak")
        log.warning("Profils illisibles (%s) : sauvegarde dans %s", reason, backup)
        try:
            os.replace(self._path, backup)
        except OSError as exc:
            raise ProfileError(f"Profils corrompus et impossibles à mettre de côté : {exc}") from exc
        return {}

    def _write(self, data: dict[str, dict]) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as exc:
            raise ProfileError(f"Enregistrement des profils impossible : {exc}") from exc

    def list(self) -> list[DeviceProfile]:
        with self._lock:
            raw = self._read()
        profiles = []
        for name, item in sorted(raw.items(), key=lambda kv: kv[0].lower()):
            try:
                profiles.append(DeviceProfile.model_validate(item))
            except ValidationError:
                log.warning("Profil « %s » invalide ignoré", name)
        return profiles

    def save(self, profile: DeviceProfile) -> DeviceProfile:
        with self._lock:
            data = self._read()
            if profile.name not in data and len(data) >= MAX_PROFILES:
                raise ProfileError(f"Nombre maximal de profils atteint ({MAX_PROFILES})")
            self._write({**data, profile.name: profile.model_dump()})
        return profile

    def delete(self, name: str) -> None:
        with self._lock:
            data = self._read()
            if name not in data:
                raise ProfileError(f"Profil « {name} » introuvable")
            self._write({k: v for k, v in data.items() if k != name})
