"""
Bout en bout « golden » : JSON exact envoyé par l'interface → API → fichiers exportés et trames MSP
réellement écrites sur le port série virtuel. Chaque valeur attendue est calculée à la main
(relief plat à 100 m : AMSL = 100 + AGL + marge ; relatif départ = AGL + marge).
"""
import struct

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import APP_VERSION
from backend.fc import manager as manager_mod
from backend.fc.manager import FcManager
from backend.geo.elevation import ElevationService
from backend.profiles import ProfileStore
from tests.conftest import FakeInav, const_provider, func_provider

H = {"X-App-Token": "t"}
FW_DEFAULTS = {"stall_speed_ms": 9, "bank_angle_deg": 30, "max_climb_deg": 15, "max_dive_deg": 15,
               "loiter_radius_m": 40, "loiter_direction": "cw"}
SETTINGS = {"safety_margin_m": 20, "end_action": "rth", "land_after_rth": True, "repeat_count": 0,
            "photo_trigger_dist_m": 0, "inav_alt_mode": "relative"}
BATTERY = {"capacity_mah": 1800, "avg_current_a": 14, "speed_ms": 8, "climb_rate_ms": 3, "alert_ratio": 0.75}


def wp(lat, lon, agl=30, hold_s=0, photo=False, poi_id=None):
    return {"lat": lat, "lon": lon, "agl": agl, "hold_s": hold_s, "photo": photo, "poi_id": poi_id}


def ui_payload(**over):
    """Forme exacte de toMissionPayload() (frontend/js/mission.js)."""
    base = {"vehicle": "multirotor", "fixed_wing": FW_DEFAULTS, "home": {"lat": 45.0, "lon": 5.0},
            "waypoints": [wp(45.0005, 5.0), wp(45.001, 5.001, agl=40, hold_s=10, photo=True, poi_id="p1"),
                          wp(45.0015, 5.0, poi_id="p1")],
            "pois": [{"id": "p1", "lat": 45.001, "lon": 5.002, "height": 5}],
            "settings": SETTINGS, "battery": BATTERY}
    return {**base, **over}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(manager_mod, "MSP_PROBE_TIMEOUT_S", 0.05)
    fc = FakeInav()
    elevation = ElevationService(providers=[("Plat", const_provider(100.0))])
    app = create_app(token="t", allowed_hosts={"testserver"}, elevation=elevation, profile_store=ProfileStore(tmp_path / "p.json"),
                     fc_manager=FcManager(serial_factory=lambda d: fc, port_lister=lambda: []))
    client = TestClient(app)
    client.post("/api/fc/connect", json={"port": "COM3"}, headers=H)
    return client, fc


def wpl_rows(client, mission):
    res = client.post("/api/mission/export", json={"mission": mission, "format": "ardupilot"}, headers=H)
    assert res.status_code == 200, res.json()
    text = res.json()["data"]["content"]
    assert text.endswith("\n") and "\r" not in text
    lines = text.split("\n")[:-1]
    assert lines[0] == "QGC WPL 110"
    return [line.split("\t") for line in lines[1:]]


def sent_waypoints(fc):
    """Décode chaque trame MSP_SET_WP écrite sur le port (MSP v1 : '$M<', taille, 209, payload, XOR)."""
    out = []
    for f in fc.raw_writes:
        if f[:3] == b"$M<" and f[4] == 209:
            size = f[3]
            checksum = 0
            for b in f[3:5 + size]:
                checksum ^= b
            assert size == 21 and f[-1] == checksum and len(f) == 6 + size
            out.append(struct.unpack("<BBiiihhhB", f[5:5 + size]))
    return out


def upload(client, mission, **opts):
    return client.post("/api/fc/upload", json={"mission": mission, "save": True, "verify": True, **opts}, headers=H)


# --- 1. Multirotor : tracé complet ------------------------------------------------------------
GOLDEN_WPL_A = [
    "0 1 0 16 0 0 0 0 45 5 100 1",              # Home, repère 0 (AMSL), altitude sol 100 m
    "1 0 3 178 1 8 -1 0 0 0 0 1",               # vitesse sol 8 m/s
    "2 0 3 22 0 0 0 0 0 0 50 1",                # décollage à 50 m (relatif)
    "3 0 3 16 0 0 0 0 45.0005 5 50 1",          # P1 : 30 AGL + 20 marge
    "4 0 3 201 0 0 0 0 45.001 5.002 5 1",       # ROI = POI (5 m de haut)
    "5 0 3 16 10 0 0 0 45.001 5.001 60 1",      # P2 : stationnaire 10 s, 40 + 20
    "6 0 3 203 0 0 0 0 1 0 0 1",                # photo (param5 = 1)
    "7 0 3 16 0 0 0 0 45.0015 5 50 1",          # P3
    "8 0 3 20 0 0 0 0 0 0 0 1",                 # RTL
]
GOLDEN_MSP_A = [  # n°, action, lat×1e7, lon×1e7, alt cm, p1, p2, p3, flag
    (1, 1, 450005000, 50000000, 5000, 800, 0, 0, 0),
    (2, 5, 450010000, 50020000, 0, 0, 0, 0, 0),
    (3, 3, 450010000, 50010000, 6000, 10, 800, 2, 0),
    (4, 1, 450015000, 50000000, 5000, 800, 0, 0, 0),
    (5, 4, 0, 0, 0, 1, 0, 0, 0xA5),
]


def test_multirotor_flow_waypoints_file_mission_file_and_msp(env):
    client, fc = env
    analysis = client.post("/api/mission/analyze", json=ui_payload(), headers=H).json()["data"]
    assert analysis["blockers"] == [] and analysis["inav_item_count"] == 5
    assert [" ".join(r) for r in wpl_rows(client, ui_payload())] == GOLDEN_WPL_A

    xml = client.post("/api/mission/export", json={"mission": ui_payload(), "format": "inav"}, headers=H).json()["data"]["content"]
    assert xml.split("\n") == [
        '<?xml version="1.0" encoding="utf-8"?>', "<mission>",
        f'  <version value="{APP_VERSION}" />',
        '  <mwp cx="5.0000000" cy="45.0000000" home-x="5.0000000" home-y="45.0000000" zoom="16" />',
        '  <missionitem no="1" action="WAYPOINT" lat="45.0005000" lon="5.0000000" alt="50" parameter1="800" parameter2="0" parameter3="0" flag="0" />',
        '  <missionitem no="2" action="SET_POI" lat="45.0010000" lon="5.0020000" alt="0" parameter1="0" parameter2="0" parameter3="0" flag="0" />',
        '  <missionitem no="3" action="POSHOLD_TIME" lat="45.0010000" lon="5.0010000" alt="60" parameter1="10" parameter2="800" parameter3="2" flag="0" />',
        '  <missionitem no="4" action="WAYPOINT" lat="45.0015000" lon="5.0000000" alt="50" parameter1="800" parameter2="0" parameter3="0" flag="0" />',
        '  <missionitem no="5" action="RTH" lat="0.0000000" lon="0.0000000" alt="0" parameter1="1" parameter2="0" parameter3="0" flag="165" />',
        "</mission>", "",
    ]

    report = upload(client, ui_payload()).json()["data"]
    assert report == {"sent": 5, "verified": True, "mismatches": [], "saved": True, "fc_waypoint_count": 5,
                      "fc_mission_valid": True, "settings_applied": {}}
    assert sent_waypoints(fc) == GOLDEN_MSP_A
    assert fc.saved


# --- 2. Modifications à l'écran : déplacer, changer l'altitude, supprimer ----------------------
def test_user_edits_reach_files_and_frames(env):
    client, fc = env
    m = ui_payload()
    w1, _w2, w3 = m["waypoints"]
    edited = {**m, "waypoints": [{**w1, "lat": 45.0006, "lon": 5.0001}, {**w3, "agl": 45}]}  # déplacer P1, P3 à 45 m, supprimer P2
    assert [" ".join(r) for r in wpl_rows(client, edited)] == [
        "0 1 0 16 0 0 0 0 45 5 100 1",
        "1 0 3 178 1 8 -1 0 0 0 0 1",
        "2 0 3 22 0 0 0 0 0 0 50 1",
        "3 0 3 16 0 0 0 0 45.0006 5.0001 50 1",
        "4 0 3 201 0 0 0 0 45.001 5.002 5 1",
        "5 0 3 16 0 0 0 0 45.0015 5 65 1",
        "6 0 3 20 0 0 0 0 0 0 0 1",
    ]
    upload(client, edited)
    assert sent_waypoints(fc) == [
        (1, 1, 450006000, 50001000, 5000, 800, 0, 0, 0),
        (2, 5, 450010000, 50020000, 0, 0, 0, 0, 0),
        (3, 1, 450015000, 50000000, 6500, 800, 0, 0, 0),
        (4, 4, 0, 0, 0, 1, 0, 0, 0xA5),
    ]
    assert len(fc.waypoints) == 4  # l'ancienne mission (5 items) est remplacée, pas complétée


def test_altitude_mode_amsl_and_land_end(env):
    client, fc = env
    m = ui_payload(settings={**SETTINGS, "inav_alt_mode": "amsl", "end_action": "land"})
    upload(client, m)
    frames = sent_waypoints(fc)
    assert frames[0] == (1, 1, 450005000, 50000000, 15000, 800, 0, 1, 0)  # 150 m AMSL, p3 bit0
    assert frames[-1] == (5, 8, 450015000, 50000000, 15000, 800, 100, 1, 0xA5)  # LAND : sol du site 100 m AMSL
    rows = wpl_rows(client, m)
    assert rows[-1] == "8 0 3 21 0 0 0 0 45.0015 5 0 1".split()  # ArduPilot : NAV_LAND (remplace le RTL)


# --- 3. Bascule aile volante : orbites, JUMP, réglages FC ----------------------------------------
def fw_payload():
    return ui_payload(vehicle="fixedwing", pois=[],
                      fixed_wing={**FW_DEFAULTS, "loiter_radius_m": 60, "loiter_direction": "ccw"},
                      waypoints=[wp(45.0005, 5.0, agl=60), wp(45.005, 5.0, agl=60, hold_s=20), wp(45.005, 5.006, agl=60)],
                      settings={**SETTINGS, "safety_margin_m": 30, "end_action": "loiter", "repeat_count": 1},
                      battery={**BATTERY, "speed_ms": 15})


def test_fixed_wing_flow(env):
    client, fc = env
    assert [" ".join(r) for r in wpl_rows(client, fw_payload())] == [
        "0 1 0 16 0 0 0 0 45 5 100 1",
        "1 0 3 178 0 15 -1 0 0 0 0 1",              # vitesse AIR 15 m/s
        "2 0 3 22 15 0 0 0 0 0 90 1",               # décollage, cabré 15°
        "3 0 3 16 0 0 0 0 45.0005 5 90 1",
        "4 0 3 19 20 0 -60 0 45.005 5 90 1",        # LOITER_TIME 20 s, rayon −60 = anti-horaire
        "5 0 3 16 0 0 0 0 45.005 5.006 90 1",
        "6 0 3 177 3 1 0 0 0 0 0 1",                # DO_JUMP vers la ligne 3, 1 répétition
        "7 0 3 17 0 0 -60 0 45.005 5.006 90 1",     # LOITER_UNLIM au dernier point
    ]
    report = upload(client, fw_payload(), apply_fw_settings=True).json()["data"]
    assert report["saved"] and report["fc_mission_valid"]
    assert report["settings_applied"] == {"nav_fw_loiter_radius": 6000, "fw_loiter_direction": 1}  # cm ; LEFT
    assert sent_waypoints(fc) == [
        (1, 1, 450005000, 50000000, 9000, 1500, 0, 0, 0),
        (2, 3, 450050000, 50000000, 9000, 20, 1500, 0, 0),
        (3, 1, 450050000, 50060000, 9000, 1500, 0, 0, 0),
        (4, 6, 0, 0, 0, 1, 1, 0, 0xA5),  # JUMP final : orbite infinie = fin de liste (pas d'action 2)
    ]


# --- 4. Garde-fous : rien n'est exporté ni écrit dans la FC ------------------------------------------
def ridge(lat, lon):
    return 300.0 if 45.0009 < lat < 45.0011 else 100.0


@pytest.mark.parametrize("mission, provider, expected", [
    (ui_payload(waypoints=[]), None, "Aucun"),
    (ui_payload(home=None), None, "Point de départ non défini"),
    (ui_payload(waypoints=[wp(45.0005, 5.0), wp(0.0, 0.0)]), None, "Coordonnées nulles"),
    (ui_payload(home={"lat": 0.0, "lon": 0.0}), None, "Coordonnées nulles"),
    (ui_payload(pois=[]), func_provider(ridge), "marge de sécurité"),
    ({**fw_payload(), "battery": {**BATTERY, "speed_ms": 10}}, None, "décrochage"),
    (fw_payload(), func_provider(lambda lat, lon: 100.0 + (400.0 if lat > 45.004 else 0.0)), "trop raide"),
    (ui_payload(), func_provider(lambda lat, lon: None), "Relief indisponible"),
])
def test_guards_block_exports_and_upload(env, mission, provider, expected):
    client, fc = env
    if provider is not None:
        client.app.state.elevation = ElevationService(providers=[("Test", provider)])
    for fmt in ("ardupilot", "inav"):
        res = client.post("/api/mission/export", json={"mission": mission, "format": fmt}, headers=H)
        assert res.status_code == 400 and expected in res.json()["error"], res.json()
    res = upload(client, mission)
    assert res.status_code == 400 and expected in res.json()["error"]
    assert fc.waypoints == {} and not fc.saved  # aucune trame SET_WP n'a atteint la FC


def test_interface_field_typo_is_rejected(env):
    """Un champ mal nommé côté interface ne doit jamais être ignoré en silence."""
    client, fc = env
    bad = ui_payload(settings={**SETTINGS, "rth_at_end": True})
    res = upload(client, bad)
    assert res.status_code == 422 and "rth_at_end" in res.json()["error"]
    bad_wp = ui_payload(waypoints=[{**wp(45.0005, 5.0), "alt": 50}])
    assert client.post("/api/mission/analyze", json=bad_wp, headers=H).status_code == 422
    assert fc.waypoints == {}


def test_blockers_shown_in_analysis(env):
    client, _ = env
    a = client.post("/api/mission/analyze", json=ui_payload(home=None), headers=H).json()["data"]
    assert a["blockers"] and a["warnings"][0]["blocking"] and "Point de départ" in a["warnings"][0]["text"]


# --- 5. Liaison série : coupure brutale ------------------------------------------------------------------
def test_link_lost_during_upload_is_reported_and_not_saved(env):
    import serial
    client, fc = env
    original = fc.write
    count = {"n": 0}

    def unplugged(data):
        count["n"] += 1
        if count["n"] > 3:
            raise serial.SerialException("périphérique USB retiré")
        return original(data)

    fc.write = unplugged
    res = upload(client, ui_payload())
    assert res.status_code == 409 and "Échec de l'envoi" in res.json()["error"]
    assert not fc.saved


def test_fc_silent_mid_upload_times_out(env):
    client, fc = env
    fc.silent = True
    res = upload(client, ui_payload())
    assert res.status_code == 409 and "Pas de réponse" in res.json()["error"]
    assert not fc.saved
