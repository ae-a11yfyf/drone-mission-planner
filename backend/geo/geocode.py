"""Recherche d'adresse / lieu via le service de géocodage de l'IGN Géoplateforme."""
from __future__ import annotations

import httpx

from ..config import APP_SLUG, APP_VERSION, ELEVATION_TIMEOUT_S, GEOCODE_LIMIT, IGN_GEOCODE_URL


class GeocodeError(RuntimeError):
    """Service de géocodage indisponible."""


def parse_features(data: dict) -> list[dict]:
    results = []
    for feat in data.get("features", []):
        coords = (feat.get("geometry") or {}).get("coordinates") or []
        label = (feat.get("properties") or {}).get("label")
        if len(coords) >= 2 and label:
            results.append({"label": str(label), "lat": float(coords[1]), "lon": float(coords[0])})
    return results


async def search(query: str, transport: httpx.AsyncBaseTransport | None = None) -> list[dict]:
    params = {"q": query, "limit": GEOCODE_LIMIT}
    headers = {"User-Agent": f"{APP_SLUG}/{APP_VERSION}"}
    try:
        async with httpx.AsyncClient(timeout=ELEVATION_TIMEOUT_S, transport=transport, headers=headers) as client:
            resp = await client.get(IGN_GEOCODE_URL, params=params)
            resp.raise_for_status()
            return parse_features(resp.json())
    except (httpx.HTTPError, ValueError) as exc:
        raise GeocodeError("Recherche d'adresse indisponible (connexion Internet ?)") from exc
