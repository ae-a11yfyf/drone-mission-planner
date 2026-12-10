"""Séquenceur intérieur : conversion mètres/degrés → canaux RC → trames MSP_SET_RAW_RC."""
import struct

import pytest
from pydantic import ValidationError

from backend.indoor.kinematics import (
    RcCommand, build_plan, normalize_deg, pct_to_us, plan_to_dict, sample_plan, stick_us, throttle_pct,
)
from backend.indoor.models import Calibration, IndoorSequence
from backend.indoor.rc import channel_values, failsafe_command, raw_rc_frame, raw_rc_payload
from backend.indoor.runner import STOP_BURST_FRAMES, IndoorRunner

CAL = Calibration()  # stationnaire 42 %, gain 8 %/(m/s), 0,08 m/s par degré, limite 55°, lacet 200°/s


def seq(*steps, ceiling=2.5, **cal) -> IndoorSequence:
    return IndoorSequence.model_validate({"steps": list(steps), "ceiling_m": ceiling, "calibration": cal})


TAKEOFF = {"type": "takeoff", "target_z_m": 1.0, "vz_ms": 0.5}
LAND = {"type": "land", "vz_ms": 0.25}


# --- conversions physiques → µs -------------------------------------------------------
@pytest.mark.parametrize("vz, comp, tilt, expected_pct", [
    (0.0, 0, 0, 42.0),        # stationnaire
    (0.5, 0, 0, 46.0),        # montée 0,5 m/s : +4 %
    (-0.25, 0, 0, 40.0),      # descente
    (0.0, -10, 0, 37.8),      # LiPo pleine (4,35 V) : -10 %
    (0.0, 0, 10, 42.65),      # 10° d'inclinaison : portance verticale conservée (÷ cos 10°)
])
def test_throttle_model(vz, comp, tilt, expected_pct):
    cal = Calibration(battery_comp_pct=comp)
    assert throttle_pct(cal, vz, tilt) == pytest.approx(expected_pct, abs=0.01)


def test_pct_to_us_and_sticks():
    assert pct_to_us(42) == 1420 and pct_to_us(-5) == 1000 and pct_to_us(150) == 2000
    assert stick_us(10, 55, 1) == 1591 and stick_us(10, 55, -1) == 1409
    assert stick_us(100, 55, 1) == 2000  # saturation au plein manche
    assert normalize_deg(190) == -170 and normalize_deg(-200) == 160


# --- plan complet -------------------------------------------------------------------------
def test_full_plan_positions_durations_and_rc():
    p = build_plan(seq(
        TAKEOFF,
        {"type": "move", "direction": "forward", "distance_m": 2.0, "speed_ms": 0.8},
        {"type": "yaw", "angle_deg": 90, "rate_dps": 45},
        {"type": "move", "direction": "forward", "distance_m": 1.5, "speed_ms": 0.8},
        {"type": "move", "direction": "left", "distance_m": 1.0, "speed_ms": 0.8},
        {"type": "hover", "duration_s": 2},
        LAND,
    ))
    assert p.flyable, p.errors
    labels = [s.label for s in p.segments]
    assert labels[0].startswith("Désarmé") and labels[1].startswith("Armement") and labels[-1].startswith("Coupure")
    low, arm, takeoff, fwd, yaw, fwd2, left, hover, land, cut = p.segments
    # Betaflight : interrupteur d'armement vu BAS (gaz coupés) avant d'être levé, gaz toujours coupés à l'armement
    assert low.rc == RcCommand(throttle=1000, armed=False)
    # durées exactes
    assert [round(s.duration, 3) for s in p.segments] == [1.0, 1.0, 2.0, 2.5, 2.0, 1.875, 1.25, 2.0, 4.0, 0.5]
    assert p.total_s == pytest.approx(18.125)
    # positions (x = droite, y = avant initial)
    assert (fwd.end.x, fwd.end.y, fwd.end.z) == pytest.approx((0, 2, 1))
    assert yaw.end.yaw_deg == 90
    assert (fwd2.end.x, fwd2.end.y) == pytest.approx((1.5, 2))  # après 90° à droite, « avant » = +x
    assert (left.end.x, left.end.y) == pytest.approx((1.5, 3))  # « gauche » = +y quand le nez pointe vers +x
    assert land.end.z == 0 and cut.end == land.end
    # commandes RC
    assert arm.rc == RcCommand(throttle=1000, armed=True)
    assert takeoff.rc.throttle == 1460 and takeoff.rc.pitch == 1500
    assert fwd.rc.pitch == 1591 and fwd.rc.roll == 1500 and fwd.rc.throttle == 1426  # 42,65 % → 1426,5 µs
    assert left.rc.roll == 1409
    assert yaw.rc.yaw == 1612 and yaw.rc.throttle == 1420  # 45/200 × 500 = 112,5 → 1612 (arrondi au pair)
    assert land.rc.throttle == 1400 and cut.rc == RcCommand(armed=False)


def test_backward_right_and_absolute_yaw():
    p = build_plan(seq(
        TAKEOFF,
        {"type": "move", "direction": "backward", "distance_m": 1.0, "speed_ms": 0.4},
        {"type": "move", "direction": "right", "distance_m": 0.5, "speed_ms": 0.4},
        {"type": "yaw", "angle_deg": 170, "mode": "absolute"},
        {"type": "yaw", "angle_deg": -170, "mode": "absolute"},  # plus court chemin : +20°
        LAND,
    ))
    back, right, yaw1, yaw2 = p.segments[3:7]
    assert back.rc.pitch == 1455  # 0,4 m/s → 5° → 1500 − 45,45
    assert (back.end.x, back.end.y) == pytest.approx((0, -1))
    assert right.rc.roll == 1545 and (right.end.x, right.end.y) == pytest.approx((0.5, -1))
    assert yaw1.end.yaw_deg == 170 and yaw2.end.yaw_deg == pytest.approx(190)
    assert yaw2.rc.yaw > 1500 and yaw2.duration == pytest.approx(20 / 45)


@pytest.mark.parametrize("steps, kwargs, message", [
    ([{"type": "move"}, LAND], {}, "décoller"),
    ([TAKEOFF], {}, "atterrissage"),
    ([{"type": "takeoff", "target_z_m": 3.0}, LAND], {"ceiling": 2.5}, "plafond"),
    ([TAKEOFF, {"type": "move", "speed_ms": 3.0}, LAND], {}, "inclinaison"),  # 37,5° > 20°
    ([{"type": "takeoff", "target_z_m": 1.0, "vz_ms": 3.0}, LAND], {}, "gaz"),  # 66 % > max 60 % (ci-dessous)
    ([TAKEOFF, TAKEOFF, LAND], {}, "déjà en vol"),
    ([TAKEOFF, {"type": "yaw", "rate_dps": 300}, LAND], {}, "lacet"),
    ([TAKEOFF, LAND, TAKEOFF, LAND], {}, "après atterrissage"),  # la FC ne réarmerait pas gaz levés
    ([TAKEOFF, {"type": "land", "vz_ms": 1.0}], {}, "chute"),  # gaz calculés < 50 % du stationnaire
])
def test_unsafe_sequences_are_refused(steps, kwargs, message):
    cal = {"max_throttle_pct": 60} if message == "gaz" else {"climb_gain_pct_per_ms": 60} if message == "chute" else {}
    p = build_plan(seq(*steps, **kwargs, **cal))
    assert not p.flyable
    assert any(message in e for e in p.errors), p.errors


def test_warnings_near_ceiling_and_noop_blocks():
    p = build_plan(seq({"type": "takeoff", "target_z_m": 2.3}, {"type": "altitude", "target_z_m": 2.3},
                       {"type": "yaw", "angle_deg": 0}, LAND, ceiling=2.5))
    texts = " ".join(w["text"] for w in p.warnings)
    assert p.flyable and "plafond" in texts and "ignoré" in texts


def test_angle_limit_caps_tilt():
    p = build_plan(seq(TAKEOFF, {"type": "move", "speed_ms": 1.2}, LAND, angle_limit_deg=12, max_tilt_deg=40))
    assert any("15°" in e and "12°" in e for e in p.errors)


def test_samples_and_dict():
    p = build_plan(seq(TAKEOFF, {"type": "hover", "duration_s": 1}, LAND))
    samples = sample_plan(p)
    assert samples[0]["t"] == 0 and samples[-1]["t"] == pytest.approx(p.total_s)
    assert max(s["z"] for s in samples) == pytest.approx(1.0)
    assert all(a["t"] <= b["t"] for a, b in zip(samples, samples[1:]))
    d = plan_to_dict(p)
    assert d["flyable"] and d["segments"][2]["rc"]["throttle"] == 1460


# --- trames MSP_SET_RAW_RC -------------------------------------------------------------------
def xor(data: bytes) -> int:
    out = 0
    for b in data:
        out ^= b
    return out


def test_channel_mapping_and_aux():
    rc = RcCommand(roll=1591, pitch=1409, yaw=1613, throttle=1460, armed=True)
    assert channel_values(rc, CAL) == [1591, 1409, 1460, 1613, 1900, 1500, 1000, 1000]
    taer = Calibration(channel_map="taer", mode_channel=6, mode_value_us=1200, channel_count=6)
    assert channel_values(RcCommand(armed=False), taer) == [1000, 1500, 1500, 1500, 1000, 1200]


def test_raw_rc_frame_exact_bytes():
    rc = RcCommand(roll=1500, pitch=1591, yaw=1500, throttle=1427, armed=True)
    frame = raw_rc_frame(rc, CAL)
    payload = struct.pack("<8H", 1500, 1591, 1427, 1500, 1900, 1500, 1000, 1000)
    assert frame == b"$M<" + bytes([16, 200]) + payload + bytes([xor(bytes([16, 200]) + payload)])
    assert frame[:3] == b"$M<" and frame[3] == 16 and frame[4] == 200 and len(frame) == 22
    assert raw_rc_frame(rc, CAL, prefer_v1=False).startswith(b"$X<")


def test_raw_rc_rejects_out_of_range():
    with pytest.raises(ValueError):
        raw_rc_payload([999, 1500])
    assert channel_values(failsafe_command(), CAL)[2] == 1000 and channel_values(failsafe_command(), CAL)[4] == 1000


@pytest.mark.parametrize("bad", [{"channel_map": "AETT"}, {"arm_channel": 9}, {"mode_channel": 5},
                                 {"mode_channel": None}])  # mode ANGLE obligatoire
def test_calibration_validation(bad):
    with pytest.raises(ValidationError):
        Calibration.model_validate(bad)


# --- exécuteur temps réel ---------------------------------------------------------------------
class SimClock:
    def __init__(self):
        self.t = 0.0
        self.hooks = []

    def __call__(self):
        return self.t

    def sleep(self, dt):
        self.t += dt
        for hook in self.hooks:
            hook(self.t)


class RecordingPort:
    in_waiting = 0

    def __init__(self):
        self.frames = []

    def write(self, data):
        self.frames.append(bytes(data))

    def read(self, n=1):
        return b""

    def reset_input_buffer(self):
        pass

    def close(self):
        pass


def decode(frame: bytes) -> list[int]:
    assert frame[:3] == b"$M<" and frame[4] == 200 and frame[-1] == xor(frame[3:-1])
    return list(struct.unpack(f"<{frame[3] // 2}H", frame[5:-1]))


SHORT = seq(TAKEOFF, {"type": "hover", "duration_s": 1}, LAND)  # 1 + 1 + 2 + 1 + 4 + 0,5 = 9,5 s


class StubProbe:
    """Pré-vol simulé : `problem` = message renvoyé au moment du décollage (None = FC prête)."""

    def __init__(self, problem=None, load_error=None):
        self.problem, self.load_error, self.verified_at = problem, load_error, []

    def load(self):
        if self.load_error:
            from backend.indoor.fcstate import PreflightError
            raise PreflightError(self.load_error)

    def verify_ready(self):
        self.verified_at.append(True)
        return self.problem


def make_runner(plan_seq=SHORT, beat=True, timeout=1.5, probe=None, port=None):
    clock, port = SimClock(), port or RecordingPort()
    runner = IndoorRunner(port, build_plan(plan_seq), plan_seq.calibration, probe or StubProbe(),
                          clock=clock, sleep=clock.sleep, heartbeat_timeout_s=timeout)
    if beat:
        clock.hooks.append(lambda t: runner.heartbeat())
    return runner, port, clock


def test_runner_streams_whole_plan_then_disarms():
    probe = StubProbe()
    runner, port, _ = make_runner(probe=probe)
    runner.run()
    status = runner.status()
    assert status.completed and not status.running and status.stopped_reason is None
    assert probe.verified_at == [True]  # vérifié une seule fois, au décollage
    frames = [decode(f) for f in port.frames]
    assert len(frames) == pytest.approx(9.5 * 50 + STOP_BURST_FRAMES, abs=2)
    assert frames[0][2] == 1000 and frames[0][4] == 1000    # désarmé, gaz coupés
    assert frames[60][2] == 1000 and frames[60][4] == 1900  # armé, gaz coupés (t = 1,2 s)
    assert frames[110][2] == 1460                           # en montée (t = 2,2 s)
    assert all(f[5] == 1500 for f in frames)                # mode ANGLE demandé en permanence
    assert all(f[2] == 1000 and f[4] == 1000 for f in frames[-STOP_BURST_FRAMES:])  # désarmé à la fin


def test_takeoff_aborted_when_fc_not_ready():
    runner, port, _ = make_runner(probe=StubProbe(problem="La FC n'a pas armé"))
    runner.run()
    assert runner.status().stopped_reason == "La FC n'a pas armé" and not runner.status().completed
    assert all(decode(f)[2] == 1000 for f in port.frames)  # aucun gaz n'a jamais été envoyé


def test_preflight_load_failure_sends_no_flight_frames():
    runner, port, _ = make_runner(probe=StubProbe(load_error="Mode ANGLE non configuré"))
    runner.run()
    assert "ANGLE" in runner.status().stopped_reason
    assert len(port.frames) == STOP_BURST_FRAMES and all(decode(f)[4] == 1000 for f in port.frames)


# --- intégration avec la FC simulée (comportement Betaflight) -------------------------------------
def fc_runner(fc, plan_seq=SHORT):
    from backend.fc.transport import MspTransport
    from backend.indoor.fcstate import FlightModeProbe
    return make_runner(plan_seq, probe=FlightModeProbe(MspTransport(fc, timeout_s=0.2, retries=1)), port=fc)


def test_integration_betaflight_arms_and_flies():
    from tests.conftest import FakeInav
    fc = FakeInav(variant=b"BTFL")
    runner, _, _ = fc_runner(fc)
    runner.run()
    assert runner.status().completed and runner.status().stopped_reason is None
    assert not fc.armed  # désarmé à la fin


@pytest.mark.parametrize("setup, reason", [
    (lambda fc: setattr(fc, "arming_allowed", False), "n'a pas armé"),  # ex. accéléro non calibré
    (lambda fc: setattr(fc, "box_ids", [0, 2]), "ANGLE non configuré"),
    (lambda fc: setattr(fc, "box_ids", [1]), "ARM"),
])
def test_integration_unsafe_fc_states_abort(setup, reason):
    from tests.conftest import FakeInav
    fc = FakeInav(variant=b"BTFL")
    setup(fc)
    runner, port, _ = fc_runner(fc)
    runner.run()
    assert reason in runner.status().stopped_reason
    rc = [decode(f) for f in port.raw_writes if f[:3] == b"$M<" and f[4] == 200]
    assert all(ch[2] == 1000 for ch in rc)  # jamais de gaz


def test_integration_angle_switch_not_active_aborts():
    from tests.conftest import FakeInav
    fc = FakeInav(variant=b"BTFL")
    runner, _, _ = fc_runner(fc, seq(TAKEOFF, LAND, mode_value_us=1000))  # valeur hors plage ANGLE de la FC
    runner.run()
    assert "ANGLE inactif" in runner.status().stopped_reason


def test_dead_man_switch_triggers_emergency_stop():
    runner, port, _ = make_runner(beat=False, timeout=0.5)
    runner.run()
    status = runner.status()
    assert not status.completed and "homme mort" in status.stopped_reason
    flying = len(port.frames) - STOP_BURST_FRAMES
    assert flying == pytest.approx(0.5 * 50, abs=2)
    assert all(decode(f)[2] == 1000 and decode(f)[4] == 1000 for f in port.frames[-STOP_BURST_FRAMES:])


def test_user_emergency_stop_mid_flight():
    runner, port, clock = make_runner()
    clock.hooks.append(lambda t: runner.emergency_stop("Barre Espace") if t >= 3.0 else None)
    runner.run()
    assert runner.status().stopped_reason == "Barre Espace" and not runner.status().completed
    assert decode(port.frames[-1])[2] == 1000 and decode(port.frames[-1])[4] == 1000
    assert len(port.frames) < 4 * 50 + STOP_BURST_FRAMES


def test_serial_error_stops_cleanly():
    import serial
    runner, port, clock = make_runner()
    calls = {"n": 0}

    def flaky(data):
        calls["n"] += 1
        if calls["n"] == 10:
            raise serial.SerialException("câble débranché")
        port.frames.append(bytes(data))

    port.write = flaky
    runner.run()
    assert "liaison série" in runner.status().stopped_reason


def test_unflyable_plan_is_rejected_by_runner():
    with pytest.raises(ValueError, match="non exécutable"):
        IndoorRunner(RecordingPort(), build_plan(seq(TAKEOFF)), CAL, StubProbe())


# --- API ----------------------------------------------------------------------------------------
@pytest.fixture
def api(flat_elevation, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app import create_app
    from backend.fc import manager as manager_mod
    from backend.fc.manager import FcManager
    from backend.profiles import ProfileStore
    from tests.conftest import FakeInav

    monkeypatch.setattr(manager_mod, "MSP_PROBE_TIMEOUT_S", 0.05)
    fc = FakeInav(variant=b"BTFL")
    mgr = FcManager(serial_factory=lambda d: fc, port_lister=lambda: [])
    app = create_app(token="t", allowed_hosts={"testserver"}, elevation=flat_elevation, fc_manager=mgr,
                     profile_store=ProfileStore(tmp_path / "p.json"))
    return TestClient(app), fc, mgr


H = {"X-App-Token": "t"}


def test_api_defaults_and_plan(api):
    client, _, _ = api
    d = client.get("/api/indoor/defaults", headers=H).json()["data"]
    assert d["calibration"]["hover_throttle_pct"] == 42 and d["ceiling_m"] == 2.5
    assert set(d["step_defaults"]) == {"takeoff", "altitude", "move", "yaw", "hover", "land"}
    plan = client.post("/api/indoor/plan", json={"steps": d["steps"]}, headers=H).json()["data"]
    assert plan["flyable"] and plan["total_s"] > 10 and plan["samples"]
    bad = client.post("/api/indoor/plan", json={"steps": [{"type": "move", "distance_m": -1}]}, headers=H)
    assert bad.status_code == 422


def test_api_live_run_safety_and_emergency_stop(api):
    client, fc, mgr = api
    body = {"steps": [TAKEOFF, {"type": "hover", "duration_s": 5}, LAND]}
    assert client.post("/api/indoor/start", json={**body, "confirm_clear_area": True}, headers=H).status_code == 409  # non connecté
    client.post("/api/fc/connect", json={"port": "COM3"}, headers=H)
    res = client.post("/api/indoor/start", json=body, headers=H)
    assert res.status_code == 409 and "zone est dégagée" in res.json()["error"]
    unsafe = client.post("/api/indoor/start", json={"steps": [TAKEOFF], "confirm_clear_area": True}, headers=H)
    assert unsafe.status_code == 409 and "atterrissage" in unsafe.json()["error"]
    started = client.post("/api/indoor/start", json={**body, "confirm_clear_area": True}, headers=H).json()["data"]
    assert started["running"]
    # double-clic : le 2e démarrage est refusé immédiatement (jamais mis en file d'attente)
    second = client.post("/api/indoor/start", json={**body, "confirm_clear_area": True}, headers=H)
    assert second.status_code == 409 and "déjà en cours" in second.json()["error"]
    assert client.post("/api/indoor/heartbeat", headers=H).json()["data"]["running"]
    assert client.get("/api/fc/status", headers=H).json()["data"].get("busy")  # port réservé à l'exécuteur
    stopped = client.post("/api/indoor/stop", headers=H).json()["data"]
    assert stopped["stopped_reason"].startswith("Arrêt d'urgence")
    mgr._indoor.join(timeout=3)
    assert not client.get("/api/indoor/status", headers=H).json()["data"]["running"]
    raw = [f for f in fc.raw_writes if f[:3] == b"$M<" and f[4] == 200]
    assert raw and decode(raw[-1])[2] == 1000 and decode(raw[-1])[4] == 1000  # dernière trame : gaz coupés, désarmé
