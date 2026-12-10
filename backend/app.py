"""
Fabrique de l'application FastAPI.

Sécurité du serveur local : il n'écoute que sur 127.0.0.1, vérifie l'en-tête Host
(anti DNS-rebinding) et exige un jeton de session sur /api/* (un site web ouvert
dans un navigateur ne peut donc pas piloter le port série).
"""
from __future__ import annotations

import logging
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import APP_NAME, APP_VERSION, PROFILES_FILE
from .fc.manager import FcError, FcManager
from .fc.msp import MspError
from .geo.elevation import ElevationService
from .geo.geocode import GeocodeError
from .geo.survey import SurveyError
from .mission.inav_mapper import MissionBuildError
from .profiles import ProfileError, ProfileStore
from .routes import fc, geo, indoor, mission, profiles

log = logging.getLogger(__name__)
TOKEN_HEADER = "x-app-token"


def resource_dir() -> Path:
    """Racine des ressources, compatible PyInstaller (sys._MEIPASS)."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"success": False, "error": message})


def _validation_message(exc: RequestValidationError) -> str:
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    return f"Donnée invalide ({where}) : {first.get('msg', 'format incorrect')}"


def _register_errors(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        return _error(422, _validation_message(exc))

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException) -> JSONResponse:
        return _error(exc.status_code, str(exc.detail))

    for exc_type, status in ((SurveyError, 400), (MissionBuildError, 400), (ProfileError, 400), (ValueError, 400),
                             (FcError, 409), (MspError, 502), (GeocodeError, 502)):
        app.add_exception_handler(exc_type, lambda _r, e, s=status: _error(s, str(e)))

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        log.exception("Erreur inattendue", exc_info=exc)
        return _error(500, "Erreur interne inattendue (voir le journal).")


def _register_guard(app: FastAPI, token: str | None, allowed_hosts: set[str] | None) -> None:
    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        if allowed_hosts is not None and host not in allowed_hosts:
            return _error(403, "Hôte non autorisé")
        if token and request.url.path.startswith("/api/"):
            if not secrets.compare_digest(request.headers.get(TOKEN_HEADER, ""), token):
                return _error(403, "Jeton de session invalide")
        return await call_next(request)


def create_app(
    token: str | None = None,
    allowed_hosts: set[str] | None = None,
    elevation: ElevationService | None = None,
    fc_manager: FcManager | None = None,
    profile_store: ProfileStore | None = None,
    serve_frontend: bool = True,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app_: FastAPI):
        yield
        # Fermeture (fenêtre fermée, Ctrl+C) : arrête un vol en cours (rafale gaz coupés + disarm)
        # avant que le thread d'exécution, démon, ne soit tué avec le processus.
        app_.state.fc.disconnect()

    app = FastAPI(title=APP_NAME, version=APP_VERSION, docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.elevation = elevation or ElevationService()
    app.state.fc = fc_manager or FcManager()
    app.state.profiles = profile_store or ProfileStore(PROFILES_FILE)

    _register_errors(app)
    _register_guard(app, token, allowed_hosts)

    @app.get("/api/health")
    def health() -> dict:
        return {"success": True, "data": {"name": APP_NAME, "version": APP_VERSION}}

    app.include_router(geo.router)
    app.include_router(mission.router)
    app.include_router(fc.router)
    app.include_router(profiles.router)
    app.include_router(indoor.router)

    frontend = resource_dir() / "frontend"
    if serve_frontend and frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app
