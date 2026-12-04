from __future__ import annotations
import os

import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from middleware.http_debug import HTTPDebugMiddleware

from config import ENV
from logging_config import setup_logging
from routes import (
    admin_backup_router,
    admin_devices_router,
    admin_dhikr_router,
    admin_invitations_router,
    administrator_router,
    auth_router,
    c_dhikr_router,
    dhikr_router,
    dua_router,
    hijri_router,
    location_router,
    masnoon_dua_router,
    me_router,
    mosque_router,
    panel_config_router,
    prayer_time_router,
    reciter_router,
    role_router,
    search_router,
    setting_router,
    sync_router,
    wallpaper_router,
)
from routes.admin_audit import router as admin_audit_router
from routes.admin_devices import compat as admin_devices_compat_router
from routes.admin_maintenance import router as admin_maintenance_router, seed_router as admin_seed_router
from routes.admin_mysql import router as admin_mysql_router
from routes.device_auth import router as device_auth_router
from services import audit as audit_service, netutil
from services.errors import ApiError

logger = setup_logging()
log = logger


@asynccontextmanager
async def lifespan(app: FastAPI):
    problems = ENV.validate()
    if problems:
        for p in problems:
            log.error("[config] %s", p)
        raise RuntimeError("Refusing to start with unsafe configuration: " + "; ".join(problems))

    # Tables + idempotent bootstrap. Only MISSING rows are inserted: admin-edited content is never
    # overwritten (use `python seed.py --overwrite` or Maintenance -> reset & reseed for that).
    try:
        from services import seeding

        keys = ["roles", "admin", "settings"]
        if ENV.AUTO_SEED_CONTENT_ON_STARTUP:
            keys = None
        rep = seeding.run_seed(keys)
        if rep.get("generated_admin_password"):
            log.warning("[seed] bootstrap administrator created; password printed once below")
            print("\n  Bootstrap admin password (shown once): %s\n" % rep["generated_admin_password"])
        if not rep["ok"]:
            log.error("[seed] some datasets failed: %s", [d for d in rep["datasets"] if d["failed"]])
    except Exception:  # noqa: BLE001
        log.exception("[seed] bootstrap seeding failed")
    try:
        from database import db as _db

        audit_service.install_append_only_triggers(_db.engine)
    except Exception:  # noqa: BLE001
        log.exception("[audit] could not install append-only triggers")

    try:
        from tools.ayah_sync_runner import recover_orphans

        n = recover_orphans()
        if n:
            log.warning(f"[sync] marked {n} orphaned job(s) as interrupted")
    except Exception as e:  # noqa: BLE001
        log.warning(f"[sync] orphan recovery failed: {e}")

    if ENV.CHAND_SCHEDULER_ENABLED:
        from tools import chand

        chand.start()
        log.info("[chand] scheduler started")

    if ENV.SYNC_QURAN_ON_STARTUP:
        from tools.sync_quran import run_all as quran_sync

        threading.Thread(
            target=quran_sync,
            name="quran-sync",
            daemon=True,
        ).start()

    if ENV.is_debug():
        log.info(f"STARTUP: env={ENV.APP_ENV} debug={ENV.APP_DEBUG}")
        log.info(f"  docs={ENV.show_docs()} sql_echo={ENV.SQL_ECHO}")

    yield


_fastapi_kwargs: dict = {
    "title": ENV.APP_NAME,
    "version": ENV.APP_VERSION,
    "lifespan": lifespan,
    "debug": ENV.is_debug(),
}

if ENV.show_docs():
    _fastapi_kwargs.update(
        {
            "docs_url": "/docs",
            "redoc_url": "/redoc",
            "openapi_url": "/openapi.json",
            "swagger_ui_oauth2_redirect_url": "/docs/oauth2-redirect",
        }
    )
else:
    _fastapi_kwargs.update(
        {
            "docs_url": None,
            "redoc_url": None,
            "openapi_url": None,
        }
    )

app = FastAPI(**_fastapi_kwargs)


app.add_middleware(
    CORSMiddleware,
    allow_origins=ENV.CORS_ORIGINS,
    allow_credentials=ENV.CORS_ALLOW_CREDENTIALS,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Request-ID", "X-App-Check"],
    expose_headers=["X-Request-ID", "Content-Disposition"],
)
app.add_middleware(
    HTTPDebugMiddleware,
    enabled=True,
    max_body_size=65536,
)

class _RequestContext(BaseHTTPMiddleware):
    """Request id + trusted-proxy-aware client IP/UA, available to audit logging via contextvars."""

    async def dispatch(self, request: Request, call_next):
        rid = netutil.new_request_id()
        t1 = netutil.request_id_var.set(rid)
        t2 = netutil.client_ip_var.set(netutil.client_ip(request))
        t3 = netutil.user_agent_var.set((request.headers.get("user-agent") or "")[:400])
        request.state.request_id = rid
        try:
            response = await call_next(request)
        finally:
            netutil.request_id_var.reset(t1)
            netutil.client_ip_var.reset(t2)
            netutil.user_agent_var.reset(t3)
        response.headers["X-Request-ID"] = rid
        return response


@app.exception_handler(ApiError)
async def _api_error(request: Request, exc: ApiError):
    body = exc.body()
    body.setdefault("error", {})["request_id"] = getattr(request.state, "request_id", None)
    return JSONResponse(body, status_code=exc.status_code, headers=exc.headers or None)


class _DocsGuard(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if ENV.is_production() and request.url.path in {
            "/docs",
            "/redoc",
            "/openapi.json",
            "/docs/oauth2-redirect",
        }:
            return JSONResponse(
                {"detail": "Not Found"},
                status_code=404,
            )

        return await call_next(request)


app.add_middleware(_DocsGuard)


class _SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        if ENV.is_production():
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
            response.headers.setdefault(
                "X-Content-Type-Options",
                "nosniff",
            )
            response.headers.setdefault(
                "X-Frame-Options",
                "DENY",
            )
            response.headers.setdefault(
                "Referrer-Policy",
                "strict-origin-when-cross-origin",
            )
            response.headers.setdefault(
                "Permissions-Policy",
                "geolocation=self, microphone=(), camera=()",
            )
        else:
            response.headers["X-Env"] = ENV.APP_ENV

        return response


app.add_middleware(_SecurityHeaders)


class _ErrorShield(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        try:
            return await call_next(request)
        except Exception:
            if ENV.is_debug():
                raise

            log.exception(
                "unhandled exception: %s %s",
                request.method,
                request.url.path,
            )

            return JSONResponse(
                {"detail": "Internal server error"},
                status_code=500,
            )


app.add_middleware(_ErrorShield)
app.add_middleware(_RequestContext)

from routes.support import router as support_router

app.include_router(support_router)
from routes.support_cleanup import router as support_cleanup_router

app.include_router(support_cleanup_router)
app.include_router(panel_config_router)
app.include_router(auth_router)
app.include_router(me_router)
app.include_router(dua_router)
app.include_router(masnoon_dua_router)
app.include_router(dhikr_router)
app.include_router(wallpaper_router)
app.include_router(reciter_router)
app.include_router(administrator_router)
app.include_router(setting_router)
app.include_router(prayer_time_router)
app.include_router(hijri_router)
app.include_router(admin_backup_router)
app.include_router(role_router)
app.include_router(search_router)
app.include_router(sync_router)
app.include_router(mosque_router)
app.include_router(admin_devices_router)
app.include_router(c_dhikr_router)
app.include_router(admin_dhikr_router)
app.include_router(location_router)
app.include_router(admin_invitations_router)
app.include_router(device_auth_router)
app.include_router(admin_devices_compat_router)
app.include_router(admin_audit_router)
app.include_router(admin_mysql_router)
app.include_router(admin_maintenance_router)
app.include_router(admin_seed_router)


class _PanelStatic(StaticFiles):
    """Serve panel files; unknown extension-less paths (/panel/support/issue/1) get index.html."""

    async def get_response(self, path, scope):
        try:
            resp = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404:
                raise
            resp = None
        if (resp is None or resp.status_code == 404) and "." not in Path(path).name:
            return await super().get_response("index.html", scope)
        if resp is None:
            raise StarletteHTTPException(status_code=404)
        return resp


_FRONTEND = Path(__file__).resolve().parent / "panel"

if _FRONTEND.is_dir():
    app.mount(
        "/panel",
        _PanelStatic(directory=str(_FRONTEND), html=True),
        name="panel",
    )

    @app.get("/", include_in_schema=False)
    def _root():
        return RedirectResponse("/panel/index.html")


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "env": ENV.APP_ENV,
        "version": ENV.APP_VERSION,
        "docs": ENV.show_docs(),
        "debug": ENV.is_debug(),
    }
