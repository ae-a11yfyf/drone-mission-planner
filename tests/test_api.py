import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.fc import manager as manager_mod
from backend.fc.manager import FcManager
from backend.profiles import ProfileStore
from tests.conftest import FakeInav

TOKEN = "secret-token"
HEADERS = {"X-App-Token": TOKEN}
MISSION = {
    "home": {"lat": 45.0, "lon": 5.0},
    "waypoints": [{"lat": 45.001, "lon": 5.0}, {"lat": 45.002, "lon": 5.001, "hold_s": 5}],
}


@pytest.fixture
def fc():
    return FakeInav()


@pytest.fixture
def client(flat_elevation, fc, monkeypatch, tmp_path):
    monkeypatch.setattr(manager_mod, "MSP_PROBE_TIMEOUT_S", 0.05)
    mgr = FcManager(serial_factory=lambda d: fc, port_lister=lambda: [])
    app = create_app(token=TOKEN, allowed_hosts={"testserver"}, elevation=flat_elevation, fc_manager=mgr,
                     profile_store=ProfileStore(tmp_path / "profiles.json"))
    return TestClient(app)


FW_MISSION = {**MISSION, "vehicle": "fixedwing", "battery": {"speed_ms": 15},
              "settings": {"end_action": "loiter"}, "fixed_wing": {"loiter_radius_m": 50, "loiter_direction": "ccw"}}


def test_vehicle_presets_endpoint(client):
    data = client.get("/api/vehicles", headers=HEADERS).json()["data"]
    assert set(data["presets"]) == {"multirotor", "fixedwing"}
    assert data["rules"]["wp1_max_distance_m"] == 100


def test_profiles_crud(client):
    body = {"name": "Mon Aile Volante FPV", "vehicle": "fixedwing", "weight_g": 1200,
            "battery": {"capacity_mah": 6000, "avg_current_a": 7, "speed_ms": 15}}
    assert client.put("/api/profiles", json=body, headers=HEADERS).json()["data"]["weight_g"] == 1200
    listed = client.get("/api/profiles", headers=HEADERS).json()["data"]["profiles"]
    assert [p["name"] for p in listed] == ["Mon Aile Volante FPV"]
    assert client.put("/api/profiles", json={"name": "../evil"}, headers=HEADERS).status_code == 422
    assert client.delete("/api/profiles/Mon Aile Volante FPV", headers=HEADERS).json()["data"]["deleted"]
    assert client.delete("/api/profiles/absent", headers=HEADERS).status_code == 400


def test_fixed_wing_upload_applies_loiter_settings(client, fc):
    client.post("/api/fc/connect", json={"port": "COM4"}, headers=HEADERS)
    rep = client.post("/api/fc/upload", json={"mission": FW_MISSION, "apply_fw_settings": True}, headers=HEADERS).json()["data"]
    assert rep["saved"] and rep["settings_applied"] == {"nav_fw_loiter_radius": 5000, "fw_loiter_direction": 1}
    assert fc.settings[b"nav_fw_loiter_radius"] == (5000).to_bytes(2, "little")
    last = fc.waypoints[max(fc.waypoints)]
    # orbite infinie = pas d'item final : le dernier point (orbite temporisée 5 s) porte 0xA5
    assert len(fc.waypoints) == 2 and last[1] == 3 and last[-1] == 0xA5 and rep["fc_mission_valid"]


def test_fixed_wing_stall_blocks_upload(client, fc):
    client.post("/api/fc/connect", json={"port": "COM4"}, headers=HEADERS)
    slow = {**FW_MISSION, "battery": {"speed_ms": 8}}
    res = client.post("/api/fc/upload", json={"mission": slow}, headers=HEADERS)
    assert res.status_code == 400 and "décrochage" in res.json()["error"]
    assert fc.waypoints == {}
    analysis = client.post("/api/mission/analyze", json=slow, headers=HEADERS).json()["data"]
    assert analysis["fixed_wing"]["turn_radius_m"] > 0
    assert any(w["level"] == "danger" and "décrochage" in w["text"] for w in analysis["warnings"])


def test_security_guard(client):
    assert client.get("/api/health").status_code == 403
    assert client.get("/api/health", headers=HEADERS).json()["data"]["name"] == "Drone Mission Planner"
    assert client.get("/api/health", headers={**HEADERS, "Host": "evil.com"}).status_code == 403


def test_frontend_served_without_token(client):
    res = client.get("/")
    assert res.status_code == 200 and "Drone Mission Planner" in res.text


def test_simplify_and_survey(client):
    pts = [{"lat": 45 + i * 1e-5, "lon": 5.0} for i in range(50)]
    res = client.post("/api/geo/simplify", json={"points": pts, "epsilon_m": 2}, headers=HEADERS).json()
    assert res["success"] and len(res["data"]["points"]) == 2
    poly = [{"lat": 45.0, "lon": 5.0}, {"lat": 45.0, "lon": 5.002}, {"lat": 45.002, "lon": 5.002}, {"lat": 45.002, "lon": 5.0}]
    res = client.post("/api/geo/survey", json={"polygon": poly, "spacing_m": 40}, headers=HEADERS).json()
    assert len(res["data"]["points"]) >= 4


def test_validation_and_domain_errors(client):
    res = client.post("/api/geo/simplify", json={"points": [{"lat": 99, "lon": 0}]}, headers=HEADERS)
    assert res.status_code == 422 and not res.json()["success"] and "invalide" in res.json()["error"]
    poly = [{"lat": 45.0, "lon": 5.0}, {"lat": 45.0, "lon": 5.5}, {"lat": 45.5, "lon": 5.5}]
    res = client.post("/api/geo/survey", json={"polygon": poly, "spacing_m": 2}, headers=HEADERS)
    assert res.status_code == 400 and "espacement" in res.json()["error"]


def test_analyze_and_export(client):
    assert client.post("/api/mission/analyze", json={}, headers=HEADERS).json()["data"] is None
    data = client.post("/api/mission/analyze", json=MISSION, headers=HEADERS).json()["data"]
    assert data["inav_item_count"] == 3 and data["battery"]["flight_time_s"] > 0
    assert data["waypoints"][0]["amsl_m"] == 150.0
    exp = client.post("/api/mission/export", json={"mission": MISSION, "format": "inav"}, headers=HEADERS).json()["data"]
    assert exp["filename"].endswith(".mission") and "<missionitem" in exp["content"]
    exp = client.post("/api/mission/export", json={"mission": MISSION, "format": "ardupilot"}, headers=HEADERS).json()["data"]
    assert exp["content"].startswith("QGC WPL 110")
    res = client.post("/api/mission/export", json={"mission": {}, "format": "inav"}, headers=HEADERS)
    assert res.status_code == 400


def test_upload_and_export_blocked_without_terrain(fc, monkeypatch):
    from backend.geo.elevation import ElevationService

    async def offline(_c, pts):
        return [None] * len(pts)

    monkeypatch.setattr(manager_mod, "MSP_PROBE_TIMEOUT_S", 0.05)
    mgr = FcManager(serial_factory=lambda d: fc, port_lister=lambda: [])
    app = create_app(token=TOKEN, allowed_hosts={"testserver"},
                     elevation=ElevationService(providers=[("Off", offline)]), fc_manager=mgr)
    c = TestClient(app)
    c.post("/api/fc/connect", json={"port": "COM4"}, headers=HEADERS)
    res = c.post("/api/fc/upload", json={"mission": MISSION}, headers=HEADERS)
    assert res.status_code == 400 and "Relief" in res.json()["error"]
    assert fc.waypoints == {}  # rien n'a été écrit dans la FC
    res = c.post("/api/mission/export", json={"mission": MISSION, "format": "inav"}, headers=HEADERS)
    assert res.status_code == 400
    analysis = c.post("/api/mission/analyze", json=MISSION, headers=HEADERS).json()["data"]
    assert analysis["terrain_available"] is False


def test_fc_endpoints_full_flow(client, fc):
    assert client.get("/api/fc/ports", headers=HEADERS).json()["data"]["ports"] == []
    assert client.get("/api/fc/status", headers=HEADERS).json()["data"] == {"connected": False}
    res = client.post("/api/fc/upload", json={"mission": MISSION}, headers=HEADERS)
    assert res.status_code == 409
    st = client.post("/api/fc/connect", json={"port": "COM4"}, headers=HEADERS).json()["data"]
    assert st["connected"]
    rep = client.post("/api/fc/upload", json={"mission": MISSION, "save": True}, headers=HEADERS).json()["data"]
    assert rep["sent"] == 3 and rep["saved"] and rep["fc_mission_valid"]
    assert client.post("/api/fc/upload", json={"mission": {}}, headers=HEADERS).status_code == 400
    assert client.post("/api/fc/disconnect", headers=HEADERS).json()["data"] == {"connected": False}
