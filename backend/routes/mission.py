"""Endpoints mission : analyse (profil, batterie, sécurité) et exports fichiers."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Request

from ..mission.altitude import resolve_mission
from ..mission.analysis import analyze
from ..mission.safety import ensure_flyable
from ..mission.export import ardupilot_waypoints, inav_mission_xml
from ..mission.inav_mapper import build_inav_items
from ..models import ExportRequest, Mission

router = APIRouter(prefix="/api/mission")


@router.post("/analyze")
async def analyze_mission(mission: Mission, request: Request) -> dict:
    if not mission.waypoints:
        return {"success": True, "data": None}
    resolved = await resolve_mission(mission, request.app.state.elevation)
    return {"success": True, "data": analyze(resolved)}


@router.post("/export")
async def export_mission(req: ExportRequest, request: Request) -> dict:
    if not req.mission.waypoints:
        raise ValueError("Aucun waypoint à exporter")
    resolved = await resolve_mission(req.mission, request.app.state.elevation)
    ensure_flyable(resolved)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    if req.format == "inav":
        content = inav_mission_xml(build_inav_items(resolved), resolved)
        filename = f"mission-{stamp}.mission"
    else:
        content = ardupilot_waypoints(resolved)
        filename = f"mission-{stamp}.waypoints"
    return {"success": True, "data": {"filename": filename, "content": content}}
