"""
Estimation d'autonomie : distance, temps de vol, consommation et « point de non-retour ».

Modèle volontairement simple et conservateur : courant moyen constant, temps d'un tronçon
= max(temps horizontal, temps de montée/descente), stationnaires / orbites inclus.
Fin de mission : RTH (retour compté), atterrissage (descente comptée) ou orbite infinie
(durée inconnue : seul le « pire RTH » protège alors l'utilisateur).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Sequence

from ..geo.geodesy import LatLonT, haversine_m
from ..models import BatteryParams, EndAction

Point3D = tuple[float, float, float]  # lat, lon, altitude AMSL


@dataclass(frozen=True)
class BatteryEstimate:
    total_distance_m: float
    flight_time_s: float
    consumption_mah: float
    used_ratio: float
    worst_rth_ratio: float
    critical_wp_index: int | None
    alert: bool

    def to_dict(self) -> dict:
        return asdict(self)


def _leg(a: Point3D, b: Point3D, params: BatteryParams) -> tuple[float, float]:
    dist = haversine_m((a[0], a[1]), (b[0], b[1]))
    time_s = max(dist / params.speed_ms, abs(b[2] - a[2]) / params.climb_rate_ms)
    return dist, time_s


def estimate_battery(
    home: LatLonT,
    home_amsl: float,
    waypoints: Sequence[Point3D],
    holds_s: Sequence[int],
    params: BatteryParams,
    end_action: EndAction = "rth",
    land_height_m: float = 0.0,
) -> BatteryEstimate:
    mah_per_s = params.avg_current_a * 1000.0 / 3600.0
    home_pt: Point3D = (home[0], home[1], home_amsl)
    pos = home_pt
    dist = time_s = worst = 0.0
    critical: int | None = None
    rth_dist = rth_time = 0.0

    for i, (wp, hold) in enumerate(zip(waypoints, holds_s)):
        d, t = _leg(pos, wp, params)
        dist += d
        time_s += t + hold
        rth_dist, rth_time = _leg(wp, home_pt, params)
        ratio = (time_s + rth_time) * mah_per_s / params.capacity_mah
        if ratio > worst:
            worst, critical = ratio, i
        pos = wp

    if waypoints and end_action == "rth":
        dist += rth_dist
        time_s += rth_time
    elif waypoints and end_action == "land":
        time_s += max(0.0, land_height_m) / params.climb_rate_ms

    consumption = time_s * mah_per_s
    used = consumption / params.capacity_mah
    return BatteryEstimate(
        total_distance_m=dist,
        flight_time_s=time_s,
        consumption_mah=consumption,
        used_ratio=used,
        worst_rth_ratio=worst,
        critical_wp_index=critical,
        alert=max(worst, used) > params.alert_ratio,
    )
