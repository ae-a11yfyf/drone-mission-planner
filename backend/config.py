"""Configuration centralisée de l'application (aucune valeur magique ailleurs)."""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Drone Mission Planner"
APP_SLUG = "drone-mission-planner"  # User-Agent HTTP, nom de fichier journal
APP_VERSION = "1.0.0"
HOST = "127.0.0.1"

# --- Altimétrie -------------------------------------------------------------
IGN_ALTI_URL = "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json"
IGN_ALTI_RESOURCE = "ign_rge_alti_wld"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/elevation"
OPEN_ELEVATION_URL = "https://api.open-elevation.com/api/v1/lookup"
ELEVATION_TIMEOUT_S = 8.0
ELEVATION_BATCH = 100
ELEVATION_MIN_VALID_M = -500.0  # l'IGN renvoie -99999 hors couverture
ELEVATION_CACHE_MAX = 200_000

# --- Géocodage (recherche d'adresse) ---------------------------------------
IGN_GEOCODE_URL = "https://data.geopf.fr/geocodage/search"
GEOCODE_LIMIT = 6

# --- Profil altimétrique ----------------------------------------------------
PROFILE_MAX_SAMPLES = 300
PROFILE_STEP_LADDER_M = (5, 10, 20, 25, 50, 100, 200, 500, 1000, 2000)

# --- Tracé ------------------------------------------------------------------
MAX_SURVEY_POINTS = 500
MAX_SURVEY_LINES = 400
TURN_ARC_STEP_DEG = 10.0

# --- Physique / sécurité ----------------------------------------------------
GRAVITY_MS2 = 9.80665
MAX_LEGAL_HEIGHT_M = 120.0  # catégorie ouverte UE
WP1_MAX_DISTANCE_M = 100.0  # au-delà : transit long à basse altitude après décollage
STALL_SAFETY_FACTOR = 1.3  # vitesse de croisière mini = 1,3 × vitesse de décrochage

# Profils par défaut de chaque type d'appareil (source unique, servie au frontend).
VEHICLE_PRESETS: dict[str, dict] = {
    "multirotor": {
        "label": "Drone (multirotor)",
        "battery_label": "LiPo 6S 1800 mAh",
        "battery": {"capacity_mah": 1800, "avg_current_a": 14, "speed_ms": 10, "climb_rate_ms": 3, "alert_ratio": 0.75},
        "default_agl": 30,
        "safety_margin_m": 20,
        "end_action": "rth",
    },
    "fixedwing": {
        "label": "Aile volante (fixed wing)",
        "battery_label": "Li-Ion 4S2P 6000 mAh",
        "battery": {"capacity_mah": 6000, "avg_current_a": 7, "speed_ms": 15, "climb_rate_ms": 2.5, "alert_ratio": 0.75},
        "default_agl": 60,
        "safety_margin_m": 30,
        "end_action": "loiter",
    },
}

# --- Profils d'appareils utilisateur ---------------------------------------
PROFILES_FILE = Path(os.environ.get("APPDATA") or Path.home()) / APP_NAME / "profiles.json"
MAX_PROFILES = 50

# --- Liaison série / MSP ----------------------------------------------------
SERIAL_BAUDRATE = 115200
SERIAL_READ_TIMEOUT_S = 0.05
SERIAL_WRITE_TIMEOUT_S = 1.0
MSP_TIMEOUT_S = 1.0
MSP_PROBE_TIMEOUT_S = 0.6
MSP_SAVE_TIMEOUT_S = 5.0  # écriture flash lente sur F7/H7
MSP_PREFLIGHT_TIMEOUT_S = 0.1  # MSP_STATUS en vol : court, pour ne pas interrompre le flux RC (failsafe)
MSP_RETRIES = 3
FC_STATUS_LOCK_TIMEOUT_S = 0.3

# VID/PID USB courants des cartes de vol (iNav : STM32/AT32 VCP en natif).
KNOWN_FC_USB_IDS: dict[tuple[int, int], str] = {
    (0x0483, 0x5740): "STM32 Virtual COM (FC)",
    (0x2E3C, 0x5740): "AT32 Virtual COM (FC)",
    (0x10C4, 0xEA60): "CP210x USB-UART",
    (0x1A86, 0x7523): "CH340 USB-UART",
    (0x0403, 0x6001): "FTDI USB-UART",
}
