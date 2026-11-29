from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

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
from seed import seed_default_roles, seed_initial_admin
from tools.seed_dhikr import seed as seed_dhikr
from tools.seed_masnoon_duas import initialize, seed

logger = setup_logging()
log = logger


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed_initial_admin()
    seed_default_roles()

    try:
        from tools.seed_reciters import run as seed_reciters

        seed_reciters()
    except SystemExit as e:
        log.warning(f"[seed] reciters skipped: {e}")
    except Exception as e:  # noqa: BLE001
        log.warning(f"[seed] reciters failed: {e}")

    print("seeding masnoon dua")
    initialize()
    seed()

    print("seeding masnoon dhikr")
    seed_dhikr(apply=True)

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

    if ENV.BACKUP_AUTO_ENABLED:
        from tools import backup_scheduler

        backup_scheduler.start()
        log.info(
            f"[backup-scheduler] daily at "
            f"{ENV.BACKUP_AUTO_HOUR:02d}:{ENV.BACKUP_AUTO_MINUTE:02d} IST"
        )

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
    allow_methods=["*"],
    allow_headers=["*"],
)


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

from routes.support import router as support_router

app.include_router(support_router)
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


if ENV.is_debug():
    from routes.debug import router as debug_router

    app.include_router(debug_router)
    log.info("[/debug] dev-only introspection routes enabled")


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
