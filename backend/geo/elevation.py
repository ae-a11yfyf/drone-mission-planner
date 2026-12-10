"""
Altimétrie avec chaîne de repli : IGN Géoplateforme (RGE ALTI, France) → Open-Meteo → Open-Elevation.
Les résultats sont mis en cache (clé arrondie à ~1 m) pour garder l'interface fluide.
"""
from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from typing import Awaitable, Callable, Sequence

import httpx

from ..config import (
    APP_SLUG,
    APP_VERSION,
    ELEVATION_BATCH,
    ELEVATION_CACHE_MAX,
    ELEVATION_MIN_VALID_M,
    ELEVATION_TIMEOUT_S,
    IGN_ALTI_RESOURCE,
    IGN_ALTI_URL,
    OPEN_ELEVATION_URL,
    OPEN_METEO_URL,
)

MAX_CONCURRENT_REQUESTS = 2
RATE_LIMIT_STATUS = 429
RATE_LIMIT_BACKOFF_S = 0.6
from .geodesy import LatLonT

log = logging.getLogger(__name__)

Provider = Callable[[httpx.AsyncClient, list[LatLonT]], Awaitable[list[float | None]]]
CacheKey = tuple[float, float]


class ElevationError(RuntimeError):
    """Réponse altimétrique inexploitable."""


def _chunks(items: Sequence[LatLonT], size: int) -> list[list[LatLonT]]:
    return [list(items[i : i + size]) for i in range(0, len(items), size)]


def _clean(value: object) -> float | None:
    try:
        z = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return z if math.isfinite(z) and z > ELEVATION_MIN_VALID_M else None


def _expect_list(raw: object, expected: int, provider: str) -> list:
    if not isinstance(raw, list) or len(raw) != expected:
        raise ElevationError(f"{provider} : réponse inattendue")
    return raw


def parse_ign(data: dict, expected: int) -> list[float | None]:
    raw = _expect_list(data.get("elevations"), expected, "IGN")
    return [_clean(item.get("z") if isinstance(item, dict) else item) for item in raw]


async def _get_polite(client: httpx.AsyncClient, url: str, params: dict) -> httpx.Response:
    """GET avec une nouvelle tentative si le service limite le débit (HTTP 429)."""
    resp = await client.get(url, params=params)
    if resp.status_code == RATE_LIMIT_STATUS:
        await asyncio.sleep(RATE_LIMIT_BACKOFF_S)
        resp = await client.get(url, params=params)
    resp.raise_for_status()
    return resp


async def _gather_limited(coros) -> list:
    sem = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async def run(coro):
        async with sem:
            return await coro

    return await asyncio.gather(*(run(c) for c in coros))


async def fetch_ign(client: httpx.AsyncClient, points: list[LatLonT]) -> list[float | None]:
    async def one(chunk: list[LatLonT]) -> list[float | None]:
        params = {
            "lon": "|".join(f"{p[1]:.6f}" for p in chunk),
            "lat": "|".join(f"{p[0]:.6f}" for p in chunk),
            "resource": IGN_ALTI_RESOURCE,
            "delimiter": "|",
            "zonly": "true",
            "indent": "false",
            "measures": "false",
        }
        resp = await _get_polite(client, IGN_ALTI_URL, params)
        return parse_ign(resp.json(), len(chunk))

    results = await _gather_limited([one(c) for c in _chunks(points, ELEVATION_BATCH)])
    return [z for chunk in results for z in chunk]


async def fetch_open_meteo(client: httpx.AsyncClient, points: list[LatLonT]) -> list[float | None]:
    async def one(chunk: list[LatLonT]) -> list[float | None]:
        params = {
            "latitude": ",".join(f"{p[0]:.6f}" for p in chunk),
            "longitude": ",".join(f"{p[1]:.6f}" for p in chunk),
        }
        resp = await _get_polite(client, OPEN_METEO_URL, params)
        return [_clean(z) for z in _expect_list(resp.json().get("elevation"), len(chunk), "Open-Meteo")]

    results = await _gather_limited([one(c) for c in _chunks(points, ELEVATION_BATCH)])
    return [z for chunk in results for z in chunk]


async def fetch_open_elevation(client: httpx.AsyncClient, points: list[LatLonT]) -> list[float | None]:
    body = {"locations": [{"latitude": p[0], "longitude": p[1]} for p in points]}
    resp = await client.post(OPEN_ELEVATION_URL, json=body)
    resp.raise_for_status()
    raw = _expect_list(resp.json().get("results"), len(points), "Open-Elevation")
    return [_clean(r.get("elevation")) if isinstance(r, dict) else None for r in raw]


DEFAULT_PROVIDERS: tuple[tuple[str, Provider], ...] = (
    ("IGN", fetch_ign),
    ("Open-Meteo", fetch_open_meteo),
    ("Open-Elevation", fetch_open_elevation),
)


@dataclass(frozen=True)
class ElevationResult:
    values: tuple[float | None, ...]
    sources: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return all(v is not None for v in self.values)


class ElevationService:
    def __init__(
        self,
        providers: Sequence[tuple[str, Provider]] = DEFAULT_PROVIDERS,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = ELEVATION_TIMEOUT_S,
    ) -> None:
        self._providers = tuple(providers)
        self._transport = transport
        self._timeout = timeout_s
        self._cache: dict[CacheKey, float] = {}
        self._source_of: dict[CacheKey, str] = {}

    @staticmethod
    def _key(p: LatLonT) -> CacheKey:
        return (round(p[0], 5), round(p[1], 5))

    def _remember(self, found: dict[CacheKey, float], source: str) -> None:
        if len(self._cache) + len(found) > ELEVATION_CACHE_MAX:
            self._cache.clear()
            self._source_of.clear()
        self._cache.update(found)
        self._source_of.update({k: source for k in found})

    async def _fill(self, missing: list[CacheKey]) -> None:
        headers = {"User-Agent": f"{APP_SLUG}/{APP_VERSION}"}
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport, headers=headers) as client:
            remaining = missing
            for name, provider in self._providers:
                if not remaining:
                    return
                try:
                    values = await provider(client, remaining)
                except httpx.HTTPStatusError as exc:
                    log.warning("Altimétrie %s indisponible : HTTP %s", name, exc.response.status_code)
                    continue
                except (httpx.HTTPError, ElevationError, ValueError, KeyError, AttributeError) as exc:
                    log.warning("Altimétrie %s indisponible : %s", name, type(exc).__name__)
                    continue
                found = {k: v for k, v in zip(remaining, values) if v is not None}
                self._remember(found, name)
                remaining = [k for k in remaining if k not in found]

    async def lookup(self, points: Sequence[LatLonT]) -> ElevationResult:
        keys = [self._key(p) for p in points]
        missing = list(dict.fromkeys(k for k in keys if k not in self._cache))
        if missing:
            await self._fill(missing)
        sources = tuple(dict.fromkeys(self._source_of[k] for k in keys if k in self._source_of))
        return ElevationResult(values=tuple(self._cache.get(k) for k in keys), sources=sources)
