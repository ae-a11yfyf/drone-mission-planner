"""Analyse complète d'une mission : profil altimétrique, garde-fous, batterie, avertissements."""
from __future__ import annotations

from .altitude import ResolvedMission
from .battery import estimate_battery
from .fixedwing import FixedWingReport, analyze_fixed_wing
from .inav_mapper import MissionBuildError, build_inav_items
from .profile import build_profile
from .safety import flight_blockers
from .warnings import build_warnings


def _battery(resolved: ResolvedMission) -> dict:
    """Batterie sur le vol réel : le parcours est compté (1 + répétitions JUMP) fois."""
    mission = resolved.mission
    wps = mission.waypoints
    passes = 1 + mission.settings.repeat_count
    one_pass = [(w.lat, w.lon, a.amsl_m) for w, a in zip(wps, resolved.waypoints)]
    estimate = estimate_battery(
        home=resolved.home,
        home_amsl=resolved.home_terrain_m,
        waypoints=one_pass * passes,
        holds_s=[w.hold_s for w in wps] * passes,
        params=mission.battery,
        end_action=mission.settings.end_action,
        land_height_m=resolved.waypoints[-1].height_m if resolved.waypoints else 0.0,
    ).to_dict()
    critical = estimate["critical_wp_index"]
    return {**estimate, "passes": passes,
            "critical_wp_index": None if critical is None or not wps else critical % len(wps)}


def _waypoint_info(resolved: ResolvedMission) -> list[dict]:
    r = lambda v: None if v is None else round(v, 1)  # noqa: E731
    return [
        {"terrain_m": r(a.terrain_m), "amsl_m": r(a.amsl_m), "rel_home_m": r(a.rel_home_m),
         "height_m": r(a.height_m), "poi_heading_deg": r(a.poi_heading_deg), "gimbal_pitch_deg": r(a.gimbal_pitch_deg)}
        for a in resolved.waypoints
    ]


def analyze(resolved: ResolvedMission) -> dict:
    mission = resolved.mission
    fw: FixedWingReport | None = analyze_fixed_wing(resolved) if mission.is_fixed_wing else None
    battery = _battery(resolved)
    profile = build_profile(resolved, fw.steep if fw else frozenset())
    blockers = flight_blockers(resolved, profile, fw)
    try:
        inav_count, inav_error = len(build_inav_items(resolved)), None
    except MissionBuildError as exc:
        inav_count, inav_error = 0, str(exc)
    blocking = [{"level": "danger", "text": text, "blocking": True} for text in blockers]

    return {
        "vehicle": mission.vehicle,
        "terrain_available": resolved.terrain_available,
        "elevation_sources": list(resolved.elevation_sources),
        "home": {"lat": resolved.home[0], "lon": resolved.home[1], "terrain_m": round(resolved.home_terrain_m, 1)},
        "waypoints": _waypoint_info(resolved),
        "profile": profile,
        "battery": battery,
        "fixed_wing": fw.to_dict() if fw else None,
        "inav_item_count": inav_count,
        "blockers": blockers,
        "warnings": blocking + build_warnings(resolved, profile, battery, fw, inav_error),
    }
