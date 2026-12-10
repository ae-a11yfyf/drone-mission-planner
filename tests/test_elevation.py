import asyncio

import httpx
import pytest

from backend.geo import geocode
from backend.geo.elevation import (
    DEFAULT_PROVIDERS,
    ElevationError,
    ElevationService,
    parse_ign,
)
from tests.conftest import const_provider


def run(coro):
    return asyncio.run(coro)


def test_parse_ign_zonly_and_objects_and_nodata():
    assert parse_ign({"elevations": [120.5, -99999]}, 2) == [120.5, None]
    assert parse_ign({"elevations": [{"z": 10}, {"z": "x"}]}, 2) == [10.0, None]
    with pytest.raises(ElevationError):
        parse_ign({"elevations": [1]}, 2)


def _transport():
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if "geopf" in host:
            lats = request.url.params["lat"].split("|")
            # IGN : hors France pour la 2e moitié
            return httpx.Response(200, json={"elevations": [250.0 if float(l) < 47 else -99999 for l in lats]})
        if "open-meteo" in host:
            n = len(request.url.params["latitude"].split(","))
            return httpx.Response(200, json={"elevation": [12.0] * n})
        return httpx.Response(500)
    return httpx.MockTransport(handler)


def test_provider_chain_fallback_and_cache():
    svc = ElevationService(providers=DEFAULT_PROVIDERS, transport=_transport())
    res = run(svc.lookup([(45.0, 5.0), (48.0, 5.0)]))
    assert res.values == (250.0, 12.0)
    assert res.sources == ("IGN", "Open-Meteo")
    assert res.complete
    # 2e appel : servi par le cache (transport en erreur => inchangé)
    svc._transport = httpx.MockTransport(lambda r: httpx.Response(500))
    assert run(svc.lookup([(45.0, 5.0)])).values == (250.0,)


def test_all_providers_failing_returns_none():
    svc = ElevationService(providers=DEFAULT_PROVIDERS, transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    res = run(svc.lookup([(45.0, 5.0)]))
    assert res.values == (None,)
    assert not res.complete


def test_open_elevation_provider():
    def handler(request):
        return httpx.Response(200, json={"results": [{"elevation": 33}]})
    svc = ElevationService(providers=[DEFAULT_PROVIDERS[2]], transport=httpx.MockTransport(handler))
    assert run(svc.lookup([(10.0, 10.0)])).values == (33.0,)


def test_rate_limited_request_is_retried_once(monkeypatch):
    import backend.geo.elevation as elev
    monkeypatch.setattr(elev, "RATE_LIMIT_BACKOFF_S", 0)
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429)
        return httpx.Response(200, json={"elevations": [321.0]})

    svc = ElevationService(providers=[DEFAULT_PROVIDERS[0]], transport=httpx.MockTransport(handler))
    assert run(svc.lookup([(45.0, 5.0)])).values == (321.0,)
    assert calls["n"] == 2


def test_custom_provider():
    svc = ElevationService(providers=[("C", const_provider(7.0))])
    assert run(svc.lookup([(1, 1), (1, 1)])).values == (7.0, 7.0)


def test_geocode_parse_and_errors():
    data = {"features": [
        {"geometry": {"coordinates": [2.35, 48.85]}, "properties": {"label": "Paris"}},
        {"geometry": {"coordinates": []}, "properties": {"label": "Bad"}},
    ]}
    ok = httpx.MockTransport(lambda r: httpx.Response(200, json=data))
    assert run(geocode.search("paris", transport=ok)) == [{"label": "Paris", "lat": 48.85, "lon": 2.35}]
    ko = httpx.MockTransport(lambda r: httpx.Response(500))
    with pytest.raises(geocode.GeocodeError):
        run(geocode.search("paris", transport=ko))
