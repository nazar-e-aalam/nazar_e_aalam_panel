"""Request context (request id / client IP) with proxy-header trust limited to configured proxies."""

from __future__ import annotations

import contextvars
import ipaddress
import uuid
from typing import Any

from config import ENV

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
client_ip_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("client_ip", default=None)
user_agent_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("user_agent", default=None)


def new_request_id() -> str:
    return uuid.uuid4().hex[:16]


def _networks() -> list[Any]:
    out = []
    for item in ENV.TRUSTED_PROXIES:
        try:
            out.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            continue
    return out


def _is_trusted(addr: str, nets: list[Any]) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return any(ip in n for n in nets)


def resolve_client_ip(peer: str | None, xff: str | None) -> str:
    """X-Forwarded-For is honoured only when the direct peer is a trusted proxy. The chain is
    walked from the right: the first address that is not itself a trusted proxy is the client."""
    peer = peer or "unknown"
    nets = _networks()
    if not xff or not _is_trusted(peer, nets):
        return peer
    hops = [h.strip() for h in xff.split(",") if h.strip()]
    for hop in reversed(hops):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return peer
        if not _is_trusted(hop, nets):
            return hop
    return hops[0] if hops else peer


def client_ip(request) -> str:
    return resolve_client_ip(request.client.host if request.client else None,
                             request.headers.get("x-forwarded-for"))
