"""Échange requête/réponse MSP sur un port série (ou tout objet compatible pyserial)."""
from __future__ import annotations

import time
from typing import Callable, Protocol

from ..config import MSP_RETRIES, MSP_TIMEOUT_S
from .msp import MspCommand, MspError, MspParser, MspTimeout, encode


class SerialLike(Protocol):
    in_waiting: int

    def write(self, data: bytes) -> int | None: ...
    def read(self, size: int = 1) -> bytes: ...
    def reset_input_buffer(self) -> None: ...
    def close(self) -> None: ...


def _command_name(command: int) -> str:
    try:
        return f"MSP_{MspCommand(command).name}"
    except ValueError:
        return f"MSP #{command}"


class MspTransport:
    def __init__(
        self,
        port: SerialLike,
        timeout_s: float = MSP_TIMEOUT_S,
        retries: int = MSP_RETRIES,
        clock: Callable[[], float] = time.monotonic,
        prefer_v1: bool = True,
    ) -> None:
        self._prefer_v1 = prefer_v1
        self._port = port
        self._timeout = timeout_s
        self._retries = max(1, retries)
        self._clock = clock

    @property
    def port(self) -> SerialLike:
        return self._port

    def _await_reply(self, command: int, timeout_s: float) -> bytes | None:
        parser = MspParser()
        deadline = self._clock() + timeout_s
        while self._clock() < deadline:
            chunk = self._port.read(max(1, self._port.in_waiting))
            if not chunk:
                continue
            for frame in parser.feed(chunk):
                if frame.command != command or frame.is_request:
                    continue
                if frame.is_error:
                    raise MspError(f"La carte de vol a refusé {_command_name(command)}")
                return frame.payload
        return None

    def request(
        self,
        command: int,
        payload: bytes = b"",
        timeout_s: float | None = None,
        retries: int | None = None,
    ) -> bytes:
        """Envoie une commande et attend sa réponse. `retries=1` pour les commandes non idempotentes."""
        timeout = self._timeout if timeout_s is None else timeout_s
        attempts = self._retries if retries is None else max(1, retries)
        for _ in range(attempts):
            self._port.reset_input_buffer()
            self._port.write(encode(command, payload, self._prefer_v1))
            reply = self._await_reply(command, timeout)
            if reply is not None:
                return reply
        raise MspTimeout(f"Pas de réponse à {_command_name(command)} (câble USB, port, firmware ?)")
