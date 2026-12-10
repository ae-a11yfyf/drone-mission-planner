"""
Moteur de conversion Physique → commandes RC (µs) et trajectoire prévue.

Modèle (mode ANGLE, boucle ouverte, aucune mesure de position) :
- gaz % = (stationnaire + gain_montée × vz) × (1 + compensation_batterie)  ; en translation,
  le stationnaire est divisé par cos(inclinaison) pour garder la portance verticale ;
- inclinaison (°) = vitesse / coefficient (m/s par degré) ; manche = 1500 ± inclinaison/limite × 500 ;
- lacet : manche = 1500 ± vitesse/vitesse_plein_manche × 500 ;
- durée d'un bloc = distance / vitesse (ou angle / vitesse angulaire, ou Δz / vz).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace

from .models import (
    AltitudeStep, Calibration, HoverStep, IndoorSequence, LandStep, MoveStep, TakeoffStep, YawStep,
)

RC_MIN, RC_MID, RC_MAX = 1000, 1500, 2000
STICK_SPAN = 500
DISARM_HOLD_S = 0.5
PRE_ARM_LOW_S = 1.0  # Betaflight exige de voir l'interrupteur d'armement BAS avant de l'armer
SAMPLE_DT_S = 0.1
CEILING_WARN_M = 0.3
MIN_THROTTLE_RATIO = 0.5  # en vol, jamais moins de 50 % du gaz de stationnaire (chute libre sinon)
DIRECTION_LABELS = {"forward": "Avancer", "backward": "Reculer", "left": "Crabe gauche", "right": "Crabe droite"}


@dataclass(frozen=True)
class Pose:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    yaw_deg: float = 0.0


@dataclass(frozen=True)
class RcCommand:
    roll: int = RC_MID
    pitch: int = RC_MID
    yaw: int = RC_MID
    throttle: int = RC_MIN
    armed: bool = False


@dataclass(frozen=True)
class Segment:
    step_index: int  # -1 = armement / coupure
    label: str
    t0: float
    duration: float
    start: Pose
    end: Pose
    rc: RcCommand

    def pose_at(self, t: float) -> Pose:
        k = 0.0 if self.duration <= 0 else min(1.0, max(0.0, (t - self.t0) / self.duration))
        lerp = lambda a, b: a + (b - a) * k  # noqa: E731
        return Pose(lerp(self.start.x, self.end.x), lerp(self.start.y, self.end.y),
                    lerp(self.start.z, self.end.z), lerp(self.start.yaw_deg, self.end.yaw_deg))


@dataclass(frozen=True)
class Plan:
    segments: tuple[Segment, ...]
    total_s: float
    warnings: tuple[dict, ...]
    errors: tuple[str, ...]

    @property
    def flyable(self) -> bool:
        return not self.errors

    def segment_at(self, t: float) -> Segment | None:
        if t >= self.total_s:
            return None
        return next((s for s in self.segments if s.t0 <= t < s.t0 + s.duration), self.segments[-1])


# --- conversions élémentaires ----------------------------------------------------
def throttle_pct(cal: Calibration, vz_ms: float, tilt_deg: float = 0.0) -> float:
    hover = cal.hover_throttle_pct / math.cos(math.radians(tilt_deg))
    return (hover + cal.climb_gain_pct_per_ms * vz_ms) * (1 + cal.battery_comp_pct / 100)


def pct_to_us(pct: float) -> int:
    return int(round(RC_MIN + max(0.0, min(100.0, pct)) * 10))


def tilt_for_speed(cal: Calibration, speed_ms: float) -> float:
    return speed_ms / cal.speed_per_tilt_deg


def stick_us(value: float, full_scale: float, sign: int) -> int:
    offset = min(1.0, value / full_scale) * STICK_SPAN
    return int(round(RC_MID + sign * offset))


def normalize_deg(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


# --- construction du plan --------------------------------------------------------
class _Builder:
    def __init__(self, seq: IndoorSequence) -> None:
        self.seq = seq
        self.cal = seq.calibration
        self.t = 0.0
        self.pose = Pose()
        self.airborne = False
        self.landed = False
        self.segments: list[Segment] = []
        self.warnings: list[dict] = []
        self.errors: list[str] = []

    def warn(self, level: str, text: str) -> None:
        self.warnings.append({"level": level, "text": text})

    def throttle(self, idx: int, vz: float, tilt: float = 0.0) -> int:
        pct = throttle_pct(self.cal, vz, tilt)
        floor = self.cal.hover_throttle_pct * MIN_THROTTLE_RATIO
        if pct > self.cal.max_throttle_pct:
            self.errors.append(f"Bloc {idx + 1} : {pct:.0f} % de gaz requis > maximum {self.cal.max_throttle_pct:.0f} %.")
        elif pct < floor:
            self.errors.append(f"Bloc {idx + 1} : {pct:.0f} % de gaz seulement (< {floor:.0f} %, moitié du stationnaire) : "
                               "chute probable — réduisez la vitesse de descente ou le gain de montée.")
        return pct_to_us(max(floor, min(pct, self.cal.max_throttle_pct)))

    def add(self, idx: int, label: str, duration: float, end: Pose, rc: RcCommand) -> None:
        self.segments.append(Segment(idx, label, self.t, duration, self.pose, end, rc))
        self.t += duration
        self.pose = end

    def require_airborne(self, idx: int, what: str) -> bool:
        if not self.airborne:
            self.errors.append(f"Bloc {idx + 1} ({what}) : le drone doit d'abord décoller.")
        return self.airborne

    # --- blocs ------------------------------------------------------------------
    def vertical(self, idx: int, target: float, vz: float, label: str) -> None:
        dz = target - self.pose.z
        if abs(dz) < 1e-6:
            self.warn("warn", f"Bloc {idx + 1} : déjà à {target:.2f} m, bloc ignoré.")
            return
        signed_vz = math.copysign(vz, dz)
        rc = RcCommand(throttle=self.throttle(idx, signed_vz), armed=True)
        self.add(idx, label, abs(dz) / vz, replace(self.pose, z=target), rc)

    def takeoff(self, idx: int, s: TakeoffStep) -> None:
        if self.airborne:
            self.errors.append(f"Bloc {idx + 1} : décollage alors que le drone est déjà en vol.")
            return
        if self.landed:
            # Après la coupure, la FC refuserait de réarmer avec les gaz levés : une séquence = un vol.
            self.errors.append(f"Bloc {idx + 1} : nouveau décollage après atterrissage interdit (une séquence = un vol).")
            return
        self.vertical(idx, s.target_z_m, s.vz_ms, f"Décollage → {s.target_z_m:.2f} m")
        self.airborne = True

    def altitude(self, idx: int, s: AltitudeStep) -> None:
        if self.require_airborne(idx, "altitude"):
            self.vertical(idx, s.target_z_m, s.vz_ms, f"Altitude → {s.target_z_m:.2f} m")

    def move(self, idx: int, s: MoveStep) -> None:
        if not self.require_airborne(idx, "déplacement"):
            return
        tilt = tilt_for_speed(self.cal, s.speed_ms)
        limit = min(self.cal.max_tilt_deg, self.cal.angle_limit_deg)  # au-delà, le manche saturerait
        if tilt > limit:
            self.errors.append(f"Bloc {idx + 1} : {s.speed_ms} m/s exige {tilt:.0f}° d'inclinaison "
                               f"> maximum {limit:.0f}°.")
        psi = math.radians(self.pose.yaw_deg)
        fwd, right = (math.sin(psi), math.cos(psi)), (math.cos(psi), -math.sin(psi))
        vec, sign, axis = {"forward": (fwd, 1, "pitch"), "backward": (fwd, -1, "pitch"),
                           "right": (right, 1, "roll"), "left": (right, -1, "roll")}[s.direction]
        stick = stick_us(tilt, self.cal.angle_limit_deg, sign)
        rc = RcCommand(throttle=self.throttle(idx, 0.0, min(tilt, 80)), armed=True,
                       **{axis: stick})
        d = s.distance_m * (1 if s.direction in ("forward", "right") else -1)
        end = replace(self.pose, x=self.pose.x + vec[0] * d, y=self.pose.y + vec[1] * d)
        self.add(idx, f"{DIRECTION_LABELS[s.direction]} {s.distance_m:.2f} m", s.distance_m / s.speed_ms, end, rc)

    def yaw(self, idx: int, s: YawStep) -> None:
        if not self.require_airborne(idx, "rotation"):
            return
        delta = s.angle_deg if s.mode == "relative" else normalize_deg(s.angle_deg - self.pose.yaw_deg)
        if abs(delta) < 1e-6:
            self.warn("warn", f"Bloc {idx + 1} : rotation nulle, bloc ignoré.")
            return
        if s.rate_dps > self.cal.yaw_rate_full_dps:
            self.errors.append(f"Bloc {idx + 1} : {s.rate_dps:.0f}°/s > lacet plein manche ({self.cal.yaw_rate_full_dps:.0f}°/s).")
        rc = RcCommand(yaw=stick_us(s.rate_dps, self.cal.yaw_rate_full_dps, 1 if delta > 0 else -1),
                       throttle=self.throttle(idx, 0.0), armed=True)
        end = replace(self.pose, yaw_deg=self.pose.yaw_deg + delta)
        what = "absolue" if s.mode == "absolute" else "relative"
        self.add(idx, f"Rotation {delta:+.0f}° ({what})", abs(delta) / s.rate_dps, end, rc)

    def hover(self, idx: int, s: HoverStep) -> None:
        if self.require_airborne(idx, "stationnaire"):
            rc = RcCommand(throttle=self.throttle(idx, 0.0), armed=True)
            self.add(idx, f"Stationnaire {s.duration_s:.1f} s", s.duration_s, self.pose, rc)

    def land(self, idx: int, s: LandStep) -> None:
        if not self.require_airborne(idx, "atterrissage"):
            return
        if self.pose.z > 0:
            rc = RcCommand(throttle=self.throttle(idx, -s.vz_ms), armed=True)
            self.add(idx, "Atterrissage → 0.00 m", self.pose.z / s.vz_ms, replace(self.pose, z=0.0), rc)
        self.add(-1, "Coupure moteurs (disarm)", DISARM_HOLD_S, self.pose, RcCommand(armed=False))
        self.airborne = False
        self.landed = True

    def build(self) -> Plan:
        self.add(-1, "Désarmé (gaz coupés)", PRE_ARM_LOW_S, self.pose, RcCommand(armed=False))
        self.add(-1, "Armement (gaz coupés)", self.cal.arm_delay_s, self.pose, RcCommand(armed=True))
        handlers = {TakeoffStep: self.takeoff, AltitudeStep: self.altitude, MoveStep: self.move,
                    YawStep: self.yaw, HoverStep: self.hover, LandStep: self.land}
        for idx, step in enumerate(self.seq.steps):
            handlers[type(step)](idx, step)
        self.check_end_and_ceiling()
        return Plan(tuple(self.segments), self.t, tuple(self.warnings), tuple(self.errors))

    def check_end_and_ceiling(self) -> None:
        if self.airborne:
            self.errors.append("La séquence doit se terminer par un atterrissage.")
        ceiling = self.seq.ceiling_m
        top = max((s.end.z for s in self.segments), default=0.0)
        if top > ceiling:
            self.errors.append(f"Hauteur prévue {top:.2f} m au-dessus du plafond de sécurité ({ceiling:.2f} m).")
        elif top > ceiling - CEILING_WARN_M:
            self.warn("warn", f"Hauteur max {top:.2f} m à moins de {CEILING_WARN_M} m du plafond.")


def build_plan(seq: IndoorSequence) -> Plan:
    return _Builder(seq).build()


def sample_plan(plan: Plan, dt: float = SAMPLE_DT_S) -> list[dict]:
    """Trajectoire échantillonnée (pour les vues dessus / profil et le curseur animé)."""
    out = []
    for i, seg in enumerate(plan.segments):
        steps = max(1, math.ceil(seg.duration / dt))
        for k in range(steps):
            t = seg.t0 + seg.duration * k / steps
            out.append({"t": round(t, 3), "seg": i, **{f: round(v, 3) for f, v in asdict(seg.pose_at(t)).items()}})
    if plan.segments:
        last = plan.segments[-1]
        out.append({"t": round(plan.total_s, 3), "seg": len(plan.segments) - 1,
                    **{f: round(v, 3) for f, v in asdict(last.end).items()}})
    return out


def plan_to_dict(plan: Plan) -> dict:
    return {
        "total_s": round(plan.total_s, 3),
        "flyable": plan.flyable,
        "errors": list(plan.errors),
        "warnings": list(plan.warnings),
        "segments": [
            {"step_index": s.step_index, "label": s.label, "t0": round(s.t0, 3), "duration": round(s.duration, 3),
             "start": asdict(s.start), "end": asdict(s.end), "rc": asdict(s.rc)}
            for s in plan.segments
        ],
        "samples": sample_plan(plan),
    }
