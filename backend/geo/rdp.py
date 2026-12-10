"""Simplification de tracé à main levée : algorithme de Ramer-Douglas-Peucker (itératif)."""
from __future__ import annotations

import math
from typing import Sequence

from .geodesy import LatLonT, LocalProjection, XY


def _point_segment_distance(p: XY, a: XY, b: XY) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    seg_len2 = dx * dx + dy * dy
    if seg_len2 == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / seg_len2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def rdp_indices(points: Sequence[XY], epsilon: float) -> list[int]:
    """Indices des points conservés. Itératif : pas de limite de récursion sur 20 000 points."""
    n = len(points)
    if n < 3:
        return list(range(n))
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        best_d, best_i = 0.0, -1
        for i in range(start + 1, end):
            d = _point_segment_distance(points[i], points[start], points[end])
            if d > best_d:
                best_d, best_i = d, i
        if best_i >= 0 and best_d > epsilon:
            keep[best_i] = True
            stack.extend(((start, best_i), (best_i, end)))
    return [i for i, k in enumerate(keep) if k]


def _dedupe(points: Sequence[LatLonT]) -> list[LatLonT]:
    return [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]


def simplify_latlon(points: Sequence[LatLonT], epsilon_m: float) -> list[LatLonT]:
    """Simplifie un tracé GPS avec une tolérance exprimée en mètres."""
    if epsilon_m <= 0:
        raise ValueError("La tolérance doit être positive")
    clean = _dedupe(points)
    if len(clean) < 3:
        return clean
    proj = LocalProjection.around(clean)
    xy = [proj.to_xy(p) for p in clean]
    return [clean[i] for i in rdp_indices(xy, epsilon_m)]
