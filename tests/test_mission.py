import asyncio

import pytest

from backend.geo.elevation import ElevationService
from backend.mission.altitude import choose_step, fill_missing, resolve_mission, sample_path
from backend.mission.analysis import analyze
from backend.mission.safety import ensure_flyable
from backend.mission.battery import estimate_battery
from backend.mission.export import ardupilot_waypoints
from backend.mission.inav_mapper import (
    NAV_WP_FLAG_LAST,
    P3_ALT_AMSL,
    P3_USER_ACTION_1,
    InavAction,
    InavWaypoint,
    MissionBuildError,
    build_inav_items,
)
from backend.models import BatteryParams, Mission
from tests.conftest import func_provider


def mission(**overrides) -> Mission:
    base = {
        "home": {"lat": 45.0, "lon": 5.0},
        "waypoints": [
            {"lat": 45.0005, "lon": 5.0, "agl": 30},
            {"lat": 45.002, "lon": 5.001, "agl": 40, "hold_s": 10, "photo": True, "poi_id": "p1"},
            {"lat": 45.003, "lon": 5.0, "agl": 30, "poi_id": "p1"},
            {"lat": 45.004, "lon": 5.0, "agl": 30},
        ],
        "pois": [{"id": "p1", "lat": 45.0025, "lon": 5.002, "height": 5}],
        "settings": {"safety_margin_m": 20},
        "battery": {"speed_ms": 8},
    }
    return Mission.model_validate({**base, **overrides})


def resolve(m: Mission, elevation: ElevationService):
    return asyncio.run(resolve_mission(m, elevation))


def texts(analysis: dict) -> list[str]:
    return [w["text"] for w in analysis["warnings"]]


# --- altitudes -----------------------------------------------------------------
def test_choose_step_and_sampling():
    assert choose_step(100) == 5
    assert choose_step(10_000) == 50
    samples = sample_path([(45.0, 5.0), (45.001, 5.0)], 20)
    assert samples[0].t == 0 and samples[-1].t == 1.0
    assert samples[-1].distance_m == pytest.approx(111.2, rel=1e-2)
    assert len(samples) == 7
    assert sample_path([], 10) == []
    assert len(sample_path([(45, 5)], 10)) == 1
    assert len(sample_path([(45, 5), (45, 5), (45.001, 5)], 50)) == 5


def test_fill_missing():
    assert fill_missing([None, 5.0, None, 7.0]) == [5.0, 5.0, 5.0, 7.0]
    assert fill_missing([None, None]) == [0.0, 0.0]


def test_resolve_altitudes_with_terrain(flat_elevation):
    r = resolve(mission(), flat_elevation)
    wp = r.waypoints[0]
    assert wp.terrain_m == 100 and wp.height_m == 50 and wp.amsl_m == 150 and wp.rel_home_m == 50
    assert r.waypoints[1].gimbal_pitch_deg < 0
    assert r.terrain_available and r.elevation_sources == ("Fake",)


def test_resolve_without_points_raises(flat_elevation):
    with pytest.raises(ValueError):
        resolve(Mission(), flat_elevation)


def test_home_defaults_to_first_waypoint(flat_elevation):
    assert resolve(mission(home=None), flat_elevation).home == (45.0005, 5.0)


# --- batterie : plusieurs scénarios ------------------------------------------------
P = BatteryParams(capacity_mah=1000, avg_current_a=36, speed_ms=10, climb_rate_ms=5)


@pytest.mark.parametrize("end_action, distance, time_s", [
    ("rth", 2001, 200),      # aller + retour
    ("loiter", 1000.5, 100),  # orbite infinie : retour non compté
    ("land", 1000.5, 110),   # aller + descente de 50 m à 5 m/s
])
def test_battery_end_actions(end_action, distance, time_s):
    est = estimate_battery((45.0, 5.0), 100.0, [(45.009, 5.0, 100.0)], [0], P, end_action, land_height_m=50)
    assert est.total_distance_m == pytest.approx(distance, rel=1e-2)
    assert est.flight_time_s == pytest.approx(time_s, rel=1e-2)
    assert est.consumption_mah == pytest.approx(time_s * 10, rel=1e-2)  # 36 A = 10 mAh/s
    assert est.worst_rth_ratio == pytest.approx(2.0, rel=1e-2)  # pire RTH toujours évalué
    assert est.alert and est.critical_wp_index == 0


def test_battery_climb_limited_and_holds():
    params = BatteryParams(capacity_mah=10_000, avg_current_a=10, speed_ms=10, climb_rate_ms=1)
    est = estimate_battery((45.0, 5.0), 0.0, [(45.0001, 5.0, 100.0)], [30], params, "loiter")
    assert est.flight_time_s == pytest.approx(130, rel=1e-3)
    assert est.worst_rth_ratio > est.used_ratio and not est.alert


def test_battery_fixed_wing_long_endurance():
    # Aile Li-Ion 6000 mAh à 7 A et 15 m/s : 10 km aller-retour = 667 s × 1,944 mAh/s ≈ 1296 mAh (22 %)
    params = BatteryParams(capacity_mah=6000, avg_current_a=7, speed_ms=15, climb_rate_ms=2.5)
    est = estimate_battery((45.0, 5.0), 100.0, [(45.04497, 5.0, 100.0)], [0], params, "rth")
    assert est.total_distance_m == pytest.approx(10_000, rel=1e-2)
    assert est.flight_time_s == pytest.approx(667, rel=1e-2)
    assert est.consumption_mah == pytest.approx(1296, rel=1e-2)
    assert est.used_ratio == pytest.approx(0.216, rel=1e-2)
    assert not est.alert


# --- iNav ------------------------------------------------------------------------
def test_inav_items_structure(flat_elevation):
    items = build_inav_items(resolve(mission(), flat_elevation))
    assert [it.action for it in items] == [
        InavAction.WAYPOINT, InavAction.SET_POI, InavAction.POSHOLD_TIME, InavAction.WAYPOINT,
        InavAction.SET_HEAD, InavAction.WAYPOINT, InavAction.RTH]
    assert [it.number for it in items] == list(range(1, 8))
    assert items[-1].flag == NAV_WP_FLAG_LAST and all(it.flag == 0 for it in items[:-1])
    assert items[0].alt_cm == 5000 and items[0].p1 == 800  # 8 m/s -> 800 cm/s
    hold = items[2]
    assert hold.p1 == 10 and hold.p2 == 800 and hold.p3 & P3_USER_ACTION_1
    assert items[4].p1 == -1 and items[-1].p1 == 1


def test_inav_amsl_mode_and_loiter_end(flat_elevation):
    """« Orbite infinie » = aucun item final : iNav maintient la position après le dernier item."""
    m = mission(settings={"inav_alt_mode": "amsl", "end_action": "loiter", "safety_margin_m": 0})
    items = build_inav_items(resolve(m, flat_elevation))
    assert items[0].alt_cm == 13000 and items[0].p3 & P3_ALT_AMSL
    end = items[-1]
    assert end.action == InavAction.WAYPOINT and end.flag == NAV_WP_FLAG_LAST
    assert (end.lat, end.lon, end.alt_cm) == (45.004, 5.0, 13000)
    assert all(int(it.action) != 2 for it in items)  # action 2 inexistante dans iNav
    assert not hasattr(InavAction, "POSHOLD_UNLIM")


def test_inav_land_end_action(flat_elevation):
    items = build_inav_items(resolve(mission(settings={"end_action": "land"}), flat_elevation))
    land = items[-1]
    assert land.action == InavAction.LAND and land.flag == NAV_WP_FLAG_LAST
    assert land.p1 == 800 and land.p2 == 0  # site au même niveau que le départ (relatif)


def test_inav_jump_repeat(flat_elevation):
    items = build_inav_items(resolve(mission(settings={"repeat_count": 2}), flat_elevation))
    jump = items[-2]
    assert jump.action == InavAction.JUMP and jump.p1 == 1 and jump.p2 == 2
    assert items[-1].action == InavAction.RTH
    # Le parcours commence et finit en cap libre (SET_HEAD -1 ≡ pas de POI) : rien à rétablir.
    assert items[-3].action == InavAction.WAYPOINT


def test_inav_jump_restores_free_heading(flat_elevation):
    m = mission(waypoints=[{"lat": 45.001, "lon": 5.0}, {"lat": 45.002, "lon": 5.0, "poi_id": "p1"},
                           {"lat": 45.003, "lon": 5.0, "poi_id": "p1"}], settings={"repeat_count": 1})
    items = build_inav_items(resolve(m, flat_elevation))
    assert items[-3].action == InavAction.SET_HEAD and items[-3].p1 == -1  # retour au cap libre du début
    assert items[-2].action == InavAction.JUMP and items[-2].p1 == 1


def test_inav_jump_restores_start_poi(flat_elevation):
    m = mission(waypoints=[{"lat": 45.001, "lon": 5.0, "poi_id": "p1"}, {"lat": 45.002, "lon": 5.0},
                           {"lat": 45.003, "lon": 5.0}], settings={"repeat_count": 1})
    items = build_inav_items(resolve(m, flat_elevation))
    actions = [it.action for it in items]
    assert actions == [InavAction.SET_POI, InavAction.WAYPOINT, InavAction.SET_HEAD, InavAction.WAYPOINT,
                       InavAction.WAYPOINT, InavAction.SET_POI, InavAction.JUMP, InavAction.RTH]
    assert items[6].p1 == 2  # cible = WP1 (item n°2), pas le SET_POI
    assert (items[5].lat, items[5].lon) == (items[0].lat, items[0].lon)


@pytest.mark.parametrize("waypoints", [
    [{"lat": 45.001, "lon": 5.0}],                    # [WP1, JUMP→1] : cible adjacente
    [{"lat": 45.001, "lon": 5.0, "poi_id": "p1"}],    # [SET_POI, WP1, JUMP→2]
])
def test_inav_jump_adjacent_target_rejected(waypoints, flat_elevation):
    with pytest.raises(MissionBuildError, match="JUMP"):
        build_inav_items(resolve(mission(waypoints=waypoints, settings={"repeat_count": 1}), flat_elevation))


def test_battery_counts_repeats(flat_elevation):
    once = analyze(resolve(mission(), flat_elevation))["battery"]
    thrice = analyze(resolve(mission(settings={"repeat_count": 2}), flat_elevation))["battery"]
    assert thrice["passes"] == 3
    assert thrice["flight_time_s"] > 2.5 * once["flight_time_s"]
    assert thrice["total_distance_m"] > 2.5 * once["total_distance_m"]
    assert 0 <= thrice["critical_wp_index"] < 4


def test_inav_fixed_wing_skips_poi(flat_elevation):
    m = mission(vehicle="fixedwing", battery={"speed_ms": 15})
    actions = [it.action for it in build_inav_items(resolve(m, flat_elevation))]
    assert InavAction.SET_POI not in actions and InavAction.SET_HEAD not in actions
    assert actions.count(InavAction.POSHOLD_TIME) == 1  # orbite temporisée


def test_inav_too_many_items_and_range_validation(flat_elevation):
    with pytest.raises(MissionBuildError):
        build_inav_items(resolve(mission(), flat_elevation), max_items=3)
    with pytest.raises(MissionBuildError, match="p1"):
        InavWaypoint(1, InavAction.WAYPOINT, 45, 5, 100, p1=40_000).validate()
    with pytest.raises(MissionBuildError, match="alt"):
        InavWaypoint(1, InavAction.WAYPOINT, 45, 5, 2 ** 31).validate()


# --- export ArduPilot ---------------------------------------------------------------
def _rows(text: str) -> list[list[str]]:
    lines = text.strip().split("\n")
    assert lines[0] == "QGC WPL 110"
    rows = [l.split("\t") for l in lines[1:]]
    assert all(len(r) == 12 for r in rows)
    assert [r[0] for r in rows] == [str(i) for i in range(len(rows))]
    return rows


def test_ardupilot_multirotor_export(flat_elevation):
    rows = _rows(ardupilot_waypoints(resolve(mission(settings={"photo_trigger_dist_m": 25}), flat_elevation)))
    commands = [int(r[3]) for r in rows]
    assert commands[:4] == [16, 178, 22, 206]
    assert rows[1][4] == "1"  # vitesse sol pour un multirotor
    assert 201 in commands and 203 in commands and commands[-1] == 20
    assert rows[0][2] == "0" and rows[0][10] == "100"
    nav = [r for r in rows[1:] if r[3] == "16"]
    assert nav[1][4] == "10"


def test_ardupilot_fixed_wing_export(flat_elevation):
    m = mission(vehicle="fixedwing", battery={"speed_ms": 15}, settings={"end_action": "loiter", "repeat_count": 1},
                fixed_wing={"loiter_radius_m": 60, "loiter_direction": "ccw"})
    rows = _rows(ardupilot_waypoints(resolve(m, flat_elevation)))
    commands = [int(r[3]) for r in rows]
    assert rows[1][4] == "0"  # vitesse air
    assert rows[2][3] == "22" and rows[2][4] == "15"  # décollage avec 15° de cabré
    assert 201 not in commands  # pas de ROI en aile volante
    loiter = next(r for r in rows if r[3] == "19")
    assert loiter[4] == "10" and loiter[6] == "-60"  # 10 s, rayon négatif = anti-horaire
    jump = next(r for r in rows if r[3] == "177")
    assert rows[int(jump[4])][3] == "16" and jump[5] == "1"  # cible = 1er waypoint
    assert rows[-1][3] == "17" and rows[-1][6] == "-60"


def test_ardupilot_land_end(flat_elevation):
    rows = _rows(ardupilot_waypoints(resolve(mission(settings={"end_action": "land"}), flat_elevation)))
    assert rows[-1][3] == "21" and rows[-1][8] == "45.004"


# --- analyse ------------------------------------------------------------------------
def test_analysis_detects_ridge_between_waypoints():
    ridge = func_provider(lambda lat, lon: 200.0 if 45.0019 < lat < 45.0021 else 100.0)
    m = mission(waypoints=[{"lat": 45.001, "lon": 5.0}, {"lat": 45.003, "lon": 5.0}], pois=[])
    a = analyze(resolve(m, ElevationService(providers=[("Ridge", ridge)])))
    assert a["profile"]["danger_count"] > 0 and a["profile"]["min_clearance_m"] < 0
    assert any(w["level"] == "danger" and "marge" in w["text"] for w in a["warnings"])
    assert len(a["profile"]["wp_index"]) == 2 and a["inav_item_count"] == 3
    assert a["fixed_wing"] is None and not any(a["profile"]["steep"])


def test_profile_covers_home_leg_and_rth_leg():
    ridge = func_provider(lambda lat, lon: 300.0 if 45.0004 < lat < 45.0006 else 100.0)
    svc = ElevationService(providers=[("Ridge", ridge)])
    m = mission(waypoints=[{"lat": 45.001, "lon": 5.0}, {"lat": 45.002, "lon": 5.0}], pois=[])
    r = resolve(m, svc)
    assert len(r.path_amsl_m) == 4 and len(r.path_nodes) == 4
    p = analyze(r)["profile"]
    assert p["danger_count"] > 0
    assert p["distance_m"][-1] == pytest.approx(444.8, rel=1e-2)
    assert p["drone_m"][p["wp_index"][0]] == 150.0
    no_rth = resolve(mission(waypoints=m.model_dump()["waypoints"], pois=[], settings={"end_action": "loiter"}), svc)
    assert len(no_rth.path_amsl_m) == 3


def test_height_warning_between_waypoints():
    valley = func_provider(lambda lat, lon: -100.0 if 45.0015 < lat < 45.0025 else 100.0)
    m = mission(waypoints=[{"lat": 45.001, "lon": 5.0, "agl": 60}, {"lat": 45.003, "lon": 5.0, "agl": 60}], pois=[])
    a = analyze(resolve(m, ElevationService(providers=[("Valley", valley)])))
    assert any("entre deux points" in t for t in texts(a))


def test_analysis_flags_height_and_missing_terrain():
    async def none_provider(_c, pts):
        return [None] * len(pts)
    m = mission(waypoints=[{"lat": 45.001, "lon": 5.0, "agl": 150}], pois=[])
    a = analyze(resolve(m, ElevationService(providers=[("None", none_provider)])))
    assert not a["terrain_available"]
    assert any("120" in t for t in texts(a)) and any("Relief" in t for t in texts(a))


def test_wp1_distance_warning(flat_elevation):
    far = mission(waypoints=[{"lat": 45.002, "lon": 5.0}], pois=[])  # ~222 m du départ
    assert any("Point 1" in t and "100 m" in t for t in texts(analyze(resolve(far, flat_elevation))))
    near = mission(waypoints=[{"lat": 45.0005, "lon": 5.0}], pois=[])  # ~56 m
    assert not any("Point 1" in t for t in texts(analyze(resolve(near, flat_elevation))))


def test_ensure_flyable_blocks_missing_terrain():
    async def partial(_c, pts):
        return [None] + [100.0] * (len(pts) - 1)
    r = resolve(mission(), ElevationService(providers=[("Partial", partial)]))
    assert not r.terrain_available and r.home_terrain_m == 100.0
    with pytest.raises(MissionBuildError, match="Relief"):
        ensure_flyable(r)
