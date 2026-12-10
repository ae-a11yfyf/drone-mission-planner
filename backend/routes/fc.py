"""Endpoints carte de vol : ports, connexion, état (GPS / mission), envoi MSP."""
from __future__ import annotations

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from ..fc.inav_client import FwLoiterSettings
from ..mission.altitude import resolve_mission
from ..mission.safety import ensure_flyable
from ..mission.inav_mapper import build_inav_items
from ..models import ConnectRequest, UploadRequest

router = APIRouter(prefix="/api/fc")


@router.get("/ports")
def ports(request: Request) -> dict:
    return {"success": True, "data": {"ports": request.app.state.fc.ports()}}


@router.post("/connect")
def connect(req: ConnectRequest, request: Request) -> dict:
    return {"success": True, "data": request.app.state.fc.connect(req.port)}


@router.post("/disconnect")
def disconnect(request: Request) -> dict:
    return {"success": True, "data": request.app.state.fc.disconnect()}


@router.get("/status")
def status(request: Request) -> dict:
    return {"success": True, "data": request.app.state.fc.status()}


@router.post("/upload")
async def upload(req: UploadRequest, request: Request) -> dict:
    mission = req.mission
    if not mission.waypoints:
        raise ValueError("Aucun waypoint à envoyer")
    resolved = await resolve_mission(mission, request.app.state.elevation)
    ensure_flyable(resolved)
    items = build_inav_items(resolved)
    fw = mission.fixed_wing
    fw_settings = (FwLoiterSettings(fw.loiter_radius_m, fw.loiter_direction)
                   if mission.is_fixed_wing and req.apply_fw_settings else None)
    report = await run_in_threadpool(request.app.state.fc.upload, items, req.save, req.verify, fw_settings)
    return {"success": True, "data": report.to_dict()}
