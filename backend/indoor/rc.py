"""
Trames MSP_SET_RAW_RC (commande 200) : 16 bits non signés par voie, little-endian.

Ordre des voies = ordre du récepteur (avant le `map` du firmware) : par défaut AETR
(Roll, Pitch, Throttle, Yaw), puis AUX1.. ; armement et mode ANGLE sur des voies AUX.
"""
from __future__ import annotations

import struct

from ..fc.msp import MspCommand, encode
from .kinematics import RC_MAX, RC_MID, RC_MIN, RcCommand
from .models import Calibration

AUX_DEFAULT_US = 1000


def channel_values(rc: RcCommand, cal: Calibration) -> list[int]:
    sticks = {"A": rc.roll, "E": rc.pitch, "T": rc.throttle, "R": rc.yaw}
    values = [AUX_DEFAULT_US] * cal.channel_count
    for i, letter in enumerate(cal.channel_map):
        values[i] = sticks[letter]
    values[cal.arm_channel - 1] = cal.arm_value_us if rc.armed else cal.disarm_value_us
    values[cal.mode_channel - 1] = cal.mode_value_us
    return values


def raw_rc_payload(values: list[int]) -> bytes:
    if any(not RC_MIN <= v <= RC_MAX for v in values):
        raise ValueError(f"Valeur RC hors [1000, 2000] µs : {values}")
    return struct.pack(f"<{len(values)}H", *values)


def raw_rc_frame(rc: RcCommand, cal: Calibration, prefer_v1: bool = True) -> bytes:
    return encode(MspCommand.SET_RAW_RC, raw_rc_payload(channel_values(rc, cal)), prefer_v1)


def failsafe_command() -> RcCommand:
    """Arrêt d'urgence : gaz coupés, manches au neutre, désarmé."""
    return RcCommand(roll=RC_MID, pitch=RC_MID, yaw=RC_MID, throttle=RC_MIN, armed=False)
