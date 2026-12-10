"""Détection des ports COM et repérage des cartes de vol probables (VID/PID USB)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Callable, Iterable

from serial.tools import list_ports as _list_ports

from ..config import KNOWN_FC_USB_IDS


@dataclass(frozen=True)
class PortInfo:
    device: str
    description: str
    vid: int | None
    pid: int | None
    likely_fc: bool
    chip: str | None

    def to_dict(self) -> dict:
        return asdict(self)


def _to_port_info(raw: object) -> PortInfo:
    vid = getattr(raw, "vid", None)
    pid = getattr(raw, "pid", None)
    chip = KNOWN_FC_USB_IDS.get((vid, pid)) if vid is not None and pid is not None else None
    return PortInfo(
        device=str(getattr(raw, "device", "")),
        description=str(getattr(raw, "description", "") or ""),
        vid=vid,
        pid=pid,
        likely_fc=chip is not None,
        chip=chip,
    )


def list_ports(lister: Callable[[], Iterable[object]] = _list_ports.comports) -> list[PortInfo]:
    """Ports série triés : cartes de vol probables d'abord."""
    ports = [_to_port_info(p) for p in lister()]
    return sorted(ports, key=lambda p: (not p.likely_fc, p.device))
