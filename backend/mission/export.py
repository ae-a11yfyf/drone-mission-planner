"""
Exports fichiers :
- `.mission`   : XML iNav (format écrit / relu par INAV Configurator et mwp).
                 Altitudes en mètres entières, lat/lon en degrés décimaux, flag 165 (0xA5) en fin.
- `.waypoints` : QGC WPL 110 (Mission Planner / ArduPilot / QGroundControl), adapté au véhicule.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

from ..config import APP_VERSION
from .altitude import ResolvedMission
from .inav_mapper import InavWaypoint

# Commandes MAVLink utilisées
MAV_CMD_NAV_WAYPOINT = 16
MAV_CMD_NAV_LOITER_UNLIM = 17
MAV_CMD_NAV_LOITER_TIME = 19
MAV_CMD_NAV_RETURN_TO_LAUNCH = 20
MAV_CMD_NAV_LAND = 21
MAV_CMD_NAV_TAKEOFF = 22
MAV_CMD_DO_JUMP = 177
MAV_CMD_DO_CHANGE_SPEED = 178
MAV_CMD_DO_SET_ROI = 201
MAV_CMD_DO_DIGICAM_CONTROL = 203
MAV_CMD_DO_SET_CAM_TRIGG_DIST = 206
FRAME_GLOBAL = 0
FRAME_GLOBAL_RELATIVE_ALT = 3
SPEED_TYPE_AIRSPEED = 0
SPEED_TYPE_GROUNDSPEED = 1
FW_TAKEOFF_PITCH_DEG = 15

# Attributs d'un <missionitem>, dans l'ordre écrit par INAV Configurator.
MISSION_ITEM_ATTRS = ("no", "action", "lat", "lon", "alt", "parameter1", "parameter2", "parameter3", "flag")


def inav_mission_xml(items: tuple[InavWaypoint, ...], resolved: ResolvedMission) -> str:
    root = ET.Element("mission")
    ET.SubElement(root, "version", value=APP_VERSION)
    home_lat, home_lon = resolved.home
    ET.SubElement(root, "mwp", {
        "cx": f"{home_lon:.7f}", "cy": f"{home_lat:.7f}",
        "home-x": f"{home_lon:.7f}", "home-y": f"{home_lat:.7f}", "zoom": "16",
    })
    for it in items:
        values = (str(it.number), it.action.name, f"{it.lat:.7f}", f"{it.lon:.7f}",
                  str(int(round(it.alt_cm / 100))), str(it.p1), str(it.p2), str(it.p3), str(it.flag))
        ET.SubElement(root, "missionitem", dict(zip(MISSION_ITEM_ATTRS, values)))
    ET.indent(root)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


@dataclass(frozen=True)
class WplRow:
    command: int
    params: tuple[float, float, float, float] = (0, 0, 0, 0)
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    frame: int = FRAME_GLOBAL_RELATIVE_ALT


NAV_COMMANDS = {MAV_CMD_NAV_WAYPOINT, MAV_CMD_NAV_LOITER_TIME}


def _fmt(v: float) -> str:
    return f"{v:.8f}".rstrip("0").rstrip(".") if v != int(v) else str(int(v))


def _loiter_radius(resolved: ResolvedMission) -> float:
    """Rayon signé ArduPilot : positif = horaire, négatif = anti-horaire."""
    fw = resolved.mission.fixed_wing
    return fw.loiter_radius_m if fw.loiter_direction == "cw" else -fw.loiter_radius_m


def _waypoint_rows(resolved: ResolvedMission) -> list[WplRow]:
    mission = resolved.mission
    fw = mission.is_fixed_wing
    pois = {} if fw else {p.id: p for p in mission.pois}
    rows: list[WplRow] = []
    current_poi: str | None = None
    for wp, alt in zip(mission.waypoints, resolved.waypoints):
        target = wp.poi_id if wp.poi_id in pois else None
        if target != current_poi:
            if target:
                rel = (resolved.poi_amsl(target) or 0.0) - resolved.home_terrain_m
                rows.append(WplRow(MAV_CMD_DO_SET_ROI, x=pois[target].lat, y=pois[target].lon, z=rel))
            else:
                rows.append(WplRow(MAV_CMD_DO_SET_ROI))
            current_poi = target
        if fw and wp.hold_s > 0:
            rows.append(WplRow(MAV_CMD_NAV_LOITER_TIME, (wp.hold_s, 0, _loiter_radius(resolved), 0), wp.lat, wp.lon, alt.rel_home_m))
        else:
            rows.append(WplRow(MAV_CMD_NAV_WAYPOINT, (0 if fw else wp.hold_s, 0, 0, 0), wp.lat, wp.lon, alt.rel_home_m))
        if wp.photo:
            rows.append(WplRow(MAV_CMD_DO_DIGICAM_CONTROL, x=1))  # param5 = déclencher
    return rows


def _end_row(resolved: ResolvedMission) -> WplRow:
    mission = resolved.mission
    action = mission.settings.end_action
    last, last_alt = mission.waypoints[-1], resolved.waypoints[-1]
    if action == "rth":
        return WplRow(MAV_CMD_NAV_RETURN_TO_LAUNCH)
    if action == "loiter":
        radius = _loiter_radius(resolved) if mission.is_fixed_wing else 0
        return WplRow(MAV_CMD_NAV_LOITER_UNLIM, (0, 0, radius, 0), last.lat, last.lon, last_alt.rel_home_m)
    return WplRow(MAV_CMD_NAV_LAND, x=last.lat, y=last.lon, z=0)


def _rows(resolved: ResolvedMission) -> list[WplRow]:
    mission = resolved.mission
    s = mission.settings
    fw = mission.is_fixed_wing
    speed_type = SPEED_TYPE_AIRSPEED if fw else SPEED_TYPE_GROUNDSPEED
    rows = [WplRow(MAV_CMD_DO_CHANGE_SPEED, (speed_type, mission.battery.speed_ms, -1, 0)),
            WplRow(MAV_CMD_NAV_TAKEOFF, (FW_TAKEOFF_PITCH_DEG if fw else 0, 0, 0, 0), z=resolved.waypoints[0].rel_home_m)]
    if s.photo_trigger_dist_m > 0:
        rows.append(WplRow(MAV_CMD_DO_SET_CAM_TRIGG_DIST, (s.photo_trigger_dist_m, 0, 1, 0)))
    wp_rows = _waypoint_rows(resolved)
    first_nav = next(i for i, r in enumerate(wp_rows) if r.command in NAV_COMMANDS)
    first_nav_index = len(rows) + first_nav
    rows.extend(wp_rows)
    if s.repeat_count > 0:
        # Le DO_JUMP ne rejoue pas le DO_SET_ROI qui précède la cible : on rétablit l'état initial.
        start_roi = wp_rows[first_nav - 1] if first_nav > 0 else None
        end_roi = next((r for r in reversed(wp_rows) if r.command == MAV_CMD_DO_SET_ROI), None)
        if end_roi is not None and end_roi != start_roi:
            rows.append(start_roi or WplRow(MAV_CMD_DO_SET_ROI))
        # seq = index dans le fichier : la ligne 0 est le home, d'où le +1
        rows.append(WplRow(MAV_CMD_DO_JUMP, (first_nav_index + 1, s.repeat_count, 0, 0)))
    if s.photo_trigger_dist_m > 0:
        rows.append(WplRow(MAV_CMD_DO_SET_CAM_TRIGG_DIST))
    rows.append(_end_row(resolved))
    return rows


def ardupilot_waypoints(resolved: ResolvedMission) -> str:
    """Fichier QGC WPL 110 ; ligne 0 = home en AMSL, le reste en altitude relative home."""
    home_lat, home_lon = resolved.home
    lines = ["QGC WPL 110"]
    home = WplRow(MAV_CMD_NAV_WAYPOINT, x=home_lat, y=home_lon, z=resolved.home_terrain_m, frame=FRAME_GLOBAL)
    for seq, row in enumerate([home, *_rows(resolved)]):
        cols = [seq, 1 if seq == 0 else 0, row.frame, row.command, *row.params, row.x, row.y, row.z, 1]
        lines.append("\t".join(_fmt(float(c)) for c in cols))
    return "\n".join(lines) + "\n"
