"""Endpoints géométriques : simplification RDP, quadrillage, recherche d'adresse."""
from __future__ import annotations

from fastapi import APIRouter, Query

from ..geo import geocode
from ..geo.rdp import simplify_latlon
from ..geo.survey import generate_survey
from ..models import SimplifyRequest, SurveyRequest

router = APIRouter(prefix="/api/geo")


def _points(pts: list[tuple[float, float]]) -> list[dict]:
    return [{"lat": lat, "lon": lon} for lat, lon in pts]


@router.post("/simplify")
def simplify(req: SimplifyRequest) -> dict:
    pts = simplify_latlon([p.as_tuple() for p in req.points], req.epsilon_m)
    return {"success": True, "data": {"points": _points(pts), "input_count": len(req.points)}}


@router.post("/survey")
def survey(req: SurveyRequest) -> dict:
    pts = generate_survey([p.as_tuple() for p in req.polygon], req.spacing_m, req.angle_deg)
    return {"success": True, "data": {"points": _points(pts)}}


@router.get("/search")
async def search(q: str = Query(min_length=2, max_length=200)) -> dict:
    return {"success": True, "data": {"results": await geocode.search(q.strip())}}
