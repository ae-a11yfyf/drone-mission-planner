"""
Résolution des altitudes d'une mission à partir du relief.

Convention : altitude AMSL d'un waypoint = sol(wp) + AGL(wp) + marge de sécurité globale.
La marge représente la hauteur maximale supposée des obstacles (arbres, lignes) ; la
trajectoire passe « au rouge » quand la hauteur au-dessus du sol descend sous cette marge.

Le trajet analysé est complet : départ → WP1 → … → WPn (→ départ si RTH).
- tronçon départ → WP1 : le drone est supposé à la hauteur du WP1 au-dessus du départ ;
- tronçon RTH : modélisé à l'altitude AMSL du dernier WP (iNav nav_rth_alt_mode AT_LEAST).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from ..config import PROFILE_MAX_SAMPLES, PROFILE_STEP_LADDER_M
from ..geo.elevation import ElevationService
from ..geo.geodesy import LatLonT, bearing_deg, haversine_m, lerp_latlon, path_length_m
from ..models import Mission


@dataclass(frozen=True)
class Sample:
    lat: float
    lon: float
    distance_m: float
    segment: int
    t: float


@dataclass(frozen=True)
class WaypointAltitude:
    terrain_m: float
    amsl_m: float
    rel_home_m: float
    height_m: float  # AGL + marge
    poi_heading_deg: float | None
    gimbal_pitch_deg: float | None


@dataclass(frozen=True)
class ResolvedMission:
    mission: Mission
    home: LatLonT
    home_terrain_m: float
    waypoints: tuple[WaypointAltitude, ...]
    poi_amsl_m: tuple[tuple[str, float], ...]
    path_nodes: tuple[LatLonT, ...]  # départ, WP1..WPn (, départ si RTH)
    path_amsl_m: tuple[float, ...]  # altitude de chaque nœud du trajet complet
    samples: tuple[Sample, ...]
    sample_terrain_m: tuple[float, ...]
    terrain_available: bool
    elevation_sources: tuple[str, ...]

    def poi_amsl(self, poi_id: str) -> float | None:
        return dict(self.poi_amsl_m).get(poi_id)


def choose_step(total_m: float, max_samples: int = PROFILE_MAX_SAMPLES) -> float:
    """Pas d'échantillonnage pris dans une échelle fixe (=> cache altimétrique efficace)."""
    return next((s for s in PROFILE_STEP_LADDER_M if total_m / s <= max_samples), PROFILE_STEP_LADDER_M[-1])


def sample_path(points: Sequence[LatLonT], step_m: float) -> list[Sample]:
    """Échantillons à k·pas depuis le début de chaque segment, + le dernier point."""
    if not points:
        return []
    if len(points) == 1:
        return [Sample(points[0][0], points[0][1], 0.0, 0, 0.0)]
    samples: list[Sample] = []
    start_dist = 0.0
    for i in range(len(points) - 1):
        a, b = points[i], points[i + 1]
        seg = haversine_m(a, b)
        count = max(1, math.ceil(seg / step_m)) if seg > 0 else 1
        for k in range(count):
            t = (k * step_m) / seg if seg > 0 else 0.0
            if t >= 1.0:
                break
            lat, lon = lerp_latlon(a, b, t)
            samples.append(Sample(lat, lon, start_dist + t * seg, i, t))
        start_dist += seg
    last = points[-1]
    samples.append(Sample(last[0], last[1], start_dist, len(points) - 2, 1.0))
    return samples


def fill_missing(values: Sequence[float | None]) -> list[float]:
    """Comble les trous d'une série ordonnée par la dernière valeur connue (ou la suivante, ou 0)."""
    known = [v for v in values if v is not None]
    if not known:
        return [0.0] * len(values)
    result: list[float] = []
    last = known[0]
    for v in values:
        last = v if v is not None else last
        result.append(last)
    return result


def _poi_geometry(wp: LatLonT, wp_amsl: float, poi: LatLonT, poi_amsl: float) -> tuple[float, float]:
    dist = haversine_m(wp, poi)
    pitch = math.degrees(math.atan2(poi_amsl - wp_amsl, max(dist, 0.1)))
    return bearing_deg(wp, poi), pitch


def compute_waypoint_altitudes(
    mission: Mission,
    wp_terrain: Sequence[float],
    home_terrain: float,
    poi_amsl: dict[str, float],
) -> tuple[WaypointAltitude, ...]:
    margin = mission.settings.safety_margin_m
    pois = {p.id: p for p in mission.pois}
    result = []
    for wp, terrain in zip(mission.waypoints, wp_terrain):
        height = wp.agl + margin
        amsl = terrain + height
        heading = pitch = None
        if wp.poi_id in pois:
            heading, pitch = _poi_geometry(wp.as_tuple(), amsl, pois[wp.poi_id].as_tuple(), poi_amsl[wp.poi_id])
        result.append(WaypointAltitude(terrain, amsl, amsl - home_terrain, height, heading, pitch))
    return tuple(result)


def returns_home(mission: Mission) -> bool:
    return mission.settings.end_action == "rth"


def path_nodes(mission: Mission, home: LatLonT) -> list[LatLonT]:
    wps = [w.as_tuple() for w in mission.waypoints]
    return [home, *wps, *([home] if returns_home(mission) and wps else [])]


def path_altitudes(mission: Mission, home_terrain: float, wps: Sequence[WaypointAltitude]) -> tuple[float, ...]:
    if not wps:
        return (home_terrain,)
    start = home_terrain + wps[0].height_m
    rth = (wps[-1].amsl_m,) if returns_home(mission) else ()
    return (start, *(w.amsl_m for w in wps), *rth)


async def resolve_mission(mission: Mission, elevation: ElevationService) -> ResolvedMission:
    home = mission.effective_home()
    if home is None:
        raise ValueError("La mission ne contient aucun point")
    wp_pts = [w.as_tuple() for w in mission.waypoints]
    poi_pts = [p.as_tuple() for p in mission.pois]
    nodes = path_nodes(mission, home)
    samples = sample_path(nodes, choose_step(path_length_m(nodes)))
    query = [home, *wp_pts, *poi_pts, *((s.lat, s.lon) for s in samples)]

    result = await elevation.lookup(query)
    raw = result.values
    n_wp, n_poi = len(wp_pts), len(poi_pts)
    # Chaque groupe est comblé séparément : jamais de valeur empruntée à un point sans rapport.
    samples_terrain = fill_missing(raw[1 + n_wp + n_poi :])
    wp_terrain = fill_missing(raw[1 : 1 + n_wp])
    poi_terrain = fill_missing(raw[1 + n_wp : 1 + n_wp + n_poi])
    home_terrain = raw[0] if raw[0] is not None else (samples_terrain[0] if samples_terrain else 0.0)

    poi_amsl = {p.id: t + p.height for p, t in zip(mission.pois, poi_terrain)}
    wps = compute_waypoint_altitudes(mission, wp_terrain, home_terrain, poi_amsl)
    return ResolvedMission(
        mission=mission,
        home=home,
        home_terrain_m=home_terrain,
        waypoints=wps,
        poi_amsl_m=tuple(poi_amsl.items()),
        path_nodes=tuple(nodes),
        path_amsl_m=path_altitudes(mission, home_terrain, wps),
        samples=tuple(samples),
        sample_terrain_m=tuple(samples_terrain),
        terrain_available=result.complete,
        elevation_sources=result.sources,
    )
