"""Contrôles physiques propres à l'aile volante : décrochage, pentes, virages, orbites."""
from __future__ import annotations

import math
from dataclasses import dataclass

from ..config import STALL_SAFETY_FACTOR
from ..geo.geodesy import haversine_m
from ..geo.turns import smooth_path, turn_radius_m
from ..models import Mission
from .altitude import ResolvedMission

MIN_HORIZONTAL_M = 0.5


def min_safe_speed(mission: Mission) -> float:
    return mission.fixed_wing.stall_speed_ms * STALL_SAFETY_FACTOR


def stall_problem(mission: Mission) -> str | None:
    """Message si la vitesse de croisière est trop proche du décrochage (None sinon)."""
    if not mission.is_fixed_wing:
        return None
    floor = min_safe_speed(mission)
    if mission.battery.speed_ms < floor:
        return (f"Vitesse {mission.battery.speed_ms:.1f} m/s trop basse : décrochage à "
                f"{mission.fixed_wing.stall_speed_ms:.1f} m/s, minimum {floor:.1f} m/s (×{STALL_SAFETY_FACTOR}).")
    return None


def segment_slopes_deg(resolved: ResolvedMission) -> list[float]:
    """Pente signée (°) de chaque tronçon du trajet complet (positive = montée)."""
    nodes, alts = resolved.path_nodes, resolved.path_amsl_m
    slopes = []
    for i in range(len(nodes) - 1):
        horizontal = max(haversine_m(nodes[i], nodes[i + 1]), MIN_HORIZONTAL_M)
        slopes.append(math.degrees(math.atan2(alts[i + 1] - alts[i], horizontal)))
    return slopes


def steep_segments(resolved: ResolvedMission, slopes: list[float]) -> set[int]:
    fw = resolved.mission.fixed_wing
    return {i for i, s in enumerate(slopes) if s > fw.max_climb_deg or s < -fw.max_dive_deg}


@dataclass(frozen=True)
class FixedWingReport:
    turn_radius_m: float
    smooth_path: tuple[tuple[float, float], ...]
    tight_turns: tuple[int, ...]  # index de waypoint (0 = WP1)
    slopes_deg: tuple[float, ...]
    steep: frozenset[int]  # index de tronçon (0 = départ → WP1)
    loiter_too_tight: bool

    def to_dict(self) -> dict:
        return {
            "turn_radius_m": round(self.turn_radius_m, 1),
            "smooth_path": [[round(lat, 7), round(lon, 7)] for lat, lon in self.smooth_path],
            "tight_turns": list(self.tight_turns),
            "slopes_deg": [round(s, 1) for s in self.slopes_deg],
            "steep_segments": sorted(self.steep),
            "loiter_too_tight": self.loiter_too_tight,
        }


def analyze_fixed_wing(resolved: ResolvedMission) -> FixedWingReport:
    mission = resolved.mission
    fw = mission.fixed_wing
    radius = turn_radius_m(mission.battery.speed_ms, fw.bank_angle_deg)
    smoothed = smooth_path(resolved.path_nodes, radius)
    slopes = segment_slopes_deg(resolved)
    # nœud i du trajet = WP(i-1) : on ne garde que les virages situés sur des waypoints
    n_wp = len(mission.waypoints)
    tight_wps = tuple(i - 1 for i in smoothed.tight_turns if 1 <= i <= n_wp)
    return FixedWingReport(
        turn_radius_m=radius,
        smooth_path=smoothed.points,
        tight_turns=tight_wps,
        slopes_deg=tuple(slopes),
        steep=frozenset(steep_segments(resolved, slopes)),
        loiter_too_tight=fw.loiter_radius_m < radius,
    )
