"""Client haut niveau iNav : identification, GPS, réglages, lecture/écriture de mission."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Callable, Sequence

from ..config import MSP_SAVE_TIMEOUT_S
from ..mission.inav_mapper import InavWaypoint, MissionBuildError
from .msp import (
    GpsStatus,
    MspCommand,
    MspError,
    WaypointRecord,
    WpInfo,
    unpack_api_version,
    unpack_fc_variant,
    unpack_fc_version,
    unpack_raw_gps,
    unpack_waypoint,
    unpack_wp_info,
)
from .transport import MspTransport

ProgressFn = Callable[[int, int], None]
SETTING_SIZES = (1, 2, 4)
# Réglages iNav de l'orbite d'aile volante (globaux, non portés par les waypoints).
FW_LOITER_RADIUS = "nav_fw_loiter_radius"  # uint16, cm
FW_LOITER_DIRECTION = "fw_loiter_direction"  # enum : RIGHT=0 (horaire), LEFT=1 (anti-horaire)
LOITER_DIRECTION_VALUES = {"cw": 0, "ccw": 1}


@dataclass(frozen=True)
class FcIdentity:
    variant: str
    version: str
    api_version: str

    @property
    def is_inav(self) -> bool:
        return self.variant.upper() == "INAV"

    def to_dict(self) -> dict:
        return {**asdict(self), "is_inav": self.is_inav}


@dataclass(frozen=True)
class FwLoiterSettings:
    radius_m: float
    direction: str  # "cw" | "ccw"

    def as_values(self) -> dict[str, int]:
        return {FW_LOITER_RADIUS: int(round(self.radius_m * 100)),
                FW_LOITER_DIRECTION: LOITER_DIRECTION_VALUES[self.direction]}


@dataclass(frozen=True)
class UploadReport:
    sent: int
    verified: bool
    mismatches: tuple[int, ...]
    saved: bool
    fc_waypoint_count: int
    fc_mission_valid: bool
    settings_applied: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {**asdict(self), "mismatches": list(self.mismatches)}


def to_record(item: InavWaypoint) -> WaypointRecord:
    return WaypointRecord(item.number, int(item.action), item.lat_e7, item.lon_e7,
                          item.alt_cm, item.p1, item.p2, item.p3, item.flag)


def _setting_name(name: str) -> bytes:
    return name.encode("ascii") + b"\x00"


class InavClient:
    def __init__(self, transport: MspTransport) -> None:
        self._t = transport

    def identify(self) -> FcIdentity:
        api = unpack_api_version(self._t.request(MspCommand.API_VERSION))
        variant = unpack_fc_variant(self._t.request(MspCommand.FC_VARIANT))
        version = unpack_fc_version(self._t.request(MspCommand.FC_VERSION))
        return FcIdentity(variant, version, api)

    def ping(self) -> None:
        """Commande commune à tous les firmwares MSP : vérifie que la liaison répond."""
        self._t.request(MspCommand.API_VERSION)

    def wp_info(self) -> WpInfo:
        return unpack_wp_info(self._t.request(MspCommand.WP_GETINFO))

    def gps(self) -> GpsStatus:
        return unpack_raw_gps(self._t.request(MspCommand.RAW_GPS))

    def read_waypoint(self, number: int) -> WaypointRecord:
        return unpack_waypoint(self._t.request(MspCommand.WP, bytes([number])))

    # --- réglages (MSP2_COMMON_SETTING / SET_SETTING) -----------------------------
    def read_setting(self, name: str) -> bytes:
        return self._t.request(MspCommand.COMMON_SETTING, _setting_name(name))

    def write_setting(self, name: str, value: int) -> None:
        """Écrit un entier en respectant la taille du réglage telle que rapportée par la FC."""
        size = len(self.read_setting(name))
        if size not in SETTING_SIZES:
            raise MspError(f"Réglage {name} : taille inattendue ({size} octets)")
        if not 0 <= value < 1 << (8 * size):
            raise MissionBuildError(f"Réglage {name} : valeur {value} hors plage")
        self._t.request(MspCommand.COMMON_SET_SETTING, _setting_name(name) + value.to_bytes(size, "little"))

    def apply_settings(self, values: dict[str, int]) -> dict[str, int]:
        for name, value in values.items():
            self.write_setting(name, value)
        return dict(values)

    # --- mission -----------------------------------------------------------------
    def upload(
        self,
        items: Sequence[InavWaypoint],
        save: bool = True,
        verify: bool = True,
        progress: ProgressFn | None = None,
        fw_settings: FwLoiterSettings | None = None,
    ) -> UploadReport:
        info = self.wp_info()
        if info.max_waypoints and len(items) > info.max_waypoints:
            raise MissionBuildError(f"La FC accepte {info.max_waypoints} items, la mission en compte {len(items)}")

        applied = self.apply_settings(fw_settings.as_values()) if fw_settings else {}
        records = [to_record(it) for it in items]
        for i, rec in enumerate(records):
            self._t.request(MspCommand.SET_WP, rec.pack())
            if progress:
                progress(i + 1, len(records))

        mismatches = tuple(r.number for r in records if self.read_waypoint(r.number) != r) if verify else ()
        after = self.wp_info()
        consistent = not mismatches and after.mission_valid and after.waypoint_count == len(records)
        # iNav : MSP_WP_MISSION_SAVE écrit la mission en mémoire non volatile (writeEEPROM interne,
        # qui persiste aussi les réglages modifiés ci-dessus). Écriture flash lente et non
        # idempotente : une seule tentative, timeout long.
        saved = False
        if save and consistent:
            self._t.request(MspCommand.WP_MISSION_SAVE, b"\x00", timeout_s=MSP_SAVE_TIMEOUT_S, retries=1)
            saved = True
        return UploadReport(len(records), verify, mismatches, saved, after.waypoint_count, after.mission_valid, applied)
