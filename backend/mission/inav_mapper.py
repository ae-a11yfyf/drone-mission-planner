"""
Conversion mission → liste d'items iNav (navWaypoint_t, firmware ≥ 6).

Unités firmware (MSP_SET_WP et RAM de la FC) :
- lat / lon : degrés × 1e7 (int32)      - altitude : cm (int32)
- p1, p2, p3 : int16                     - flag : 0xA5 sur le dernier item uniquement

| Action          | lat/lon/alt | p1                    | p2                       | p3            |
|-----------------|-------------|-----------------------|--------------------------|---------------|
| WAYPOINT     1  | oui         | vitesse cm/s (0=déf.) | -                        | bits (*)      |
| POSHOLD_TIME 3  | oui         | durée s               | vitesse cm/s             | bits          |
| RTH          4  | -           | 1 = atterrir          | -                        | -             |
| SET_POI      5  | oui (cible) | -                     | -                        | -             |
| JUMP         6  | -           | n° de l'item cible    | répétitions (-1 = infini)| -             |
| SET_HEAD     7  | -           | cap °, -1 = annuler   | -                        | -             |
| LAND         8  | oui         | vitesse cm/s          | altitude sol du site (m) | bits          |
(*) p3 bit 0 : altitudes AMSL ; bits 1..4 : actions utilisateur USER1..USER4.

Il n'existe PAS d'action 2 (POSHOLD_UNLIM, héritée de MultiWii) dans iNav : le firmware
l'ignore silencieusement (navigation.c, setWaypoint). L'« orbite infinie » de fin de mission
s'obtient en ne mettant aucun item final : après le dernier item, iNav passe en
NAV_STATE_WAYPOINT_FINISHED et maintient la position (orbite pour une aile volante).

JUMP : iNav refuse l'armement si la cible est l'item juste avant, le JUMP lui-même ou
l'item juste après (navigation.c, NAV_ARMING_BLOCKER_JUMP_WAYPOINT_ERROR), et la cible doit
être un WAYPOINT, POSHOLD_TIME ou LAND.

Aile volante : POSHOLD_TIME = orbite temporisée autour du point (rayon et sens = réglages
globaux nav_fw_loiter_radius / fw_loiter_direction) ; SET_POI / SET_HEAD ignorés.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from ..models import Poi, Waypoint
from .altitude import ResolvedMission, WaypointAltitude

NAV_WP_FLAG_LAST = 0xA5
P3_ALT_AMSL = 1 << 0
P3_USER_ACTION_1 = 1 << 1  # utilisé pour déclencher la photo (programming framework iNav)
INT16_MIN, INT16_MAX = -32768, 32767
INT32_MIN, INT32_MAX = -(2 ** 31), 2 ** 31 - 1
ABSOLUTE_MAX_ITEMS = 255


class InavAction(IntEnum):
    """Actions réellement acceptées par le firmware (navigation.h, navWaypointActions_e)."""

    WAYPOINT = 1
    POSHOLD_TIME = 3
    RTH = 4
    SET_POI = 5
    JUMP = 6
    SET_HEAD = 7
    LAND = 8


NAV_ACTIONS = {InavAction.WAYPOINT, InavAction.POSHOLD_TIME, InavAction.LAND}  # cibles de JUMP valides


class MissionBuildError(ValueError):
    """La mission ne peut pas être convertie (trop de points, valeur hors plage, etc.)."""


@dataclass(frozen=True)
class InavWaypoint:
    number: int
    action: InavAction
    lat: float
    lon: float
    alt_cm: int
    p1: int = 0
    p2: int = 0
    p3: int = 0
    flag: int = 0

    @property
    def lat_e7(self) -> int:
        return int(round(self.lat * 1e7))

    @property
    def lon_e7(self) -> int:
        return int(round(self.lon * 1e7))

    def validate(self) -> "InavWaypoint":
        """Vérifie que chaque champ tient dans son type firmware (sinon struct.pack échouerait)."""
        checks = {
            "numéro": (self.number, 0, 255),
            "lat×1e7": (self.lat_e7, -900_000_000, 900_000_000),
            "lon×1e7": (self.lon_e7, -1_800_000_000, 1_800_000_000),
            "alt (cm)": (self.alt_cm, INT32_MIN, INT32_MAX),
            "p1": (self.p1, INT16_MIN, INT16_MAX),
            "p2": (self.p2, INT16_MIN, INT16_MAX),
            "p3": (self.p3, INT16_MIN, INT16_MAX),
            "flag": (self.flag, 0, 255),
        }
        for label, (value, lo, hi) in checks.items():
            if not lo <= value <= hi:
                raise MissionBuildError(f"Item {self.number} ({self.action.name}) : {label}={value} hors plage [{lo}, {hi}]")
        return self


def _alt(alt: WaypointAltitude, amsl: bool) -> int:
    return int(round((alt.amsl_m if amsl else alt.rel_home_m) * 100))


def _nav_item(wp: Waypoint, alt: WaypointAltitude, speed_cms: int, amsl: bool) -> InavWaypoint:
    p3 = (P3_ALT_AMSL if amsl else 0) | (P3_USER_ACTION_1 if wp.photo else 0)
    if wp.hold_s > 0:
        return InavWaypoint(0, InavAction.POSHOLD_TIME, wp.lat, wp.lon, _alt(alt, amsl), wp.hold_s, speed_cms, p3)
    return InavWaypoint(0, InavAction.WAYPOINT, wp.lat, wp.lon, _alt(alt, amsl), speed_cms, 0, p3)


def _poi_item(poi: Poi | None) -> InavWaypoint:
    if poi is None:
        return InavWaypoint(0, InavAction.SET_HEAD, 0.0, 0.0, 0, p1=-1)
    return InavWaypoint(0, InavAction.SET_POI, poi.lat, poi.lon, 0)


def _end_items(resolved: ResolvedMission, speed_cms: int, amsl: bool) -> list[InavWaypoint]:
    """Item(s) de fin : RTH, LAND, ou rien pour « orbite infinie » (maintien de fin de mission)."""
    mission = resolved.mission
    s = mission.settings
    if s.end_action == "rth":
        return [InavWaypoint(0, InavAction.RTH, 0.0, 0.0, 0, p1=1 if s.land_after_rth else 0)]
    if s.end_action == "loiter":
        return []
    last_wp, last_alt = mission.waypoints[-1], resolved.waypoints[-1]
    ground_m = last_alt.terrain_m if amsl else last_alt.terrain_m - resolved.home_terrain_m
    return [InavWaypoint(0, InavAction.LAND, last_wp.lat, last_wp.lon, _alt(last_alt, amsl),
                         speed_cms, int(round(ground_m)), P3_ALT_AMSL if amsl else 0)]


def _heading_state(item: InavWaypoint | None) -> tuple[float, float] | None:
    """Orientation imposée : position du POI visé, ou None (cap libre / SET_HEAD -1 / rien)."""
    return (item.lat, item.lon) if item is not None and item.action == InavAction.SET_POI else None


def _jump_items(items: list[InavWaypoint], repeat: int) -> list[InavWaypoint]:
    """
    JUMP vers le 1er item de navigation, précédé si besoin d'un SET_POI / SET_HEAD qui
    rétablit l'orientation du début de parcours (le JUMP ne rejoue pas les items non géo).
    """
    first_nav = next(i for i, it in enumerate(items) if it.action in NAV_ACTIONS)
    heading_items = (InavAction.SET_POI, InavAction.SET_HEAD)
    start_item = items[first_nav - 1] if first_nav > 0 else None  # SET_POI éventuel du départ
    end_item = next((it for it in reversed(items) if it.action in heading_items), None)
    restore = [start_item or _poi_item(None)] if _heading_state(end_item) != _heading_state(start_item) else []
    jump_number = len(items) + len(restore) + 1
    target = first_nav + 1
    if target >= jump_number - 1:
        raise MissionBuildError("Répétition impossible : iNav exige au moins 2 points de navigation "
                                "entre la cible du JUMP et le JUMP.")
    return [*restore, InavWaypoint(0, InavAction.JUMP, 0.0, 0.0, 0, p1=target, p2=repeat)]


def _raw_items(resolved: ResolvedMission) -> list[InavWaypoint]:
    mission = resolved.mission
    s = mission.settings
    speed_cms = min(INT16_MAX, int(round(mission.battery.speed_ms * 100)))
    amsl = s.inav_alt_mode == "amsl"
    pois = {} if mission.is_fixed_wing else {p.id: p for p in mission.pois}

    items: list[InavWaypoint] = []
    current_poi: str | None = None
    for wp, alt in zip(mission.waypoints, resolved.waypoints):
        target = wp.poi_id if wp.poi_id in pois else None
        if target != current_poi:
            items.append(_poi_item(pois.get(target) if target else None))
            current_poi = target
        items.append(_nav_item(wp, alt, speed_cms, amsl))
    if not items:
        return items

    jump = _jump_items(items, s.repeat_count) if s.repeat_count > 0 else []
    return [*items, *jump, *_end_items(resolved, speed_cms, amsl)]


def build_inav_items(resolved: ResolvedMission, max_items: int = ABSOLUTE_MAX_ITEMS) -> tuple[InavWaypoint, ...]:
    raw = _raw_items(resolved)
    if not raw:
        raise MissionBuildError("La mission est vide")
    if len(raw) > max_items:
        raise MissionBuildError(f"{len(raw)} items iNav pour un maximum de {max_items} : simplifiez le tracé")
    last = len(raw) - 1
    return tuple(
        InavWaypoint(i + 1, it.action, it.lat, it.lon, it.alt_cm, it.p1, it.p2, it.p3,
                     NAV_WP_FLAG_LAST if i == last else 0).validate()
        for i, it in enumerate(raw)
    )
