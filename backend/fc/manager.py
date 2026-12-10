"""
Gestion de la connexion à la carte de vol (une seule à la fois, accès série protégé par verrou).
Les endpoints FastAPI synchrones s'exécutent dans un pool de threads : le verrou est indispensable.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable, Sequence

import serial

from ..config import (
    FC_STATUS_LOCK_TIMEOUT_S,
    MSP_PREFLIGHT_TIMEOUT_S,
    MSP_PROBE_TIMEOUT_S,
    MSP_RETRIES,
    MSP_TIMEOUT_S,
    SERIAL_BAUDRATE,
    SERIAL_READ_TIMEOUT_S,
    SERIAL_WRITE_TIMEOUT_S,
)
from ..indoor.fcstate import FlightModeProbe
from ..indoor.kinematics import Plan
from ..indoor.models import Calibration
from ..indoor.runner import IndoorRunner
from ..mission.inav_mapper import InavWaypoint
from .inav_client import FcIdentity, FwLoiterSettings, InavClient, UploadReport
from .msp import MspError
from .ports import PortInfo, list_ports
from .transport import MspTransport, SerialLike

log = logging.getLogger(__name__)

SerialFactory = Callable[[str], SerialLike]
COMM_ERRORS = (MspError, serial.SerialException, OSError)


class FcError(RuntimeError):
    """Erreur de connexion ou de dialogue avec la carte de vol."""


def open_serial(device: str) -> SerialLike:
    return serial.Serial(
        port=device,
        baudrate=SERIAL_BAUDRATE,
        timeout=SERIAL_READ_TIMEOUT_S,
        write_timeout=SERIAL_WRITE_TIMEOUT_S,
    )


class FcManager:
    def __init__(
        self,
        serial_factory: SerialFactory = open_serial,
        port_lister: Callable[[], list[PortInfo]] = list_ports,
    ) -> None:
        self._factory = serial_factory
        self._lister = port_lister
        self._lock = threading.RLock()
        self._serial: SerialLike | None = None
        self._client: InavClient | None = None
        self._identity: FcIdentity | None = None
        self._device: str | None = None
        self._last_status: dict = {"connected": False}
        self._indoor: IndoorRunner | None = None
        self._indoor_guard = threading.Lock()  # démarrage / déconnexion du séquenceur, jamais en file

    # --- connexion ---------------------------------------------------------
    def ports(self) -> list[dict]:
        return [p.to_dict() for p in self._lister()]

    def _candidates(self, device: str | None) -> list[str]:
        if device:
            return [device]
        ports = self._lister()
        likely = [p.device for p in ports if p.likely_fc]
        return likely or [p.device for p in ports]

    def _probe(self, device: str) -> tuple[SerialLike, InavClient, FcIdentity]:
        ser = self._factory(device)
        try:
            client = InavClient(MspTransport(ser, timeout_s=MSP_PROBE_TIMEOUT_S, retries=2))
            identity = client.identify()
        except COMM_ERRORS:
            ser.close()
            raise
        return ser, InavClient(MspTransport(ser, timeout_s=MSP_TIMEOUT_S, retries=MSP_RETRIES)), identity

    def _refuse_during_indoor_flight(self, action: str) -> None:
        """Pendant un vol du séquenceur, le port lui appartient : refus immédiat plutôt qu'une attente bloquante."""
        if self._indoor is not None and self._indoor.status().running:
            raise FcError(f"{action} impossible : une séquence intérieure est en cours (arrêtez-la d'abord).")

    def connect(self, device: str | None = None) -> dict:
        self._refuse_during_indoor_flight("Connexion")
        with self._lock:
            self._close()
            candidates = self._candidates(device)
            if not candidates:
                raise FcError("Aucun port série détecté : branchez la carte de vol en USB.")
            errors = []
            for dev in candidates:
                try:
                    self._serial, self._client, self._identity = self._probe(dev)
                except COMM_ERRORS as exc:
                    errors.append(f"{dev} : {exc}")
                    continue
                self._device = dev
                log.info("Connecté à %s (%s %s)", dev, self._identity.variant, self._identity.version)
                return self._status_locked()
            raise FcError("Aucune carte de vol MSP trouvée. " + " | ".join(errors))

    def _close(self) -> None:
        if self._serial is not None:
            try:
                self._serial.close()
            except COMM_ERRORS:
                log.debug("Fermeture du port ignorée", exc_info=True)
        self._serial = self._client = self._identity = self._device = None
        self._last_status = {"connected": False}

    def disconnect(self) -> dict:
        with self._indoor_guard:  # aucun démarrage ne peut s'intercaler pendant la déconnexion
            if self._indoor is not None and self._indoor.status().running:
                self._indoor.emergency_stop("Déconnexion demandée")  # libère le port après la rafale d'arrêt
                self._indoor.join(timeout=3)
            with self._lock:
                self._close()
                return self._last_status

    # --- état ----------------------------------------------------------------
    def _status_locked(self) -> dict:
        if self._client is None or self._identity is None:
            return {"connected": False}
        base = {"connected": True, "port": self._device, "identity": self._identity.to_dict(), "gps": None, "wp_info": None}
        try:
            if not self._identity.is_inav:
                # Betaflight & co : ni MSP_WP_GETINFO ni GPS forcément ; on vérifie juste la liaison.
                self._client.ping()
                self._last_status = base
                return base
            gps = self._client.gps()
            info = self._client.wp_info()
        except COMM_ERRORS as exc:
            self._close()
            raise FcError(f"Liaison perdue avec la carte de vol : {exc}") from exc
        self._last_status = {
            **base,
            "gps": {"fix_type": gps.fix_type, "fix_label": gps.fix_label, "num_sat": gps.num_sat,
                    "lat": gps.lat, "lon": gps.lon, "hdop": gps.hdop},
            "wp_info": {"max_waypoints": info.max_waypoints, "mission_valid": info.mission_valid,
                        "waypoint_count": info.waypoint_count},
        }
        return self._last_status

    def status(self) -> dict:
        """Non bloquant : si un envoi est en cours, renvoie le dernier état connu."""
        if not self._lock.acquire(timeout=FC_STATUS_LOCK_TIMEOUT_S):
            return {**self._last_status, "busy": True}
        try:
            return self._status_locked()
        finally:
            self._lock.release()

    # --- séquenceur intérieur (MSP_SET_RAW_RC) -------------------------------------
    def _exclusive(self, run) -> None:
        """Le port série reste à l'exécuteur pendant tout le vol."""
        with self._lock:
            run()

    def start_indoor(self, plan: Plan, cal: Calibration) -> dict:
        # Jamais de file d'attente : un 2e démarrage (double-clic…) est refusé immédiatement,
        # sinon il pourrait refaire décoller le drone juste après un arrêt d'urgence.
        if not self._indoor_guard.acquire(blocking=False):
            raise FcError("Un démarrage est déjà en cours.")
        try:
            if self._indoor is not None and self._indoor.status().running:
                raise FcError("Une séquence est déjà en cours.")
            if not self._lock.acquire(timeout=FC_STATUS_LOCK_TIMEOUT_S):
                raise FcError("Port série occupé : réessayez dans un instant.")
            try:
                if self._serial is None or self._identity is None:
                    raise FcError("Carte de vol non connectée.")
                probe = FlightModeProbe(MspTransport(self._serial, timeout_s=MSP_PREFLIGHT_TIMEOUT_S, retries=1))
                runner = IndoorRunner(self._serial, plan, cal, probe)
            finally:
                self._lock.release()
            self._indoor = runner
            runner.start(guard=self._exclusive)  # marqué « en cours » avant de rendre la main
            return runner.status().to_dict()
        finally:
            self._indoor_guard.release()

    def indoor_heartbeat(self) -> dict:
        if self._indoor is None:
            return {"running": False}
        self._indoor.heartbeat()
        return self._indoor.status().to_dict()

    def indoor_stop(self, reason: str = "Arrêt d'urgence (utilisateur)") -> dict:
        if self._indoor is None:
            return {"running": False}
        self._indoor.emergency_stop(reason)
        return self._indoor.status().to_dict()

    def indoor_status(self) -> dict:
        return self._indoor.status().to_dict() if self._indoor is not None else {"running": False}

    # --- mission ---------------------------------------------------------------
    def upload(
        self,
        items: Sequence[InavWaypoint],
        save: bool,
        verify: bool,
        fw_settings: FwLoiterSettings | None = None,
    ) -> UploadReport:
        self._refuse_during_indoor_flight("Envoi de mission")
        with self._lock:
            if self._client is None or self._identity is None:
                raise FcError("Carte de vol non connectée.")
            if not self._identity.is_inav:
                raise FcError(f"Firmware {self._identity.variant} détecté : l'envoi MSP nécessite iNav.")
            try:
                return self._client.upload(items, save=save, verify=verify, fw_settings=fw_settings)
            except COMM_ERRORS as exc:
                raise FcError(f"Échec de l'envoi : {exc}") from exc
