"""
Exécution temps réel d'un plan : diffusion de MSP_SET_RAW_RC à cadence fixe.

Sécurités :
- pré-vol : ARM et ANGLE doivent être configurés (MSP_BOXIDS), puis la FC doit être réellement
  armée en mode ANGLE (MSP_STATUS) juste avant le premier segment avec des gaz, sinon arrêt ;
- homme mort : sans signal de l'interface pendant `heartbeat_timeout_s`, arrêt d'urgence ;
- arrêt d'urgence (barre Espace) : rafale de trames gaz 1000 µs + désarmement ;
- erreur série : tentative d'arrêt d'urgence puis fin ;
- en fin de plan : rafale de trames désarmées.
Si plus aucune trame n'arrive, le failsafe RX du firmware prend le relais.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol

import serial

from ..fc.transport import SerialLike
from .fcstate import PreflightError
from .kinematics import RC_MIN, Plan
from .models import Calibration
from .rc import failsafe_command, raw_rc_frame

log = logging.getLogger(__name__)
HEARTBEAT_TIMEOUT_S = 1.5
STOP_BURST_FRAMES = 15


@dataclass(frozen=True)
class RunStatus:
    running: bool
    t: float
    total_s: float
    segment: int | None
    label: str
    completed: bool
    stopped_reason: str | None
    rc: dict | None

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class Preflight(Protocol):
    def load(self) -> None: ...
    def verify_ready(self) -> str | None: ...


class IndoorRunner:
    def __init__(
        self,
        port: SerialLike,
        plan: Plan,
        cal: Calibration,
        preflight: Preflight,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        heartbeat_timeout_s: float = HEARTBEAT_TIMEOUT_S,
    ) -> None:
        if not plan.flyable:
            raise ValueError("Plan non exécutable : " + " ; ".join(plan.errors))
        self._port, self._plan, self._cal = port, plan, cal
        self._preflight = preflight
        # 1er segment avec des gaz : la FC doit être armée en ANGLE avant de l'envoyer.
        self._lift_index = next((i for i, s in enumerate(plan.segments) if s.rc.throttle > RC_MIN), None)
        self._verified = False
        self._clock, self._sleep = clock, sleep
        self._timeout = heartbeat_timeout_s
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._reason: str | None = None
        self._last_beat = clock()
        self._t = 0.0
        self._segment: int | None = None
        self._running = False
        self._completed = False
        self._thread: threading.Thread | None = None

    # --- commandes -------------------------------------------------------------
    def start(self, guard: Callable[[Callable[[], None]], None] | None = None) -> None:
        """Lance la boucle dans un thread ; `guard` peut l'envelopper (ex. verrou exclusif du port)."""
        self._running = True
        target = (lambda: guard(self.run)) if guard else self.run
        self._thread = threading.Thread(target=target, name="indoor-runner", daemon=True)
        self._thread.start()

    def heartbeat(self) -> None:
        with self._lock:
            self._last_beat = self._clock()

    def emergency_stop(self, reason: str = "Arrêt d'urgence") -> None:
        with self._lock:
            self._reason = self._reason or reason
        self._stop.set()

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def status(self) -> RunStatus:
        seg = self._plan.segments[self._segment] if self._segment is not None else None
        return RunStatus(self._running, round(self._t, 3), round(self._plan.total_s, 3), self._segment,
                         seg.label if seg else "", self._completed, self._reason, seg.rc.__dict__ if seg else None)

    # --- boucle -------------------------------------------------------------------
    def _send(self, frame: bytes) -> None:
        self._port.write(frame)
        self._port.reset_input_buffer()  # les accusés de réception ne sont pas lus

    def _burst_stop(self) -> None:
        frame = raw_rc_frame(failsafe_command(), self._cal)
        period = 1.0 / self._cal.rate_hz
        for _ in range(STOP_BURST_FRAMES):
            try:
                self._send(frame)
            except (serial.SerialException, OSError):
                log.exception("Trame d'arrêt non envoyée")
                return
            self._sleep(period)

    def _tick(self, start: float) -> bool:
        """Envoie la trame de l'instant courant ; False quand il faut s'arrêter."""
        now = self._clock()
        with self._lock:
            silent = now - self._last_beat > self._timeout
        if silent:
            self.emergency_stop("Perte de liaison avec l'interface (homme mort)")
            return False
        self._t = now - start
        seg = self._plan.segment_at(self._t)
        if seg is None:
            self._completed = True
            return False
        index = self._plan.segments.index(seg)
        if index == self._lift_index and not self._verified:
            problem = self._preflight.verify_ready()
            if problem:
                self.emergency_stop(problem)
                return False
            self._verified = True
        self._segment = index
        self._send(raw_rc_frame(seg.rc, self._cal))
        return True

    def run(self) -> None:
        self._running = True
        period = 1.0 / self._cal.rate_hz
        try:
            if self._stop.is_set():  # arrêt demandé avant même le début (déconnexion…)
                return
            self._preflight.load()
            start = self._clock()
            with self._lock:
                self._last_beat = start
            while not self._stop.is_set() and self._tick(start):
                self._sleep(period)
        except PreflightError as exc:
            self.emergency_stop(str(exc))
        except (serial.SerialException, OSError) as exc:
            self.emergency_stop(f"Erreur de liaison série : {exc}")
        finally:
            self._burst_stop()
            self._running = False
