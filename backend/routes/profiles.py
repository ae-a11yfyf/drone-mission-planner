"""Endpoints véhicules (profils par défaut) et profils d'appareils utilisateur."""
from __future__ import annotations

from fastapi import APIRouter, Path, Request

from ..config import STALL_SAFETY_FACTOR, VEHICLE_PRESETS, WP1_MAX_DISTANCE_M
from ..models import DeviceProfile, FixedWingParams

router = APIRouter(prefix="/api")


@router.get("/vehicles")
def vehicles() -> dict:
    return {"success": True, "data": {
        "presets": VEHICLE_PRESETS,
        "fixed_wing_defaults": FixedWingParams().model_dump(),
        "rules": {"stall_safety_factor": STALL_SAFETY_FACTOR, "wp1_max_distance_m": WP1_MAX_DISTANCE_M},
    }}


@router.get("/profiles")
def list_profiles(request: Request) -> dict:
    return {"success": True, "data": {"profiles": [p.model_dump() for p in request.app.state.profiles.list()]}}


@router.put("/profiles")
def save_profile(profile: DeviceProfile, request: Request) -> dict:
    return {"success": True, "data": request.app.state.profiles.save(profile).model_dump()}


@router.delete("/profiles/{name}")
def delete_profile(request: Request, name: str = Path(min_length=1, max_length=40)) -> dict:
    request.app.state.profiles.delete(name)
    return {"success": True, "data": {"deleted": name}}
