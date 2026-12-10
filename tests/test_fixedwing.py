import asyncio
import math

import pytest

from backend.geo.geodesy import LocalProjection, haversine_m
from backend.geo.turns import smooth_path, turn_radius_m
from backend.mission.altitude import resolve_mission
from backend.mission.analysis import analyze
from backend.mission.safety import ensure_flyable
from backend.mission.fixedwing import min_safe_speed, segment_slopes_deg, stall_problem
from backend.mission.inav_mapper import MissionBuildError
from backend.geo.elevation import ElevationService
from backend.models import Mission
from tests.conftest import func_provider


def fw_mission(**overrides) -> Mission:
    base = {
        "vehicle": "fixedwing",
        "home": {"lat": 45.0, "lon": 5.0},
        "waypoints": [{"lat": 45.0005, "lon": 5.0, "agl": 60}, {"lat": 45.005, "lon": 5.0, "agl": 60},
                      {"lat": 45.005, "lon": 5.006, "agl": 60}],
        "battery": {"speed_ms": 15},
        "settings": {"end_action": "loiter"},
    }
    return Mission.model_validate({**base, **overrides})


def resolve(m, svc):
    return asyncio.run(resolve_mission(m, svc))


# --- rayon de virage ---------------------------------------------------------------
@pytest.mark.parametrize("speed, bank, expected", [
    (15, 30, 39.7),   # 225 / (9.80665 × 0.5774)
    (20, 45, 40.8),   # 400 / 9.80665
    (10, 60, 5.9),
])
def test_turn_radius(speed, bank, expected):
    assert turn_radius_m(speed, bank) == pytest.approx(expected, abs=0.1)


def test_turn_radius_invalid():
    with pytest.raises(ValueError):
        turn_radius_m(0, 30)
    with pytest.raises(ValueError):
        turn_radius_m(10, 90)


def test_smooth_right_angle_is_a_true_arc():
    pts = [(45.0, 5.0), (45.002, 5.0), (45.002, 5.003)]  # nord puis est : virage à 90°
    r = 50.0
    smoothed = smooth_path(pts, r)
    assert smoothed.tight_turns == ()
    assert smoothed.points[0] == pts[0] and smoothed.points[-1] == pts[-1]
    proj = LocalProjection.around(pts)
    corner = proj.to_xy(pts[1])
    center = (corner[0] + r, corner[1] - r)  # centre de l'arc pour un virage à droite
    arc = [proj.to_xy(p) for p in smoothed.points[1:-1]]
    assert len(arc) >= 9
    for x, y in arc:
        assert math.hypot(x - center[0], y - center[1]) == pytest.approx(r, rel=1e-3)
    # le tracé lissé coupe le coin : plus court que le tracé brut
    raw = haversine_m(pts[0], pts[1]) + haversine_m(pts[1], pts[2])
    smooth_len = sum(haversine_m(a, b) for a, b in zip(smoothed.points, smoothed.points[1:]))
    assert smooth_len < raw


def test_smooth_detects_tight_turn_and_straight_line():
    tight = smooth_path([(45.0, 5.0), (45.0003, 5.0), (45.0003, 5.0004)], 100)  # segments ~33 m
    assert tight.tight_turns == (1,)
    straight = smooth_path([(45.0, 5.0), (45.001, 5.0), (45.002, 5.0)], 50)
    assert len(straight.points) == 3
    assert smooth_path([(45, 5), (45.1, 5)], 10).points == ((45, 5), (45.1, 5))
    with pytest.raises(ValueError):
        smooth_path([(45, 5)], 0)


# --- décrochage -----------------------------------------------------------------
def test_stall_speed_check():
    ok = fw_mission()
    assert min_safe_speed(ok) == pytest.approx(11.7) and stall_problem(ok) is None
    slow = fw_mission(battery={"speed_ms": 10})
    assert "décrochage" in stall_problem(slow)
    assert stall_problem(Mission.model_validate({"battery": {"speed_ms": 2}})) is None  # multirotor


def test_stall_blocks_upload(flat_elevation):
    with pytest.raises(MissionBuildError, match="décrochage"):
        ensure_flyable(resolve(fw_mission(battery={"speed_ms": 10}), flat_elevation))


# --- pentes ------------------------------------------------------------------------
@pytest.mark.parametrize("rise_m, steep", [(30, False), (200, True)])
def test_slope_detection(rise_m, steep):
    # WP1 → WP2 ≈ 500 m ; le relief monte de rise_m : pente = atan(rise / 500)
    terrain = func_provider(lambda lat, lon: 100.0 + (rise_m if lat > 45.004 else 0.0))
    m = fw_mission()
    r = resolve(m, ElevationService(providers=[("T", terrain)]))
    slopes = segment_slopes_deg(r)
    assert slopes[1] == pytest.approx(math.degrees(math.atan2(rise_m, haversine_m((45.0005, 5), (45.005, 5)))), abs=0.1)
    a = analyze(r)
    assert (1 in a["fixed_wing"]["steep_segments"]) is steep
    assert any(a["profile"]["steep"]) is steep
    assert any("trop raide" in w["text"] for w in a["warnings"]) is steep


def test_dive_limit_uses_dive_angle():
    terrain = func_provider(lambda lat, lon: 300.0 if lat < 45.004 else 100.0)
    m = fw_mission(fixed_wing={"max_dive_deg": 10, "max_climb_deg": 40})
    a = analyze(resolve(m, ElevationService(providers=[("T", terrain)])))
    assert 1 in a["fixed_wing"]["steep_segments"]
    assert any("Descente trop raide" in w["text"] for w in a["warnings"])


def test_fixed_wing_analysis_payload(flat_elevation):
    m = fw_mission(fixed_wing={"loiter_radius_m": 20}, pois=[{"id": "p", "lat": 45.001, "lon": 5.0}],
                   waypoints=[{"lat": 45.0005, "lon": 5.0, "poi_id": "p"}, {"lat": 45.005, "lon": 5.0},
                              {"lat": 45.005, "lon": 5.006}])
    a = analyze(resolve(m, flat_elevation))
    fw = a["fixed_wing"]
    assert fw["turn_radius_m"] == pytest.approx(39.7, abs=0.1)
    assert len(fw["smooth_path"]) > len(m.waypoints) + 1
    assert fw["loiter_too_tight"]
    text = " ".join(w["text"] for w in a["warnings"])
    assert "Rayon d'orbite" in text and "POI" in text


def test_multirotor_has_no_fixed_wing_report(flat_elevation):
    m = Mission.model_validate({"waypoints": [{"lat": 45, "lon": 5}, {"lat": 45.001, "lon": 5}]})
    assert analyze(resolve(m, flat_elevation))["fixed_wing"] is None
