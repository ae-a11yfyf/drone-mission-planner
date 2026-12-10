"""Modèles d'entrée validés (Pydantic). Toute donnée venant de l'UI passe par ici."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

VehicleType = Literal["multirotor", "fixedwing"]
EndAction = Literal["rth", "loiter", "land"]
LoiterDirection = Literal["cw", "ccw"]


class StrictModel(BaseModel):
    """Refuse tout champ inconnu : une faute de nom côté interface devient une erreur 422,
    jamais une valeur par défaut appliquée en silence."""

    model_config = ConfigDict(extra="forbid")


class LatLon(StrictModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)

    def as_tuple(self) -> tuple[float, float]:
        return (self.lat, self.lon)


class Waypoint(LatLon):
    agl: float = Field(default=30, ge=1, le=1000, description="Hauteur sol (m)")
    hold_s: int = Field(default=0, ge=0, le=3600, description="Stationnaire (multirotor) / orbite (aile) en s")
    photo: bool = False
    poi_id: str | None = Field(default=None, max_length=40)


class Poi(LatLon):
    id: str = Field(min_length=1, max_length=40)
    height: float = Field(default=0, ge=0, le=500, description="Hauteur de la cible (m)")


class BatteryParams(StrictModel):
    capacity_mah: float = Field(default=1800, gt=0, le=100_000)
    avg_current_a: float = Field(default=14, gt=0, le=500)
    speed_ms: float = Field(default=10, ge=0.5, le=60)
    climb_rate_ms: float = Field(default=3, ge=0.1, le=20)
    alert_ratio: float = Field(default=0.75, ge=0.1, le=1)


class FixedWingParams(StrictModel):
    stall_speed_ms: float = Field(default=9, ge=3, le=40)
    bank_angle_deg: float = Field(default=30, ge=10, le=60, description="Inclinaison max (iNav nav_fw_bank_angle)")
    max_climb_deg: float = Field(default=15, ge=2, le=45, description="Pente de montée max (nav_fw_climb_angle)")
    max_dive_deg: float = Field(default=15, ge=2, le=45, description="Pente de descente max (nav_fw_dive_angle)")
    loiter_radius_m: float = Field(default=40, ge=10, le=300, description="nav_fw_loiter_radius (≤ 300 m)")
    loiter_direction: LoiterDirection = "cw"


class MissionSettings(StrictModel):
    safety_margin_m: float = Field(default=20, ge=0, le=300)
    end_action: EndAction = "rth"
    land_after_rth: bool = True
    repeat_count: int = Field(default=0, ge=0, le=20, description="Répétitions supplémentaires (JUMP)")
    photo_trigger_dist_m: float = Field(default=0, ge=0, le=1000)
    inav_alt_mode: Literal["relative", "amsl"] = "relative"


class Mission(StrictModel):
    vehicle: VehicleType = "multirotor"
    home: LatLon | None = None
    waypoints: list[Waypoint] = Field(default_factory=list, max_length=500)
    pois: list[Poi] = Field(default_factory=list, max_length=50)
    settings: MissionSettings = Field(default_factory=MissionSettings)
    battery: BatteryParams = Field(default_factory=BatteryParams)
    fixed_wing: FixedWingParams = Field(default_factory=FixedWingParams)

    @property
    def is_fixed_wing(self) -> bool:
        return self.vehicle == "fixedwing"

    def effective_home(self) -> tuple[float, float] | None:
        """Point de départ explicite, sinon premier waypoint."""
        if self.home is not None:
            return self.home.as_tuple()
        if self.waypoints:
            return self.waypoints[0].as_tuple()
        return None


class DeviceProfile(StrictModel):
    """Configuration d'appareil sauvegardée par l'utilisateur (« Mon 5 pouces GPS »)."""

    name: str = Field(min_length=1, max_length=40, pattern=r"^[\w .,()'’+#-]+$")
    vehicle: VehicleType = "multirotor"
    weight_g: float = Field(default=0, ge=0, le=25_000)
    default_agl: float = Field(default=30, ge=1, le=1000)
    safety_margin_m: float = Field(default=20, ge=0, le=300)
    battery: BatteryParams = Field(default_factory=BatteryParams)
    fixed_wing: FixedWingParams = Field(default_factory=FixedWingParams)


class SimplifyRequest(StrictModel):
    points: list[LatLon] = Field(min_length=2, max_length=20_000)
    epsilon_m: float = Field(default=8, gt=0, le=500)


class SurveyRequest(StrictModel):
    polygon: list[LatLon] = Field(min_length=3, max_length=200)
    spacing_m: float = Field(default=30, ge=2, le=1000)
    angle_deg: float = Field(default=0, ge=-360, le=360)


class ExportRequest(StrictModel):
    mission: Mission
    format: Literal["inav", "ardupilot"]


class ConnectRequest(StrictModel):
    port: str | None = Field(default=None, max_length=64)


class UploadRequest(StrictModel):
    mission: Mission
    save: bool = True
    verify: bool = True
    apply_fw_settings: bool = False
