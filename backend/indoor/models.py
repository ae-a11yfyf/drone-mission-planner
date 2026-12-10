"""
Séquenceur intérieur (drone sans GPS ni baromètre) : blocs d'action en unités physiques.

Repère : origine (0, 0, 0) = point de décollage, x = droite, y = avant initial, z = hauteur
au-dessus du sol de décollage ; cap (yaw) en degrés, 0 = cap initial, positif = horaire.
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import Field, field_validator, model_validator

from ..models import StrictModel


class TakeoffStep(StrictModel):
    type: Literal["takeoff"] = "takeoff"
    target_z_m: float = Field(default=1.0, gt=0, le=10, description="Hauteur cible (m / décollage)")
    vz_ms: float = Field(default=0.5, ge=0.05, le=3, description="Vitesse verticale (m/s)")


class AltitudeStep(StrictModel):
    type: Literal["altitude"] = "altitude"
    target_z_m: float = Field(default=1.5, ge=0.1, le=10)
    vz_ms: float = Field(default=0.4, ge=0.05, le=3)


class MoveStep(StrictModel):
    type: Literal["move"] = "move"
    direction: Literal["forward", "backward", "left", "right"] = "forward"
    distance_m: float = Field(default=2.0, gt=0, le=50)
    speed_ms: float = Field(default=0.5, ge=0.05, le=5)


class YawStep(StrictModel):
    type: Literal["yaw"] = "yaw"
    angle_deg: float = Field(default=90, ge=-180, le=180, description="+ = horaire (à droite)")
    mode: Literal["relative", "absolute"] = "relative"
    rate_dps: float = Field(default=45, ge=5, le=360)


class HoverStep(StrictModel):
    type: Literal["hover"] = "hover"
    duration_s: float = Field(default=2.0, gt=0, le=120)


class LandStep(StrictModel):
    type: Literal["land"] = "land"
    vz_ms: float = Field(default=0.3, ge=0.05, le=2)


Step = Annotated[Union[TakeoffStep, AltitudeStep, MoveStep, YawStep, HoverStep, LandStep], Field(discriminator="type")]
STICKS = "AETR"


class Calibration(StrictModel):
    """Modèle cinématique calibrable (un tiny whoop 1S par défaut, mode ANGLE)."""

    hover_throttle_pct: float = Field(default=42, ge=15, le=85, description="Gaz de stationnaire")
    climb_gain_pct_per_ms: float = Field(default=8, ge=0, le=60, description="% de gaz par m/s vertical")
    speed_per_tilt_deg: float = Field(default=0.08, ge=0.005, le=1, description="m/s par degré d'inclinaison")
    battery_comp_pct: float = Field(default=0, ge=-15, le=15, description="Compensation tension LiPo")
    angle_limit_deg: float = Field(default=55, ge=10, le=85, description="Inclinaison à plein manche (angle mode)")
    yaw_rate_full_dps: float = Field(default=200, ge=30, le=1500, description="Lacet à plein manche (°/s)")
    max_tilt_deg: float = Field(default=20, ge=2, le=45, description="Inclinaison max autorisée (sécurité)")
    max_throttle_pct: float = Field(default=75, ge=30, le=100, description="Gaz max autorisés (sécurité)")
    channel_map: str = Field(default="AETR", min_length=4, max_length=4)
    channel_count: int = Field(default=8, ge=5, le=16)
    arm_channel: int = Field(default=5, ge=5, le=16, description="Canal d'armement (5 = AUX1)")
    arm_value_us: int = Field(default=1900, ge=1000, le=2000)
    disarm_value_us: int = Field(default=1000, ge=1000, le=2000)
    mode_channel: int = Field(default=6, ge=5, le=16, description="Canal du mode ANGLE (obligatoire : en acro, "
                                                                     "un manche constant = rotation continue)")
    mode_value_us: int = Field(default=1500, ge=1000, le=2000)
    rate_hz: int = Field(default=50, ge=10, le=100)
    arm_delay_s: float = Field(default=1.0, ge=0.3, le=5, description="Armé gaz coupés avant décollage")

    @field_validator("channel_map")
    @classmethod
    def _valid_map(cls, value: str) -> str:
        upper = value.upper()
        if sorted(upper) != sorted(STICKS):
            raise ValueError("L'ordre des voies doit être une permutation de AETR")
        return upper

    @model_validator(mode="after")
    def _valid_aux(self) -> "Calibration":
        if self.arm_channel > self.channel_count:
            raise ValueError("Le canal d'armement dépasse le nombre de voies envoyées")
        if self.mode_channel > self.channel_count:
            raise ValueError("Le canal de mode dépasse le nombre de voies envoyées")
        if self.mode_channel == self.arm_channel:
            raise ValueError("Canaux d'armement et de mode identiques")
        return self


class IndoorSequence(StrictModel):
    steps: list[Step] = Field(min_length=1, max_length=100)
    calibration: Calibration = Field(default_factory=Calibration)
    ceiling_m: float = Field(default=2.5, ge=0.5, le=10, description="Plafond de sécurité (m)")


class IndoorStartRequest(IndoorSequence):
    confirm_clear_area: bool = False
