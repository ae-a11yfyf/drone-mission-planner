"""
Bout en bout du séquenceur sans GPS : séquence (JSON de l'interface) → plan → trames MSP_SET_RAW_RC
écrites sur le port, comparées valeur par valeur ; arrêts de sécurité et fermeture de l'application.
"""
import struct
import time

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.fc import manager as manager_mod
from backend.fc.manager import FcManager
from backend.fc.transport import MspTransport
from backend.indoor.fcstate import FlightModeProbe
from backend.indoor.kinematics import build_plan
from backend.indoor.models import IndoorSequence
from backend.indoor.runner import STOP_BURST_FRAMES, IndoorRunner
from backend.profiles import ProfileStore
from tests.conftest import FakeInav

H = {"X-App-Token": "t"}
# Séquence par défaut de l'interface (GET /api/indoor/defaults)
UI_STEPS = [
    {"type": "takeoff", "target_z_m": 1.0, "vz_ms": 0.5},
    {"type": "move", "direction": "forward", "distance_m": 2.0, "speed_ms": 0.5},
    {"type": "yaw", "angle_deg": 90, "mode": "relative", "rate_dps": 45},
    {"type": "move", "direction": "forward", "distance_m": 1.5, "speed_ms": 0.5},
    {"type": "hover", "duration_s": 2.0},
    {"type": "land", "vz_ms": 0.3},
]
# Voies AETR + AUX1 (armement) + AUX2 (ANGLE) + AUX3-4, calculées à la main :
#   décollage 0,5 m/s : 42 + 8×0,5 = 46 % → 1460 ; avancer 0,5 m/s : 6,25° → 1500 + 6,25/55×500 = 1557,
#   gaz 42/cos(6,25°) = 42,25 % → 1423 ; lacet 45/200×500 = 112,5 → 1612 ; descente 0,3 : 42 − 2,4 → 1396.
GOLDEN = [  # (libellé, durée s, [Roll, Pitch, Gaz, Lacet, AUX1, AUX2, AUX3, AUX4])
    ("Désarmé (gaz coupés)", 1.0, [1500, 1500, 1000, 1500, 1000, 1500, 1000, 1000]),
    ("Armement (gaz coupés)", 1.0, [1500, 1500, 1000, 1500, 1900, 1500, 1000, 1000]),
    ("Décollage → 1.00 m", 2.0, [1500, 1500, 1460, 1500, 1900, 1500, 1000, 1000]),
    ("Avancer 2.00 m", 4.0, [1500, 1557, 1423, 1500, 1900, 1500, 1000, 1000]),
    ("Rotation +90° (relative)", 2.0, [1500, 1500, 1420, 1612, 1900, 1500, 1000, 1000]),
    ("Avancer 1.50 m", 3.0, [1500, 1557, 1423, 1500, 1900, 1500, 1000, 1000]),
    ("Stationnaire 2.0 s", 2.0, [1500, 1500, 1420, 1500, 1900, 1500, 1000, 1000]),
    ("Atterrissage → 0.00 m", 1 / 0.3, [1500, 1500, 1396, 1500, 1900, 1500, 1000, 1000]),
    ("Coupure moteurs (disarm)", 0.5, [1500, 1500, 1000, 1500, 1000, 1500, 1000, 1000]),
]
DISARMED = GOLDEN[0][2]


def test_plan_matches_hand_computed_channels(flat_elevation, tmp_path):
    client = TestClient(create_app(token="t", allowed_hosts={"testserver"}, elevation=flat_elevation,
                                   profile_store=ProfileStore(tmp_path / "p.json")))
    defaults = client.get("/api/indoor/defaults", headers=H).json()["data"]
    assert defaults["steps"] == UI_STEPS
    plan = client.post("/api/indoor/plan", json={"steps": UI_STEPS}, headers=H).json()["data"]
    assert plan["flyable"] and plan["errors"] == []
    assert plan["total_s"] == pytest.approx(sum(d for _, d, _ in GOLDEN), abs=1e-3)
    seq = IndoorSequence.model_validate({"steps": UI_STEPS})
    from backend.indoor.rc import channel_values
    from backend.indoor.kinematics import RcCommand
    for seg, (label, duration, channels) in zip(plan["segments"], GOLDEN, strict=True):
        assert seg["label"] == label and seg["duration"] == pytest.approx(duration, abs=1e-3)
        assert channel_values(RcCommand(**seg["rc"]), seq.calibration) == channels
    final = plan["segments"][-1]["end"]
    assert final["z"] == 0 and final["x"] == pytest.approx(1.5) and final["y"] == pytest.approx(2.0)


class SimClock:
    def __init__(self, runner_ref):
        self.t, self.ref = 0.0, runner_ref

    def __call__(self):
        return self.t

    def sleep(self, dt):
        self.t += dt
        if self.ref:
            self.ref[0].heartbeat()


def rc_frames(fc):
    out = []
    for f in fc.raw_writes:
        if f[:3] == b"$M<" and f[4] == 200:
            checksum = 0
            for b in f[3:-1]:
                checksum ^= b
            assert f[3] == 16 and f[-1] == checksum
            out.append(list(struct.unpack("<8H", f[5:-1])))
    return out


def test_streamed_frames_follow_the_plan_value_by_value():
    seq = IndoorSequence.model_validate({"steps": UI_STEPS})
    fc = FakeInav(variant=b"BTFL")
    ref = []
    clock = SimClock(ref)
    runner = IndoorRunner(fc, build_plan(seq), seq.calibration, FlightModeProbe(MspTransport(fc, timeout_s=0.2, retries=1)),
                          clock=clock, sleep=clock.sleep)
    ref.append(runner)
    runner.run()
    assert runner.status().completed and runner.status().stopped_reason is None
    frames = rc_frames(fc)
    distinct = [f for i, f in enumerate(frames) if i == 0 or f != frames[i - 1]]
    assert distinct == [ch for _, _, ch in GOLDEN]  # chaque segment, dans l'ordre, avec ses valeurs exactes
    # durée de chaque segment ≈ nombre de trames ÷ 50 Hz (± 1 trame)
    runs, current, count = [], frames[0], 0
    for f in frames[:-STOP_BURST_FRAMES]:
        if f == current:
            count += 1
        else:
            runs.append(count)
            current, count = f, 1
    runs.append(count)
    assert len(runs) == len(GOLDEN)
    for got, (_, duration, _) in zip(runs, GOLDEN):
        assert abs(got - duration * 50) <= 1.5
    assert frames[-STOP_BURST_FRAMES:] == [DISARMED] * STOP_BURST_FRAMES
    assert not fc.armed


@pytest.fixture
def live(tmp_path, monkeypatch, flat_elevation):
    monkeypatch.setattr(manager_mod, "MSP_PROBE_TIMEOUT_S", 0.05)
    fc = FakeInav(variant=b"BTFL")
    mgr = FcManager(serial_factory=lambda d: fc, port_lister=lambda: [])
    app = create_app(token="t", allowed_hosts={"testserver"}, elevation=flat_elevation, fc_manager=mgr,
                     profile_store=ProfileStore(tmp_path / "p.json"))
    return app, fc, mgr


def test_closing_the_app_stops_an_ongoing_flight(live):
    app, fc, mgr = live
    with TestClient(app) as client:  # le « with » exécute le cycle de vie complet (démarrage + arrêt)
        client.post("/api/fc/connect", json={"port": "COM3"}, headers=H)
        body = {"steps": [UI_STEPS[0], {"type": "hover", "duration_s": 30}, UI_STEPS[-1]], "confirm_clear_area": True}
        assert client.post("/api/indoor/start", json=body, headers=H).json()["data"]["running"]
        time.sleep(0.3)
        # Pendant le vol : connexion et envoi de mission refusés immédiatement (pas d'attente bloquante)
        res = client.post("/api/fc/connect", json={"port": "COM3"}, headers=H)
        assert res.status_code == 409 and "séquence intérieure" in res.json()["error"]
    # Sortie du « with » = fermeture de l'application : le vol est coupé proprement
    assert not mgr.indoor_status()["running"]
    assert mgr.indoor_status()["stopped_reason"] == "Déconnexion demandée"
    assert rc_frames(fc)[-1] == DISARMED
