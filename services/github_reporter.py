from __future__ import annotations

import os
import re
import time
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import quote

import jwt
import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

try:
    from cache import cache as _app_cache
except ImportError:  # pragma: no cover - standalone unit test fallback
    _app_cache = None


class ReporterError(Exception):
    """Domain error for GitHub integration failures."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        github_message: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.github_message = github_message


LABEL_META: dict[str, tuple[str, str]] = {
    "user-report": ("0075ca", "Submitted privately via mobile app support"),
    "crash-report": ("d73a4a", "Application crash group or stability defect"),
    "critical": ("b60205", "Urgent severity requiring immediate investigation"),
    "high-priority": ("d93f0b", "High-priority defect or user impact"),
    "bug": ("d73a4a", "Unexpected behavior or defect"),
    "enhancement": ("a2eeef", "New feature request or improvement"),
    "content-correction": ("7057ff", "Islamic text, translation, or data correction"),
    "other": ("cfd3d7", "General inquiry or uncategorized feedback"),
    "automated": ("ededed", "Generated or synced automatically by Nazar backend"),
    "needs-information": (
        "d4c5f9",
        "Awaiting reproduction steps or user clarification",
    ),
    "confirmed": ("0e8a16", "Reproduced and verified by engineering"),
    "in-progress": ("fbca04", "Actively being investigated or fixed"),
    "regression": ("b60205", "Functionality that worked in a previous release"),
    "duplicate": ("cfd3d7", "Tracked in an existing issue"),
    "android": ("3ddc84", "Android platform specific"),
    "ios": ("0969da", "iOS platform specific"),
    "production": ("1d76db", "Observed in production release build"),
    "development": ("fef2c0", "Observed in development or staging build"),
}

LABELS: dict[str, str] = {name: color for name, (color, _) in LABEL_META.items()}

CATEGORY_LABEL_MAP: dict[str, str] = {
    "bug": "bug",
    "feature": "enhancement",
    "content": "content-correction",
    "other": "other",
    "crash": "crash-report",
}

_ASSET_URL_RE = re.compile(
    r"https://github\.com/user-attachments/assets/[0-9a-fA-F-]{36}"
)
_REPO_SEGMENT_RE = re.compile(r"[A-Za-z0-9_.-]+")
_VERSION_RE = re.compile(r"^[A-Za-z0-9.+-]{1,40}$")

_lock = Lock()
_cached: tuple[str, str, dict[str, Any]] | None = None
_rate_limit_lock = Lock()
_rate_limit: dict[str, Any] = {
    "limit": None,
    "remaining": None,
    "reset": None,
    "updated_at": None,
}


def rate_limit_status() -> dict[str, Any]:
    with _rate_limit_lock:
        return dict(_rate_limit)


def _record_rate_limit(headers: Any) -> None:
    if not headers:
        return
    limit = headers.get("X-RateLimit-Limit")
    remaining = headers.get("X-RateLimit-Remaining")
    reset = headers.get("X-RateLimit-Reset")
    if limit is None and remaining is None and reset is None:
        return
    with _rate_limit_lock:
        if limit is not None:
            try:
                _rate_limit["limit"] = int(limit)
            except (TypeError, ValueError):
                pass
        if remaining is not None:
            try:
                _rate_limit["remaining"] = int(remaining)
            except (TypeError, ValueError):
                pass
        if reset is not None:
            try:
                _rate_limit["reset"] = int(reset)
            except (TypeError, ValueError):
                pass
        _rate_limit["updated_at"] = int(time.time())


def settings() -> dict[str, Any]:
    return dict(
        enabled=os.getenv("GITHUB_REPORTER_ENABLED", "false").lower() == "true",
        app_id=os.getenv("GITHUB_APP_ID", ""),
        installation_id=os.getenv("GITHUB_INSTALLATION_ID", ""),
        owner=os.getenv("GITHUB_REPORT_REPO_OWNER", "nazar-e-aalam"),
        repo=os.getenv("GITHUB_REPORT_REPO_NAME", "nazar_e_aalam_app"),
        key_configured=Path(os.getenv("GITHUB_PRIVATE_KEY_PATH", "")).is_file(),
        attachment_enabled=os.getenv(
            "GITHUB_ATTACHMENT_UPLOAD_ENABLED", "false"
        ).lower()
        == "true",
        attachment_configured=bool(os.getenv("GITHUB_ATTACHMENT_TOKEN")),
        webhook_configured=bool(os.getenv("GITHUB_WEBHOOK_SECRET")),
        rate_limit=rate_limit_status(),
    )


def invalidate_token() -> None:
    global _cached
    with _lock:
        _cached = None


def invalidate_issue_caches() -> None:
    if _app_cache is not None:
        _app_cache.delete_prefix("support:gh:")


def _extract_github_error(res: requests.Response) -> tuple[str, str | None]:
    detail = f"GitHub returned HTTP {res.status_code}"
    gh_msg: str | None = None
    try:
        payload = res.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        msg = payload.get("message")
        if isinstance(msg, str) and msg.strip():
            gh_msg = msg.strip()
            detail = f"GitHub HTTP {res.status_code}: {gh_msg}"
        errs = payload.get("errors")
        if isinstance(errs, list) and errs:
            parts = []
            for err in errs[:3]:
                if isinstance(err, dict):
                    parts.append(
                        str(
                            err.get("message")
                            or err.get("code")
                            or err.get("field")
                            or ""
                        )
                    )
                elif isinstance(err, str):
                    parts.append(err)
            extra = "; ".join(p for p in parts if p)
            if extra:
                detail = f"{detail} ({extra})"
    if (
        res.status_code in (403, 429)
        and res.headers.get("X-RateLimit-Remaining") == "0"
    ):
        detail = "GitHub API rate limit exceeded; retry after reset"
    return detail, gh_msg


def request(method: str, path: str, token: str, **kwargs: Any) -> Any:
    extra_headers = kwargs.pop("headers", None) or {}
    timeout = kwargs.pop("timeout", 15)
    url = path if path.startswith("https://") else "https://api.github.com" + path
    try:
        r = requests.request(
            method,
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                **extra_headers,
            },
            timeout=timeout,
            allow_redirects=False,
            **kwargs,
        )
    except requests.RequestException:
        raise ReporterError("GitHub connection failed", status_code=502) from None
    _record_rate_limit(r.headers)
    if not 200 <= r.status_code < 300:
        msg, gh_msg = _extract_github_error(r)
        raise ReporterError(msg, status_code=r.status_code, github_message=gh_msg)
    return r.json() if r.content else None


def repo_request(method: str, suffix: str, **kwargs: Any) -> Any:
    """Execute a repository-scoped GitHub REST call, refreshing expired installation tokens once."""
    token, path, _ = connect()
    try:
        return request(method, path + suffix, token, **kwargs)
    except ReporterError as exc:
        if exc.status_code == 401:
            invalidate_token()
            token, path, _ = connect()
            return request(method, path + suffix, token, **kwargs)
        raise


def graphql(query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    token, _, _ = connect()
    payload = {"query": query, "variables": variables or {}}
    try:
        res = request("POST", "/graphql", token, json=payload)
    except ReporterError as exc:
        if exc.status_code == 401:
            invalidate_token()
            token, _, _ = connect()
            res = request("POST", "/graphql", token, json=payload)
        else:
            raise
    if isinstance(res, dict) and res.get("errors"):
        msgs = [
            str(e.get("message"))
            for e in res["errors"]
            if isinstance(e, dict) and e.get("message")
        ]
        raise ReporterError(
            msgs[0] if msgs else "GitHub GraphQL error",
            status_code=422,
            github_message="; ".join(msgs),
        )
    return (res or {}).get("data") or {}


def _connect() -> tuple[str, str, dict[str, Any]]:
    s = settings()
    if (
        not s["app_id"].isdigit()
        or not s["installation_id"].isdigit()
        or not all(_REPO_SEGMENT_RE.fullmatch(s[k]) for k in ("owner", "repo"))
    ):
        raise ReporterError("Invalid or missing GitHub configuration", status_code=502)
    try:
        key = Path(os.environ["GITHUB_PRIVATE_KEY_PATH"]).read_bytes()
        now = int(time.time())
        signed = jwt.encode(
            {"iat": now - 60, "exp": now + 480, "iss": s["app_id"]},
            key,
            algorithm="RS256",
        )
    except Exception:
        raise ReporterError(
            "Private key missing, unreadable or invalid", status_code=502
        ) from None
    app = request("GET", "/app", signed)
    installation = request("GET", f"/app/installations/{s['installation_id']}", signed)
    if (
        installation.get("suspended_at")
        or installation.get("account", {}).get("login", "").lower()
        != s["owner"].lower()
    ):
        raise ReporterError("Installation suspended or owner mismatch", status_code=403)
    perms = installation.get("permissions", {}) or {}
    if perms.get("issues") != "write":
        raise ReporterError("Issues write permission required", status_code=403)
    token = request(
        "POST",
        f"/app/installations/{s['installation_id']}/access_tokens",
        signed,
        json={"repositories": [s["repo"]], "permissions": {"issues": "write"}},
    )
    path = f"/repos/{s['owner']}/{s['repo']}"
    repo = request("GET", path, token["token"])
    if not repo.get("has_issues"):
        raise ReporterError(
            "Issues must be enabled in the target repository", status_code=422
        )
    return (
        token["token"],
        path,
        {
            "app": app.get("name"),
            "repository": repo.get("full_name"),
            "expires_at": token.get("expires_at"),
            "issues_write": True,
            "metadata_read": perms.get("metadata") in ("read", "write"),
            "permissions": perms,
            "private": repo.get("private"),
            "repository_id": repo.get("id"),
        },
    )


def connect() -> tuple[str, str, dict[str, Any]]:
    global _cached
    with _lock:
        if _cached:
            try:
                expiry = datetime.fromisoformat(
                    _cached[2]["expires_at"].replace("Z", "+00:00")
                ).timestamp()
                if expiry - time.time() > 120:
                    return _cached
            except (ValueError, TypeError, KeyError):
                pass
        _cached = _connect()
        return _cached


def test_connection() -> dict[str, Any]:
    return connect()[2]


def _all_labels_uncached(token: str, path: str) -> list[dict[str, Any]]:
    all_rows: list[dict[str, Any]] = []
    page = 1
    while page <= 20:
        rows = request(
            "GET", path + "/labels", token, params={"per_page": 100, "page": page}
        )
        if not rows:
            break
        all_rows.extend(rows)
        if len(rows) < 100:
            break
        page += 1
    return all_rows


def init_labels() -> dict[str, list[str]]:
    token, path, _ = connect()
    existing_rows = _all_labels_uncached(token, path)
    existing = {x["name"].lower() for x in existing_rows}
    created: list[str] = []
    for name, color in LABELS.items():
        if name not in existing:
            _, desc = LABEL_META.get(name, (color, ""))
            body: dict[str, Any] = {"name": name, "color": color}
            if desc:
                body["description"] = desc[:100]
            request("POST", path + "/labels", token, json=body)
            created.append(name)
    invalidate_issue_caches()
    return {"created": created, "existing": sorted(set(LABELS) & existing)}


def ensure_labels_exist(
    names: list[str], token: str | None = None, path: str | None = None
) -> list[str]:
    """Ensure requested standard/version labels exist cleanly before applying; never aborts issue creation."""
    clean = [n.strip() for n in names if isinstance(n, str) and n.strip()]
    if not clean:
        return []
    try:
        if token is None or path is None:
            token, path, _ = connect()
        existing_rows = _all_labels_uncached(token, path)
        existing_lower = {r["name"].lower(): r["name"] for r in existing_rows}
        resolved: list[str] = []
        for name in clean:
            low = name.lower()
            if low in existing_lower:
                resolved.append(existing_lower[low])
                continue
            color = LABELS.get(low)
            desc = ""
            if low in LABEL_META:
                color, desc = LABEL_META[low]
            elif low.startswith("v") and _VERSION_RE.fullmatch(low[1:]):
                color = "5319e7"
                desc = "Application release version"
            if not color:
                resolved.append(name)
                continue
            try:
                payload: dict[str, Any] = {"name": name, "color": color}
                if desc:
                    payload["description"] = desc[:100]
                request("POST", path + "/labels", token, json=payload)
                existing_lower[low] = name
                resolved.append(name)
            except ReporterError:
                resolved.append(name)
        return list(dict.fromkeys(resolved))
    except ReporterError:
        return list(dict.fromkeys(clean))


def build_auto_labels(
    *,
    category: str | None = None,
    platform: str | None = None,
    release_channel: str | None = None,
    app_version: str | None = None,
    severity: str | None = None,
    source: str | None = None,
    automated: bool = False,
    explicit: list[str] | None = None,
) -> list[str]:
    """Deterministically build standard labels without fabricating absent metadata."""
    out: list[str] = []
    if source == "user-report":
        out.append("user-report")
    if category and category in CATEGORY_LABEL_MAP:
        out.append(CATEGORY_LABEL_MAP[category])
    if category == "crash" or severity == "critical":
        out.append("critical")
    elif severity == "high-priority":
        out.append("high-priority")
    if automated or category == "crash":
        out.append("automated")
    if platform in ("android", "ios"):
        out.append(platform)
    if release_channel in ("production", "development"):
        out.append(release_channel)
    if app_version:
        ver = app_version.strip().lstrip("vV")
        if _VERSION_RE.fullmatch(ver):
            out.append(f"v{ver}")
    for lbl in explicit or []:
        s = (lbl or "").strip()
        if s:
            out.append(s)
    return list(dict.fromkeys(out))[:30]


def get_issue_counts() -> dict[str, int]:
    """Fetch accurate repository open and closed issue counts (excluding PRs), cached briefly."""
    cache_key = "support:gh:counts"
    if _app_cache is not None:
        hit = _app_cache.get(cache_key)
        if isinstance(hit, dict):
            return hit

    cfg = settings()
    owner, repo = cfg["owner"], cfg["repo"]
    counts = {"open": 0, "closed": 0}
    try:
        data = graphql(
            """
            query($owner: String!, $repo: String!) {
              repository(owner: $owner, name: $repo) {
                open: issues(states: OPEN) { totalCount }
                closed: issues(states: CLOSED) { totalCount }
              }
            }
            """,
            {"owner": owner, "repo": repo},
        )
        repo_node = data.get("repository") or {}
        counts = {
            "open": int((repo_node.get("open") or {}).get("totalCount") or 0),
            "closed": int((repo_node.get("closed") or {}).get("totalCount") or 0),
        }
    except ReporterError:
        token, _, _ = connect()
        open_res = request(
            "GET",
            "/search/issues",
            token,
            params={"q": f"repo:{owner}/{repo} is:issue is:open", "per_page": 1},
        )
        closed_res = request(
            "GET",
            "/search/issues",
            token,
            params={"q": f"repo:{owner}/{repo} is:issue is:closed", "per_page": 1},
        )
        counts = {
            "open": int(open_res.get("total_count") or 0),
            "closed": int(closed_res.get("total_count") or 0),
        }

    if _app_cache is not None:
        _app_cache.set(cache_key, counts, ttl=20)
    return counts


def get_pinned_issue_numbers() -> set[int]:
    """Return currently pinned issue numbers using GraphQL; returns empty set cleanly if unsupported."""
    cache_key = "support:gh:pinned"
    if _app_cache is not None:
        hit = _app_cache.get(cache_key)
        if isinstance(hit, list):
            return set(hit)

    cfg = settings()
    pinned: set[int] = set()
    try:
        data = graphql(
            """
            query($owner: String!, $repo: String!) {
              repository(owner: $owner, name: $repo) {
                pinnedIssues(first: 10) {
                  nodes {
                    issue { number }
                  }
                }
              }
            }
            """,
            {"owner": cfg["owner"], "repo": cfg["repo"]},
        )
        nodes = (
            ((data.get("repository") or {}).get("pinnedIssues") or {}).get("nodes")
        ) or []
        for n in nodes:
            num = ((n or {}).get("issue") or {}).get("number")
            if isinstance(num, int):
                pinned.add(num)
    except ReporterError:
        pinned = set()

    if _app_cache is not None:
        _app_cache.set(cache_key, sorted(pinned), ttl=20)
    return pinned


def set_issue_pinned(number: int, pin: bool) -> dict[str, Any]:
    issue_row = repo_request("GET", f"/issues/{number}")
    if "pull_request" in issue_row:
        raise ReporterError("Not an issue", status_code=404)
    node_id = issue_row.get("node_id")
    if not node_id:
        raise ReporterError("Issue node_id unavailable for pinning", status_code=422)
    mutation = (
        """
        mutation($id: ID!) {
          pinIssue(input: { issueId: $id }) {
            issue { number }
          }
        }
        """
        if pin
        else """
        mutation($id: ID!) {
          unpinIssue(input: { issueId: $id }) {
            issue { number }
          }
        }
        """
    )
    graphql(mutation, {"id": node_id})
    invalidate_issue_caches()
    return {"ok": True, "pinned": pin, "number": number}


def _quote_search_term(val: str) -> str:
    cleaned = val.replace('"', "").replace("\n", " ").replace("\r", " ").strip()
    return f'"{cleaned}"'


def list_issues(
    *,
    state: str = "open",
    page: int = 1,
    per_page: int = 30,
    q: str | None = None,
    labels: list[str] | None = None,
    assignee: str | None = None,
    author: str | None = None,
    milestone: str | None = None,
    sort: str = "created",
    direction: str = "desc",
) -> dict[str, Any]:
    cfg = settings()
    owner, repo = cfg["owner"], cfg["repo"]
    clean_q = (q or "").strip()
    clean_labels = [x.strip() for x in (labels or []) if x and x.strip()]
    clean_assignee = (assignee or "").strip()
    clean_author = (author or "").strip()
    clean_milestone = (milestone or "").strip()

    use_search = bool(clean_q)
    counts = get_issue_counts()
    pinned_set = get_pinned_issue_numbers()

    token, path, _ = connect()

    if use_search:
        parts = [f"repo:{owner}/{repo}", "is:issue"]
        if state in ("open", "closed"):
            parts.append(f"state:{state}")
        for lbl in clean_labels:
            parts.append(f"label:{_quote_search_term(lbl)}")
        if clean_assignee:
            if clean_assignee == "*":
                parts.append("assignee:*")
            elif clean_assignee.lower() == "none":
                parts.append("no:assignee")
            else:
                parts.append(f"assignee:{clean_assignee}")
        if clean_author:
            parts.append(f"author:{clean_author}")
        if clean_milestone:
            if clean_milestone.lower() == "none":
                parts.append("no:milestone")
            elif clean_milestone.isdigit():
                try:
                    ms = request("GET", f"{path}/milestones/{clean_milestone}", token)
                    ms_title = (ms or {}).get("title")
                    if ms_title:
                        parts.append(f"milestone:{_quote_search_term(ms_title)}")
                except ReporterError:
                    pass
            else:
                parts.append(f"milestone:{_quote_search_term(clean_milestone)}")
        parts.append(clean_q)
        search_res = request(
            "GET",
            "/search/issues",
            token,
            params={
                "q": " ".join(parts),
                "sort": sort,
                "order": direction,
                "page": page,
                "per_page": per_page,
            },
        )
        items = [r for r in (search_res.get("items") or []) if "pull_request" not in r]
        total_count = int(search_res.get("total_count") or len(items))
        has_more = (page * per_page) < total_count
    else:
        params: dict[str, Any] = {
            "state": state,
            "sort": sort,
            "direction": direction,
            "page": page,
            "per_page": per_page,
        }
        if clean_labels:
            params["labels"] = ",".join(clean_labels)
        if clean_assignee:
            params["assignee"] = clean_assignee
        if clean_author:
            params["creator"] = clean_author
        if clean_milestone:
            params["milestone"] = clean_milestone
        rows = request("GET", path + "/issues", token, params=params)
        items = [r for r in (rows or []) if "pull_request" not in r]
        has_more = len(rows or []) == per_page
        if not (clean_labels or clean_assignee or clean_author or clean_milestone):
            if state == "open":
                total_count = counts["open"]
            elif state == "closed":
                total_count = counts["closed"]
            else:
                total_count = counts["open"] + counts["closed"]
        else:
            total_count = (page - 1) * per_page + len(items) + (1 if has_more else 0)

    for item in items:
        item["pinned"] = item.get("number") in pinned_set

    return {
        "items": items,
        "page": page,
        "per_page": per_page,
        "has_more": has_more,
        "total_count": total_count,
        "open_count": counts["open"],
        "closed_count": counts["closed"],
    }


def upload_image(payload: bytes) -> str:
    credential = os.getenv("GITHUB_ATTACHMENT_TOKEN", "")
    if (
        os.getenv("GITHUB_ATTACHMENT_UPLOAD_ENABLED", "false").lower() != "true"
        or not credential
    ):
        raise ReporterError(
            "Attachment upload is disabled or missing credential", status_code=503
        )
    token, path, _ = connect()
    repo = request("GET", path, token)
    try:
        r = requests.post(
            "https://uploads.github.com/user-attachments/assets",
            params={
                "name": "screenshot.jpg",
                "content_type": "image/jpeg",
                "repository_id": repo["id"],
            },
            headers={
                "Authorization": "Bearer " + credential,
                "Content-Type": "application/octet-stream",
                "Accept": "application/vnd.github+json",
            },
            data=payload,
            timeout=30,
            allow_redirects=False,
        )
        if not 200 <= r.status_code < 300:
            raise ReporterError(
                f"Attachment upload returned HTTP {r.status_code}",
                status_code=r.status_code,
            )
        url = r.json()["url"]
        if not _ASSET_URL_RE.fullmatch(url):
            raise ReporterError("Unexpected attachment URL", status_code=502)
        return url
    except ReporterError:
        raise
    except (requests.RequestException, ValueError, KeyError):
        raise ReporterError("Attachment upload failed", status_code=502) from None


def diagnostics() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def check(name: str, fn: Any) -> None:
        start = time.monotonic()
        try:
            detail = fn()
            rows.append(
                {
                    "name": name,
                    "ok": True,
                    "detail": detail,
                    "ms": round((time.monotonic() - start) * 1000),
                }
            )
        except Exception as e:
            rows.append(
                {
                    "name": name,
                    "ok": False,
                    "detail": str(e)
                    if isinstance(e, ReporterError)
                    else "Missing or invalid configuration",
                    "ms": round((time.monotonic() - start) * 1000),
                }
            )

    def key() -> str:
        from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
        from cryptography.hazmat.primitives.serialization import load_pem_private_key

        k = load_pem_private_key(
            Path(os.environ["GITHUB_PRIVATE_KEY_PATH"]).read_bytes(), password=None
        )
        if not isinstance(k, RSAPrivateKey):
            raise ReporterError("RSA key required")
        return "RSA private key readable"

    def app_check() -> dict[str, Any]:
        invalidate_token()
        return connect()[2]

    def attachment() -> dict[str, Any]:
        credential = os.getenv("GITHUB_ATTACHMENT_TOKEN")
        if not credential:
            raise ReporterError("Upload token missing")
        cfg = settings()
        repo = request(
            "GET",
            f"/repos/{quote(cfg['owner'], safe='')}/{quote(cfg['repo'], safe='')}",
            credential,
        )
        return {
            "repository": repo.get("full_name"),
            "repository_id": repo.get("id"),
            "note": "Repository access verified; run upload test separately",
        }

    def webhook() -> str:
        if not os.getenv("GITHUB_WEBHOOK_SECRET"):
            raise ReporterError("Webhook secret missing")
        return "Secret configured; live delivery verified via incoming events"

    check("Private key", key)
    check("App JWT, installation, token and repository", app_check)
    check("Attachment credential repository access", attachment)
    check("Webhook configuration", webhook)
    return rows
