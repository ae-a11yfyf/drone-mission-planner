"""Endpoints du séquenceur intérieur : plan (conversion), exécution réelle, homme mort, arrêt d'urgence."""
from __future__ import annotations

from fastapi import APIRouter, Request

from ..fc.manager import FcError
from ..indoor.kinematics import build_plan, plan_to_dict
from ..indoor.models import Calibration, HoverStep, IndoorSequence, IndoorStartRequest, LandStep, MoveStep, TakeoffStep, YawStep

router = APIRouter(prefix="/api/indoor")

DEFAULT_STEPS = [
    TakeoffStep(target_z_m=1.0, vz_ms=0.5),
    MoveStep(direction="forward", distance_m=2.0, speed_ms=0.5),
    YawStep(angle_deg=90, rate_dps=45),
    MoveStep(direction="forward", distance_m=1.5, speed_ms=0.5),
    HoverStep(duration_s=2.0),
    LandStep(vz_ms=0.3),
]


@router.get("/defaults")
def defaults() -> dict:
    return {"success": True, "data": {
        "steps": [s.model_dump() for s in DEFAULT_STEPS],
        "calibration": Calibration().model_dump(),
        "ceiling_m": IndoorSequence.model_fields["ceiling_m"].default,
        "step_defaults": {cls().type: cls().model_dump() for cls in (TakeoffStep, MoveStep, YawStep, HoverStep, LandStep)}
        | {"altitude": {"type": "altitude", "target_z_m": 1.5, "vz_ms": 0.4}},
    }}


@router.post("/plan")
def plan(seq: IndoorSequence) -> dict:
    return {"success": True, "data": plan_to_dict(build_plan(seq))}


@router.post("/start")
def start(req: IndoorStartRequest, request: Request) -> dict:
    if not req.confirm_clear_area:
        raise FcError("Confirmez que la zone est dégagée et les hélices protégées avant le vol réel.")
    built = build_plan(req)
    if not built.flyable:
        raise FcError("Séquence non exécutable : " + " ; ".join(built.errors))
    return {"success": True, "data": request.app.state.fc.start_indoor(built, req.calibration)}


@router.post("/heartbeat")
def heartbeat(request: Request) -> dict:
    return {"success": True, "data": request.app.state.fc.indoor_heartbeat()}


@router.post("/stop")
def stop(request: Request) -> dict:
    return {"success": True, "data": request.app.state.fc.indoor_stop()}


@router.get("/status")
def status(request: Request) -> dict:
    return {"success": True, "data": request.app.state.fc.indoor_status()}
