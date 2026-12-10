"""Profil altimétrique échantillonné : sol, trajectoire, garde au sol et pentes, tronçon par tronçon."""
from __future__ import annotations

from .altitude import ResolvedMission

CLEARANCE_EPS_M = 1e-6


def node_sample_indices(samples) -> list[int]:
    """Index de l'échantillon situé exactement sur chaque nœud du trajet."""
    starts = {s.segment: i for i, s in reversed(list(enumerate(samples))) if s.t == 0.0}
    return [starts[k] for k in sorted(starts)] + [len(samples) - 1]


def segment_label(resolved: ResolvedMission, seg: int) -> str:
    """« départ → P1 », « P2 → P3 », « P4 → départ »… (nœud 0 et nœud final RTH = départ)."""
    n_wp = len(resolved.mission.waypoints)
    name = lambda node: "départ" if node == 0 or node > n_wp else f"P{node}"  # noqa: E731
    return f"{name(seg)} → {name(seg + 1)}"


def build_profile(resolved: ResolvedMission, steep: frozenset[int] = frozenset()) -> dict:
    margin = resolved.mission.settings.safety_margin_m
    amsl = list(resolved.path_amsl_m)
    last = len(amsl) - 1
    distance, terrain, drone, danger, steep_flags, lat, lon = [], [], [], [], [], [], []
    danger_segments: set[int] = set()
    for s, ter in zip(resolved.samples, resolved.sample_terrain_m):
        a = amsl[min(s.segment, last)]
        b = amsl[min(s.segment + 1, last)]
        alt = a + (b - a) * s.t
        below = alt - ter < margin - CLEARANCE_EPS_M
        if below:
            danger_segments.add(s.segment)
        distance.append(round(s.distance_m, 1))
        terrain.append(round(ter, 1))
        drone.append(round(alt, 1))
        danger.append(below)
        steep_flags.append(s.segment in steep and s.t < 1.0)
        lat.append(s.lat)
        lon.append(s.lon)
    n_wp = len(resolved.waypoints)
    wp_index = node_sample_indices(resolved.samples)[1 : 1 + n_wp] if resolved.samples else []
    clearances = [d - t for d, t in zip(drone, terrain)]
    return {
        "distance_m": distance, "terrain_m": terrain, "drone_m": drone, "danger": danger, "steep": steep_flags,
        "lat": lat, "lon": lon, "wp_index": wp_index,
        "min_clearance_m": round(min(clearances), 1) if clearances else None,
        "max_height_m": round(max(clearances), 1) if clearances else None,
        "danger_count": sum(danger),
        "danger_segments": sorted(danger_segments),
    }
