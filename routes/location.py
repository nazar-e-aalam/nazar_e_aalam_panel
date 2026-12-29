from __future__ import annotations

import ipaddress
import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any

import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from cache import rate_limiter
from config import ENV
from database import db
from database.models import LocationCache, User
from dependencies.auth import get_current_user

router = APIRouter(prefix="/location", tags=["location"])
log = logging.getLogger(__name__)

_CACHE_TTL = timedelta(days=7)

# Nominatim requires a User-Agent that identifies the app.
_HEADERS = {"User-Agent": "NazarEAalam/1.0 (+https://nazareaalam.dpdns.org)"}
_IP_CACHE_SECONDS = 24 * 3600
_ip_cache: dict[str, tuple[float, dict[str, Any]]] = {}  # saves the ipwho.is daily quota
_nominatim_lock = threading.Lock()
_nominatim_last = 0.0


def _round_grid(lat: float, lon: float, decimals: int = 3) -> tuple[float, float]:
    """3 decimals ≈ 100 m grid — good enough for city-level reverse geocoding."""
    return round(lat, decimals), round(lon, decimals)


def _client_ip(request: Request) -> str | None:
    # Uvicorn (--proxy-headers) sets this from our own Nginx. Never read X-Forwarded-For: visitors can forge it.
    return request.client.host if request.client else None


def _is_public_ip(ip: str | None) -> bool:
    try:
        return ipaddress.ip_address(ip or "").is_global
    except ValueError:
        return False


def _get_json(url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        r = requests.get(url, params=params, headers=_HEADERS, timeout=10)
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError) as exc:
        log.warning("location lookup failed: %s", exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Location service unavailable.") from None


def _fetch_reverse_geocode(lat: float, lon: float) -> dict[str, Any]:
    """Coordinates -> place, from OpenStreetMap Nominatim (at most 1 request per second)."""
    global _nominatim_last
    # Do not queue requests: if one is running or was made less than a second ago, ask the caller to retry.
    if not _nominatim_lock.acquire(blocking=False):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Location service is busy, try again.")
    try:
        if time.monotonic() - _nominatim_last < 1.0:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Location service is busy, try again.")
        _nominatim_last = time.monotonic()
        d = _get_json(
            "https://nominatim.openstreetmap.org/reverse",
            {"format": "jsonv2", "lat": lat, "lon": lon, "zoom": 14, "accept-language": "en"},
        )
    finally:
        _nominatim_lock.release()

    a = d.get("address") or {}
    return {
        "city": a.get("city") or a.get("town") or a.get("village") or a.get("county"),
        "state": a.get("state"),
        "country": a.get("country"),
        "country_code": (a.get("country_code") or "").upper() or None,
        "postcode": a.get("postcode"),
        "formatted_address": d.get("display_name"),
        "source": "nominatim",
    }


def _fetch_ip_location(ip: str) -> dict[str, Any]:
    """IP address -> approximate place, from ipwho.is."""
    hit = _ip_cache.get(ip)
    if hit and time.monotonic() - hit[0] < _IP_CACHE_SECONDS:
        return hit[1]

    d = _get_json(f"https://ipwho.is/{ip}")
    if not d.get("success"):
        log.warning("ipwho.is refused the lookup: %s", d.get("message"))
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Location service unavailable.")

    data = {
        "city": d.get("city"),
        "state": d.get("region"),
        "country": d.get("country"),
        "country_code": d.get("country_code"),
        "postcode": d.get("postal"),
        'lat': d.get('latitude'),
        'lon': d.get('longitude'),
        "formatted_address": None,
        "source": "ip",
    }
    if len(_ip_cache) >= 5000:
        _ip_cache.clear()
    _ip_cache[ip] = (time.monotonic(), data)
    return data


@router.get("/get")
def get_location(
    lat: float | None = Query(None, ge=-90, le=90),
    lon: float | None = Query(None, ge=-180, le=180),
    request: Request = None,
    session: Session = Depends(db.get_db),
):
    """
    Return the resolved location for the given coordinates (or IP fallback).

    Resolution order:
      1. If lat/lon given → check LocationCache (grid-rounded) → return if fresh.
      2. Otherwise → call Nominatim reverse-geocode → cache → return.
      3. If neither lat/lon nor IP available → 400.
    """
    if ENV.RATE_LIMIT_ENABLED:
        allowed, _ = rate_limiter.hit(
            f"location:{_client_ip(request) or 'unknown'}",
            limit=30,
            window=60,
        )
        if not allowed:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS, "Too many location lookups."
            )

    if lat is not None and lon is not None:
        grid_lat, grid_lon = _round_grid(lat, lon)
        cutoff = datetime.utcnow() - _CACHE_TTL

        cached = (
            session.query(LocationCache)
            .filter(
                LocationCache.lat_grid == grid_lat,
                LocationCache.lon_grid == grid_lon,
                LocationCache.last_fetched_at >= cutoff,
            )
            .first()
        )
        if cached:
            return {
                "lat": lat,
                "lon": lon,
                "city": cached.city,
                "state": cached.state,
                "country": cached.country,
                "country_code": cached.country_code,
                "postcode": cached.postcode,
                "timezone": cached.timezone,
                "formatted_address": cached.formatted_address,
                "source": cached.source,
                "cached": True,
            }

        data = _fetch_reverse_geocode(lat, lon)
        row = LocationCache(
            lat_grid=grid_lat,
            lon_grid=grid_lon,
            city=data["city"],
            state=data["state"],
            country=data["country"],
            country_code=data["country_code"],
            postcode=data["postcode"],
            timezone=None,
            formatted_address=data["formatted_address"],
            source=data["source"],
            last_fetched_at=datetime.utcnow(),
        )
        session.add(row)
        session.commit()

        return {
            "lat": lat,
            "lon": lon,
            **{
                k: data[k]
                for k in (
                    "city",
                    "state",
                    "country",
                    "country_code",
                    "postcode",
                    "formatted_address",
                    "source",
                )
            },
            "cached": False,
        }

    ip = _client_ip(request)
    if _is_public_ip(ip):
        data = _fetch_ip_location(ip)
        return {
            "lat": None,
            "lon": None,
            **data,
            "cached": False,
        }

    raise HTTPException(
        status.HTTP_400_BAD_REQUEST,
        "Provide lat/lon, or ensure your IP is visible to the server.",
    )