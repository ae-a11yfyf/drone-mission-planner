import math

import pytest

from backend.geo.geodesy import LocalProjection, bearing_deg, haversine_m, path_length_m, rotate
from backend.geo.rdp import rdp_indices, simplify_latlon
from backend.geo.survey import SurveyError, generate_survey


def test_haversine_one_degree_latitude():
    assert haversine_m((45.0, 5.0), (46.0, 5.0)) == pytest.approx(111_195, rel=1e-3)


def test_bearing_cardinal_directions():
    assert bearing_deg((45, 5), (46, 5)) == pytest.approx(0, abs=1e-6)
    assert bearing_deg((45, 5), (45, 6)) == pytest.approx(90, abs=0.5)
    assert bearing_deg((45, 5), (44, 5)) == pytest.approx(180, abs=1e-6)


def test_projection_roundtrip():
    proj = LocalProjection.around([(45.0, 5.0), (45.01, 5.02)])
    p = (45.003, 5.011)
    back = proj.to_latlon(proj.to_xy(p))
    assert back == pytest.approx(p, abs=1e-9)


def test_projection_empty_raises():
    with pytest.raises(ValueError):
        LocalProjection.around([])


def test_rotate_quarter_turn():
    assert rotate((1, 0), math.pi / 2) == pytest.approx((0, 1), abs=1e-12)


def test_path_length():
    assert path_length_m([(45, 5), (45.001, 5), (45.002, 5)]) == pytest.approx(222.4, rel=1e-2)


def test_rdp_removes_collinear_points():
    pts = [(float(i), 0.0) for i in range(10)]
    assert rdp_indices(pts, 0.5) == [0, 9]


def test_rdp_keeps_corner():
    pts = [(0, 0), (5, 0.1), (10, 0), (10, 5), (10, 10)]
    assert rdp_indices(pts, 1.0) == [0, 2, 4]


def test_rdp_short_input():
    assert rdp_indices([(0, 0), (1, 1)], 1) == [0, 1]


def test_simplify_latlon_large_input_and_closed_loop():
    n = 20_000  # un tour complet, rayon ~100 m
    circle = [(45 + 0.001 * math.sin(t / n * 2 * math.pi), 5 + 0.001 * math.cos(t / n * 2 * math.pi))
              for t in range(n)]
    simplified = simplify_latlon(circle, 5)
    assert 8 < len(simplified) < 60
    assert simplified[0] == circle[0] and simplified[-1] == circle[-1]


def test_simplify_dedupes_and_validates():
    assert simplify_latlon([(45, 5), (45, 5), (45.1, 5)], 1) == [(45, 5), (45.1, 5)]
    with pytest.raises(ValueError):
        simplify_latlon([(45, 5), (46, 5), (47, 5)], 0)


SQUARE = [(45.0, 5.0), (45.0, 5.00254), (45.0018, 5.00254), (45.0018, 5.0)]  # ~200 m x 200 m


def test_survey_lines_inside_square_and_alternating():
    pts = generate_survey(SQUARE, 40, 90)  # lignes est-ouest
    assert len(pts) % 2 == 0 and len(pts) >= 8
    lats = [p[0] for p in pts]
    assert min(lats) >= 45.0 - 1e-9 and max(lats) <= 45.0018 + 1e-9
    # chaque paire = une ligne horizontale ; sens alterné
    first_dir = pts[1][1] - pts[0][1]
    second_dir = pts[3][1] - pts[2][1]
    assert first_dir * second_dir < 0
    assert pts[0][0] == pytest.approx(pts[1][0])


def test_survey_north_south_lines():
    pts = generate_survey(SQUARE, 40, 0)
    assert pts[0][1] == pytest.approx(pts[1][1], abs=1e-7)


def test_survey_errors():
    with pytest.raises(SurveyError):
        generate_survey(SQUARE[:2], 10, 0)
    with pytest.raises(SurveyError):
        generate_survey(SQUARE, 0, 0)
    big = [(45.0, 5.0), (45.0, 5.5), (45.5, 5.5), (45.5, 5.0)]
    with pytest.raises(SurveyError):
        generate_survey(big, 2, 0)
