"""
Virages réalistes d'une aile volante.

Rayon de virage en palier : R = v² / (g · tan(φ)), φ = inclinaison max.
Le tracé lissé remplace chaque angle par un arc tangent de rayon R (équivalent du mode
iNav `nav_fw_wp_turn_smoothing = ON-CUT`). Si deux waypoints sont trop proches pour
loger l'arc, le rayon est réduit et le virage signalé comme « trop serré ».
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from ..config import GRAVITY_MS2, TURN_ARC_STEP_DEG
from .geodesy import LatLonT, LocalProjection, XY

MIN_TURN_RAD = 1e-3


def turn_radius_m(speed_ms: float, bank_deg: float) -> float:
    if speed_ms <= 0 or not 0 < bank_deg < 90:
        raise ValueError("Vitesse positive et inclinaison entre 0 et 90° requises")
    return speed_ms ** 2 / (GRAVITY_MS2 * math.tan(math.radians(bank_deg)))


@dataclass(frozen=True)
class SmoothedPath:
    points: tuple[LatLonT, ...]
    tight_turns: tuple[int, ...]  # index des nœuds où l'arc de rayon R ne tient pas


def _sub(a: XY, b: XY) -> XY:
    return (a[0] - b[0], a[1] - b[1])


def _unit(v: XY) -> tuple[XY, float]:
    n = math.hypot(*v)
    return ((v[0] / n, v[1] / n) if n else (0.0, 0.0)), n


def _fillet(a: XY, b: XY, c: XY, radius: float, step_rad: float) -> tuple[list[XY], bool]:
    """Arc tangent aux segments [a,b] et [b,c] ; renvoie (points, serré)."""
    u, len_ab = _unit(_sub(a, b))
    v, len_bc = _unit(_sub(c, b))
    if not len_ab or not len_bc:
        return [b], False
    interior = math.acos(max(-1.0, min(1.0, u[0] * v[0] + u[1] * v[1])))
    if math.pi - interior < MIN_TURN_RAD or interior < MIN_TURN_RAD:
        return [b], False
    tangent = radius / math.tan(interior / 2)
    available = min(len_ab, len_bc) / 2
    tight = tangent > available
    if tight:
        tangent = available
    r_eff = tangent * math.tan(interior / 2)
    w, _ = _unit((u[0] + v[0], u[1] + v[1]))
    center_dist = r_eff / math.sin(interior / 2)
    center = (b[0] + w[0] * center_dist, b[1] + w[1] * center_dist)
    t1 = (b[0] + u[0] * tangent, b[1] + u[1] * tangent)
    t2 = (b[0] + v[0] * tangent, b[1] + v[1] * tangent)
    a1 = math.atan2(t1[1] - center[1], t1[0] - center[0])
    a2 = math.atan2(t2[1] - center[1], t2[0] - center[0])
    delta = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
    steps = max(2, math.ceil(abs(delta) / step_rad))
    arc = [(center[0] + r_eff * math.cos(a1 + delta * k / steps),
            center[1] + r_eff * math.sin(a1 + delta * k / steps)) for k in range(steps + 1)]
    return arc, tight


def smooth_path(points: Sequence[LatLonT], radius_m: float, arc_step_deg: float = TURN_ARC_STEP_DEG) -> SmoothedPath:
    if radius_m <= 0:
        raise ValueError("Le rayon doit être positif")
    if len(points) < 3:
        return SmoothedPath(tuple(points), ())
    proj = LocalProjection.around(points)
    xy = [proj.to_xy(p) for p in points]
    out: list[XY] = [xy[0]]
    tight: list[int] = []
    step = math.radians(arc_step_deg)
    for i in range(1, len(xy) - 1):
        arc, is_tight = _fillet(xy[i - 1], xy[i], xy[i + 1], radius_m, step)
        out.extend(arc)
        if is_tight:
            tight.append(i)
    out.append(xy[-1])
    return SmoothedPath(tuple(proj.to_latlon(p) for p in out), tuple(tight))
