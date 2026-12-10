"""
Vérification de l'état réel de la FC avant d'envoyer des gaz (Betaflight et iNav).

MSP_BOXIDS (119) donne les identifiants permanents des modes actifs, dans l'ordre des bits
de `flightModeFlags` renvoyés par MSP_STATUS (101) :
    u16 cycleTime | u16 erreurs I2C | u16 capteurs | u32 flightModeFlags | ...
Identifiants permanents (identiques Betaflight / iNav) : ARM = 0, ANGLE = 1.
"""
from __future__ import annotations

import struct

from ..fc.msp import MspCommand, MspError
from ..fc.transport import MspTransport

BOX_ARM = 0
BOX_ANGLE = 1
STATUS_FLAGS_OFFSET = 6
STATUS_MIN_LEN = STATUS_FLAGS_OFFSET + 4


class PreflightError(RuntimeError):
    """La FC n'est pas dans un état sûr pour la séquence."""


class FlightModeProbe:
    def __init__(self, transport: MspTransport) -> None:
        self._t = transport
        self._boxes: tuple[int, ...] = ()

    def load(self) -> None:
        """À appeler avant toute trame : vérifie que ARM et ANGLE sont configurés sur la FC."""
        try:
            self._boxes = tuple(self._t.request(MspCommand.BOXIDS))
        except MspError as exc:
            raise PreflightError(f"Liste des modes de la FC illisible : {exc}") from exc
        if BOX_ARM not in self._boxes:
            raise PreflightError("Aucun interrupteur ARM configuré sur la FC (onglet Modes).")
        if BOX_ANGLE not in self._boxes:
            raise PreflightError("Mode ANGLE non configuré sur la FC (onglet Modes) : vol réel interdit.")

    def active_modes(self) -> set[int]:
        payload = self._t.request(MspCommand.STATUS)
        if len(payload) < STATUS_MIN_LEN:
            raise MspError("Réponse MSP_STATUS tronquée")
        mask = struct.unpack_from("<I", payload, STATUS_FLAGS_OFFSET)[0]
        return {box for bit, box in enumerate(self._boxes[:32]) if mask >> bit & 1}

    def verify_ready(self) -> str | None:
        """Message d'arrêt si la FC n'est pas armée en mode ANGLE, sinon None."""
        try:
            modes = self.active_modes()
        except MspError as exc:
            return f"Statut de la FC illisible avant décollage : {exc}"
        if BOX_ARM not in modes:
            return ("La FC n'a pas armé (interrupteur, gaz bas, angle, calibrage accéléromètre ?) : "
                    "décollage annulé.")
        if BOX_ANGLE not in modes:
            return "Mode ANGLE inactif sur la FC : décollage annulé (risque de retournement)."
        return None
