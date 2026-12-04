import json
import logging
import time
import uuid

from starlette.types import ASGIApp, Scope, Receive, Send, Message


logger = logging.getLogger("uvicorn.error")

SENSITIVE_FIELDS = {
    "authorization",
    "cookie",
    "set-cookie",
    "password",
    "access_token",
    "refresh_token",
    "device_token",
    "token",
    "secret",
    "api_key",
    "x-api-key",
    "x-firebase-appcheck",
    "app_check_token",
    "appcheck_token",
    "otp",
    "client_secret",
    "private_key",
    "id_token",
}


def redact(value):
    if isinstance(value, dict):
        return {
            key: (
                "[REDACTED]"
                if key.lower() in SENSITIVE_FIELDS
                else redact(item)
            )
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [redact(item) for item in value]

    return value


def decode_headers(headers):
    return redact({
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in headers
    })


def decode_body(body, headers, truncated):
    if truncated:
        return "[BODY EXCEEDS LOGGING LIMIT]"

    if not body:
        return None

    content_type = headers.get("content-type", "").lower()

    if "json" in content_type:
        try:
            return redact(json.loads(body))
        except (ValueError, UnicodeError):
            return "[INVALID JSON BODY]"

    return f"[NON-JSON BODY: {len(body)} bytes]"


class HTTPDebugMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        enabled: bool = False,
        max_body_size: int = 65536,
    ):
        self.app = app
        self.enabled = enabled
        self.max_body_size = max_body_size

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ):
        if scope["type"] != "http" or not self.enabled:
            await self.app(scope, receive, send)
            return

        request_id = uuid.uuid4().hex[:12]
        started_at = time.perf_counter()

        request_body = bytearray()
        response_body = bytearray()

        request_size = 0
        response_size = 0

        status_code = None
        response_headers = {}

        request_headers = decode_headers(
            scope.get("headers", [])
        )

        async def receive_wrapper() -> Message:
            nonlocal request_size

            message = await receive()

            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                request_size += len(chunk)

                remaining = max(
                    0, self.max_body_size - len(request_body)
                )
                request_body.extend(chunk[:remaining])

            return message

        async def send_wrapper(message: Message):
            nonlocal status_code
            nonlocal response_headers
            nonlocal response_size

            if message["type"] == "http.response.start":
                status_code = message["status"]
                response_headers = decode_headers(
                    message.get("headers", [])
                )

            elif message["type"] == "http.response.body":
                chunk = message.get("body", b"")
                response_size += len(chunk)

                remaining = max(
                    0, self.max_body_size - len(response_body)
                )
                response_body.extend(chunk[:remaining])

            await send(message)

        try:
            await self.app(
                scope,
                receive_wrapper,
                send_wrapper,
            )

        except Exception:
            logger.exception(
                "[HTTP:%s] Unhandled exception",
                request_id,
            )
            raise

        finally:
            try:
                from urllib.parse import parse_qs

                duration_ms = round(
                    (time.perf_counter() - started_at) * 1000,
                    2,
                )

                query = parse_qs(
                    scope.get("query_string", b"").decode(
                        "utf-8", errors="replace"
                    ),
                    keep_blank_values=True,
                )

                data = {
                    "request_id": request_id,
                    "duration_ms": duration_ms,
                    "request": {
                        "method": scope.get("method"),
                        "path": scope.get("path"),
                        "client": scope.get("client"),
                        "query": redact(query),
                        "headers": request_headers,
                        "size_bytes": request_size,
                        "body": decode_body(
                            request_body,
                            request_headers,
                            request_size > self.max_body_size,
                        ),
                    },
                    "response": {
                        "status": status_code,
                        "headers": response_headers,
                        "size_bytes": response_size,
                        "body": decode_body(
                            response_body,
                            response_headers,
                            response_size > self.max_body_size,
                        ),
                    },
                }

                log_level = (
                    logging.WARNING
                    if status_code is None or status_code >= 400
                    else logging.INFO
                )

                logger.log(
                    log_level,
                    "\n========== HTTP DEBUG ==========\n"
                    "%s\n"
                    "================================",
                    json.dumps(
                        data,
                        indent=2,
                        ensure_ascii=False,
                        default=str,
                    ),
                )

            except Exception:
                logger.exception(
                    "[HTTP:%s] Debug logging failed",
                    request_id,
                )