"""Fixtures partagées : altimétrie simulée et carte de vol iNav simulée (port série virtuel)."""
from __future__ import annotations

import struct

import pytest

from backend.fc.msp import MspCommand, MspParser, WP_STRUCT, crc8_dvb_s2
from backend.geo.elevation import ElevationService


def const_provider(value: float):
    async def provider(_client, points):
        return [value] * len(points)
    return provider


def func_provider(fn):
    async def provider(_client, points):
        return [fn(lat, lon) for lat, lon in points]
    return provider


@pytest.fixture
def flat_elevation() -> ElevationService:
    return ElevationService(providers=[("Fake", const_provider(100.0))])


def encode_reply(command: int, payload: bytes = b"", error: bool = False, version: int = 2) -> bytes:
    direction = b"!" if error else b">"
    if version == 1:
        head = bytes([len(payload), command])
        checksum = 0
        for b in head + payload:
            checksum ^= b
        return b"$M" + direction + head + payload + bytes([checksum])
    body = struct.pack("<BHH", 0, command, len(payload)) + payload
    return b"$X" + direction + body + bytes([crc8_dvb_s2(body)])


DEFAULT_SETTINGS = {
    b"nav_fw_loiter_radius": (7500).to_bytes(2, "little"),
    b"fw_loiter_direction": bytes([0]),
}


class FakeInav:
    """Port série virtuel simulant une carte iNav ; répond dans la version MSP de la requête."""

    def __init__(self, variant: bytes = b"INAV", max_wp: int = 120, silent: bool = False, corrupt_readback: bool = False):
        self.variant = variant
        self.max_wp = max_wp
        self.silent = silent
        self.corrupt_readback = corrupt_readback
        self.waypoints: dict[int, bytes] = {}
        self.settings: dict[bytes, bytes] = dict(DEFAULT_SETTINGS)
        self.saved = False
        self.closed = False
        self.raw_writes: list[bytes] = []  # trames brutes reçues, pour vérification octet par octet
        # Simulation Betaflight du séquenceur : armement seulement après avoir vu l'interrupteur BAS
        self.box_ids = [0, 1, 2]  # ARM, ANGLE, HORIZON
        self.arming_allowed = True
        self.armed = False
        self.angle = False
        self._arm_seen_low = False
        self._out = bytearray()
        self._parser = MspParser()
        self.in_waiting = 0

    def _setting(self, payload: bytes, write: bool) -> bytes | None:
        name, _, value = payload.partition(b"\x00")
        if name not in self.settings:
            return None
        if write:
            if len(value) != len(self.settings[name]):
                return None
            self.settings[name] = value
            return b""
        return self.settings[name]

    def _handle(self, cmd: int, payload: bytes) -> bytes | None:
        simple = {
            MspCommand.API_VERSION: bytes([0, 2, 5]),
            MspCommand.FC_VARIANT: self.variant,
            MspCommand.FC_VERSION: bytes([7, 1, 2]),
            MspCommand.RAW_GPS: struct.pack("<BBiihHHH", 2, 11, 452_000_000, 51_000_000, 320, 150, 900, 120),
        }
        if cmd in simple:
            return simple[cmd]
        if cmd == MspCommand.WP_GETINFO:
            last = self.waypoints.get(max(self.waypoints)) if self.waypoints else None
            valid = int(bool(last) and last[-1] == 0xA5)
            return bytes([0, self.max_wp, valid, len(self.waypoints)])
        if cmd == MspCommand.SET_WP:
            self.waypoints[payload[0]] = payload
            return b""
        if cmd == MspCommand.WP:
            rec = self.waypoints.get(payload[0], WP_STRUCT.pack(payload[0], 0, 0, 0, 0, 0, 0, 0, 0))
            return rec[:-1] + bytes([0x11]) if self.corrupt_readback else rec
        if cmd == MspCommand.WP_MISSION_SAVE:
            self.saved = True
            return b""
        if cmd in (MspCommand.COMMON_SETTING, MspCommand.COMMON_SET_SETTING):
            return self._setting(payload, write=cmd == MspCommand.COMMON_SET_SETTING)
        if cmd == MspCommand.SET_RAW_RC:
            self._rc(struct.unpack(f"<{len(payload) // 2}H", payload))
            return b""
        if cmd == MspCommand.BOXIDS:
            return bytes(self.box_ids)
        if cmd == MspCommand.STATUS:
            active = {0: self.armed, 1: self.angle}
            mask = sum(1 << bit for bit, box in enumerate(self.box_ids) if active.get(box))
            return struct.pack("<HHHIB", 125, 0, 0x23, mask, 0)
        return None

    def _rc(self, ch: tuple[int, ...]) -> None:
        arm_high, throttle_low = ch[4] >= 1700, ch[2] <= 1050
        if not arm_high:
            self.armed, self._arm_seen_low = False, True
        elif not self.armed and self._arm_seen_low and throttle_low and self.arming_allowed:
            self.armed = True
        self.angle = 1300 <= ch[5] <= 1700

    def write(self, data: bytes) -> int:
        self.raw_writes.append(bytes(data))
        for frame in self._parser.feed(data):
            reply = None if self.silent else self._handle(frame.command, frame.payload)
            if reply is not None:
                self._out.extend(b"\x00garbage" + encode_reply(frame.command, reply, version=frame.version))
            elif not self.silent:
                self._out.extend(encode_reply(frame.command, error=True, version=frame.version))
        self.in_waiting = len(self._out)
        return len(data)

    def read(self, size: int = 1) -> bytes:
        chunk = bytes(self._out[:size])
        del self._out[:size]
        self.in_waiting = len(self._out)
        return chunk

    def reset_input_buffer(self) -> None:
        self._out.clear()
        self.in_waiting = 0

    def close(self) -> None:
        self.closed = True


class FastClock:
    """Horloge factice : chaque lecture avance de 0,1 s (timeouts instantanés en test)."""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        self.t += 0.1
        return self.t
