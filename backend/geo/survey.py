"""Génération d'un quadrillage de survol (balayage en « tondeuse ») dans un polygone."""
from __future__ import annotations

import math
from typing import Sequence

from ..config import MAX_SURVEY_LINES, MAX_SURVEY_POINTS
from .geodesy import LatLonT, LocalProjection, XY, rotate


class SurveyError(ValueError):
    """Paramètres de quadrillage impossibles."""


def _scanline_crossings(poly: Sequence[XY], y: float) -> list[float]:
    """Abscisses où la droite horizontale y coupe le polygone (règle semi-ouverte)."""
    xs = []
    n = len(poly)
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 <= y < y2) or (y2 <= y < y1):
            xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
    return sorted(xs)


def _line_segments(poly: Sequence[XY], y: float) -> list[tuple[float, float]]:
    xs = _scanline_crossings(poly, y)
    return [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)]


def generate_survey(polygon: Sequence[LatLonT], spacing_m: float, angle_deg: float) -> list[LatLonT]:
    """
    Lignes de vol parallèles espacées de `spacing_m`, orientées selon `angle_deg`
    (cap des lignes, 0 = nord-sud, 90 = est-ouest), parcourues en aller-retour.
    """
    if len(polygon) < 3:
        raise SurveyError("Un polygone nécessite au moins 3 sommets")
    if spacing_m <= 0:
        raise SurveyError("L'espacement doit être positif")

    proj = LocalProjection.around(polygon)
    # Rotation qui amène la direction des lignes sur l'axe x.
    angle = math.radians(angle_deg - 90.0)
    poly = [rotate(proj.to_xy(p), angle) for p in polygon]

    ys = [p[1] for p in poly]
    y_min, y_max = min(ys), max(ys)
    n_lines = int((y_max - y_min) // spacing_m) + 1
    if n_lines > MAX_SURVEY_LINES:
        raise SurveyError(f"Trop de lignes ({n_lines}) : augmentez l'espacement")

    offset = ((y_max - y_min) - (n_lines - 1) * spacing_m) / 2
    path: list[XY] = []
    for k in range(n_lines):
        y = y_min + offset + k * spacing_m
        segments = _line_segments(poly, y)
        if k % 2:
            segments = [(b, a) for a, b in reversed(segments)]
        for a, b in segments:
            path.extend(((a, y), (b, y)))

    if len(path) > MAX_SURVEY_POINTS:
        raise SurveyError(f"Trop de points ({len(path)}) : augmentez l'espacement")
    return [proj.to_latlon(rotate(p, -angle)) for p in path]
