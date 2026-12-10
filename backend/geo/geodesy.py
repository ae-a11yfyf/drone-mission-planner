"""Géodésie simple : distances, caps et projection locale (missions < quelques dizaines de km)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

EARTH_RADIUS_M = 6_371_008.8
LatLonT = tuple[float, float]
XY = tuple[float, float]


def haversine_m(a: LatLonT, b: LatLonT) -> float:
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def bearing_deg(a: LatLonT, b: LatLonT) -> float:
    """Cap initial de a vers b, en degrés [0, 360) depuis le nord, sens horaire."""
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlon = math.radians(b[1] - a[1])
    x = math.sin(dlon) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def lerp_latlon(a: LatLonT, b: LatLonT, t: float) -> LatLonT:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def path_length_m(points: Sequence[LatLonT]) -> float:
    return sum(haversine_m(points[i], points[i + 1]) for i in range(len(points) - 1))


@dataclass(frozen=True)
class LocalProjection:
    """Projection équirectangulaire centrée : x = est (m), y = nord (m)."""

    lat0: float
    lon0: float

    @classmethod
    def around(cls, points: Iterable[LatLonT]) -> "LocalProjection":
        pts = list(points)
        if not pts:
            raise ValueError("Impossible de projeter une liste vide")
        return cls(sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))

    @property
    def _ky(self) -> float:
        return math.radians(1.0) * EARTH_RADIUS_M

    @property
    def _kx(self) -> float:
        return self._ky * math.cos(math.radians(self.lat0))

    def to_xy(self, p: LatLonT) -> XY:
        return ((p[1] - self.lon0) * self._kx, (p[0] - self.lat0) * self._ky)

    def to_latlon(self, xy: XY) -> LatLonT:
        return (self.lat0 + xy[1] / self._ky, self.lon0 + xy[0] / self._kx)


def rotate(p: XY, angle_rad: float) -> XY:
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)
