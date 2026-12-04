"""Approximate, IP-derived location. NOT GPS: city-level at best, often wrong for mobile/VPN."""

from __future__ import annotations

import ipaddress
import logging

from config import ENV

log = logging.getLogger(__name__)
_reader = None
_tried = False


def lookup(ip: str | None) -> dict[str, str | None]:
    global _reader, _tried
    empty = {"country": None, "region": None, "city": None}
    if not ip or not ENV.GEOIP_DB_PATH:
        return empty
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return empty
    if addr.is_private or addr.is_loopback or addr.is_reserved or addr.is_link_local:
        return empty
    if _reader is None and not _tried:
        _tried = True
        try:
            import geoip2.database  # optional dependency

            _reader = geoip2.database.Reader(ENV.GEOIP_DB_PATH)
        except Exception:  # noqa: BLE001
            log.warning("GeoIP database unavailable; approximate location disabled")
    if _reader is None:
        return empty
    try:
        r = _reader.city(ip)
        return {
            "country": r.country.name,
            "region": r.subdivisions.most_specific.name if r.subdivisions else None,
            "city": r.city.name,
        }
    except Exception:  # noqa: BLE001 - address not in DB
        return empty
