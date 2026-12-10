"""
Protocole MSP (MultiWii Serial Protocol) v1 et v2, tel qu'implémenté par iNav.

v1 : '$M<' taille(u8) cmd(u8) payload xor
v2 : '$X<' flag(u8) cmd(u16 LE) taille(u16 LE) payload crc8_dvb_s2(flag..payload)
Réponses : '>' (ok) ou '!' (erreur / commande refusée).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum

MSP_V1_MAX_PAYLOAD = 254
MSP_V2_MAX_PAYLOAD = 4096


class MspCommand(IntEnum):
    API_VERSION = 1
    FC_VARIANT = 2
    FC_VERSION = 3
    WP_MISSION_SAVE = 19
    WP_GETINFO = 20
    STATUS = 101
    RAW_GPS = 106
    SET_RAW_RC = 200
    WP = 118
    BOXIDS = 119
    SET_WP = 209
    EEPROM_WRITE = 250
    COMMON_SETTING = 0x1003  # MSP2 : lecture d'un réglage par nom
    COMMON_SET_SETTING = 0x1004  # MSP2 : écriture d'un réglage par nom


MSP_V1_MAX_COMMAND = 254  # 255 est réservé à l'encapsulation de trames v2 dans du v1


def fits_v1(command: int, payload: bytes = b"") -> bool:
    return command <= MSP_V1_MAX_COMMAND and len(payload) <= MSP_V1_MAX_PAYLOAD


def encode(command: int, payload: bytes = b"", prefer_v1: bool = True) -> bytes:
    """MSP v1 (`$M<`, somme XOR) quand c'est possible et demandé, sinon MSP v2 (CRC8 DVB-S2)."""
    return encode_v1(command, payload) if prefer_v1 and fits_v1(command, payload) else encode_v2(command, payload)


class MspError(RuntimeError):
    """Erreur de dialogue MSP (refus, timeout, trame invalide)."""


class MspTimeout(MspError):
    """La carte de vol n'a pas répondu à temps."""


def crc8_dvb_s2(data: bytes, crc: int = 0) -> int:
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0xD5) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def _xor(data: bytes) -> int:
    result = 0
    for byte in data:
        result ^= byte
    return result


def encode_v1(command: int, payload: bytes = b"") -> bytes:
    if command > 0xFF or len(payload) > MSP_V1_MAX_PAYLOAD:
        raise MspError("Commande ou charge utile trop grande pour MSP v1")
    head = bytes([len(payload), command])
    return b"$M<" + head + payload + bytes([_xor(head + payload)])


def encode_v2(command: int, payload: bytes = b"") -> bytes:
    if len(payload) > MSP_V2_MAX_PAYLOAD:
        raise MspError("Charge utile trop grande pour MSP v2")
    body = struct.pack("<BHH", 0, command, len(payload)) + payload
    return b"$X<" + body + bytes([crc8_dvb_s2(body)])


@dataclass(frozen=True)
class MspFrame:
    version: int
    command: int
    payload: bytes
    is_error: bool
    is_request: bool = False  # '<' : trame émise vers la FC (écho éventuel), jamais une réponse


class MspParser:
    """Analyseur en flux : tolère les octets parasites et se resynchronise sur '$'."""

    _DIRECTIONS = {ord(">"): False, ord("!"): True, ord("<"): False}

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[MspFrame]:
        self._buf.extend(data)
        frames: list[MspFrame] = []
        while True:
            start = self._buf.find(b"$")
            if start < 0:
                self._buf.clear()
                return frames
            del self._buf[:start]
            if len(self._buf) < 3:
                return frames
            proto, direction = self._buf[1], self._buf[2]
            if proto not in (ord("M"), ord("X")) or direction not in self._DIRECTIONS:
                del self._buf[0]
                continue
            parsed = self._try_v1() if proto == ord("M") else self._try_v2()
            if parsed is None:
                return frames  # trame incomplète : attendre la suite
            frame, total = parsed
            if frame is None:
                del self._buf[0]  # somme de contrôle fausse : resynchroniser
                continue
            frames.append(frame)
            del self._buf[:total]

    def _try_v1(self) -> tuple[MspFrame | None, int] | None:
        if len(self._buf) < 5:
            return None
        size, cmd = self._buf[3], self._buf[4]
        total = 6 + size
        if len(self._buf) < total:
            return None
        payload = bytes(self._buf[5 : 5 + size])
        if _xor(bytes([size, cmd]) + payload) != self._buf[5 + size]:
            return (None, total)
        return (MspFrame(1, cmd, payload, self._DIRECTIONS[self._buf[2]], self._buf[2] == ord("<")), total)

    def _try_v2(self) -> tuple[MspFrame | None, int] | None:
        if len(self._buf) < 8:
            return None
        _flag, cmd, size = struct.unpack_from("<BHH", self._buf, 3)
        if size > MSP_V2_MAX_PAYLOAD:
            return (None, 1)
        total = 9 + size
        if len(self._buf) < total:
            return None
        if crc8_dvb_s2(bytes(self._buf[3 : 8 + size])) != self._buf[8 + size]:
            return (None, total)
        frame = MspFrame(2, cmd, bytes(self._buf[8 : 8 + size]), self._DIRECTIONS[self._buf[2]], self._buf[2] == ord("<"))
        return (frame, total)


# --- Charges utiles ---------------------------------------------------------

WP_STRUCT = struct.Struct("<BBiiihhhB")  # 21 octets : n°, action, lat, lon, alt(cm), p1, p2, p3, flag


@dataclass(frozen=True)
class WaypointRecord:
    number: int
    action: int
    lat_e7: int
    lon_e7: int
    alt_cm: int
    p1: int
    p2: int
    p3: int
    flag: int

    def pack(self) -> bytes:
        return WP_STRUCT.pack(self.number, self.action, self.lat_e7, self.lon_e7,
                              self.alt_cm, self.p1, self.p2, self.p3, self.flag)


def unpack_waypoint(payload: bytes) -> WaypointRecord:
    if len(payload) < WP_STRUCT.size:
        raise MspError("Réponse MSP_WP tronquée")
    return WaypointRecord(*WP_STRUCT.unpack_from(payload))


@dataclass(frozen=True)
class WpInfo:
    capabilities: int
    max_waypoints: int
    mission_valid: bool
    waypoint_count: int


def unpack_wp_info(payload: bytes) -> WpInfo:
    if len(payload) < 4:
        raise MspError("Réponse MSP_WP_GETINFO tronquée")
    caps, max_wp, valid, count = struct.unpack_from("<BBBB", payload)
    return WpInfo(caps, max_wp, bool(valid), count)


GPS_FIX_LABELS = {0: "Aucun", 1: "2D", 2: "3D"}


@dataclass(frozen=True)
class GpsStatus:
    fix_type: int
    num_sat: int
    lat: float
    lon: float
    alt_m: int
    speed_ms: float
    course_deg: float
    hdop: float | None

    @property
    def fix_label(self) -> str:
        return GPS_FIX_LABELS.get(self.fix_type, f"Type {self.fix_type}")


def unpack_raw_gps(payload: bytes) -> GpsStatus:
    if len(payload) < 16:
        raise MspError("Réponse MSP_RAW_GPS tronquée")
    fix, sats, lat, lon, alt, speed, course = struct.unpack_from("<BBiihHH", payload)
    hdop = struct.unpack_from("<H", payload, 16)[0] / 100 if len(payload) >= 18 else None
    return GpsStatus(fix, sats, lat / 1e7, lon / 1e7, alt, speed / 100, course / 10, hdop)


def unpack_fc_variant(payload: bytes) -> str:
    return payload[:4].decode("ascii", errors="replace")


def unpack_fc_version(payload: bytes) -> str:
    if len(payload) < 3:
        raise MspError("Réponse MSP_FC_VERSION tronquée")
    return ".".join(str(b) for b in payload[:3])


def unpack_api_version(payload: bytes) -> str:
    if len(payload) < 3:
        raise MspError("Réponse MSP_API_VERSION tronquée")
    return f"{payload[1]}.{payload[2]}"
