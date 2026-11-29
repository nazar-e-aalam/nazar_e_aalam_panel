import argparse
import io
import unittest
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from PIL import Image

P = argparse.ArgumentParser()
P.add_argument("--base", default="http://127.0.0.1:8000")
P.add_argument(
    "--write", action="store_true", help="Create records in a disposable local database"
)
P.add_argument(
    "--isolated-db",
    action="store_true",
    help="Confirm disposable DB and publishing scheduler disabled",
)
ARGS, REST = P.parse_known_args()
BASE = ARGS.base.rstrip("/")
if ARGS.write and (
    not ARGS.isolated_db
    or urlsplit(BASE).hostname not in ("localhost", "127.0.0.1", "::1")
):
    P.error(
        "Write tests require loopback and --isolated-db; disable GitHub publishing first"
    )


class Smoke(unittest.TestCase):
    def call(self, method, path, status=200, token=None, **kw):
        r = requests.request(
            method,
            BASE + path,
            headers={"Authorization": "Bearer " + token} if token else {},
            timeout=30,
            allow_redirects=False,
            **kw,
        )
        self.assertEqual(
            r.status_code,
            status,
            f"{method} {path}: HTTP {r.status_code}, expected {status}",
        )
        return r

    def register(self, debug=False):
        return self.call(
            "POST",
            "/auth/device/register" + ("/debug" if debug else ""),
            json={
                "device_uuid": str(uuid4()),
                "platform": "android",
                "device_model": "Smoke test",
                "app_version": "0.0.0",
            },
        ).json()

    def test_debug_auth_and_isolation(self):
        d = self.register(True)
        t = d["access_token"]
        self.assertTrue(t.startswith("dbg_a_"))
        self.assertLess(d["user_id"], 0)
        self.assertEqual(
            self.call("GET", "/auth/device/me/debug", token=t).json()["user_id"],
            d["user_id"],
        )
        for path in (
            "/support/config",
            "/support/limits",
            "/support/tickets",
            "/support/notifications",
            "/admin/support/stats",
        ):
            with self.subTest(path=path):
                self.call("GET", path, 401, token=t)
        fresh = self.call(
            "POST",
            "/auth/device/refresh/debug",
            json={"refresh_token": d["refresh_token"]},
        ).json()
        self.call("GET", "/auth/device/me/debug", 401, token=t)
        self.call(
            "POST",
            "/auth/device/refresh/debug",
            401,
            json={"refresh_token": d["refresh_token"]},
        )
        self.call("GET", "/auth/device/me/debug", token=fresh["access_token"])

    def test_unauthenticated(self):
        self.call("GET", "/support/config", 401)
        self.call("GET", "/support/tickets", 401, token="invalid")

    @unittest.skipUnless(
        ARGS.write, "Requires disposable local DB (--write --isolated-db)"
    )
    def test_mobile_workflow(self):
        a = self.register()["access_token"]
        b = self.register()["access_token"]
        config = self.call("GET", "/support/config", token=a).json()
        self.assertEqual(config["manual_daily_limit"], 2)
        self.call("GET", "/admin/support/stats", 403, token=a)
        self.assertEqual(
            self.call("GET", "/support/limits", token=a).json()["remaining"], 2
        )
        payload = {
            "request_id": str(uuid4()),
            "category": "bug",
            "title": "Smoke test only",
            "description": "Disposable database test report",
        }

        def create(p, status=201):
            return self.call("POST", "/support/tickets", status, token=a, json=p).json()

        ticket = create(payload)
        self.assertEqual(create(payload)["id"], ticket["id"])
        path = "/support/tickets/" + ticket["id"]
        self.call("GET", path, token=a)
        self.call("GET", path, 404, token=b)
        self.call("POST", path + "/messages", token=a, json={"body": "Test reply"})
        self.call(
            "POST",
            path + "/messages",
            404,
            token=b,
            json={"body": "Unauthorized reply"},
        )
        out = io.BytesIO()
        Image.new("RGB", (64, 64)).save(out, "PNG")
        for _ in range(2):
            img = self.call(
                "POST",
                path + "/attachments",
                201,
                token=a,
                files={"file": ("test.png", out.getvalue(), "image/png")},
            ).json()
            self.call("GET", path + "/attachments/" + img["id"], token=a)
            self.call("GET", path + "/attachments/" + img["id"], 404, token=b)
        self.call(
            "POST",
            path + "/attachments",
            422,
            token=a,
            files={"file": ("bad.png", b"invalid", "image/png")},
        )
        create(dict(payload, request_id=str(uuid4())))
        create(dict(payload, request_id=str(uuid4())), 429)
        self.assertEqual(
            self.call("GET", "/support/limits", token=a).json()["remaining"], 0
        )
        self.call("GET", "/support/notifications", token=a)
        self.call("GET", "/support/notifications/unread-count", token=a)
        self.call("POST", "/support/notifications/read-all", token=a)
        crash = {
            "event_id": str(uuid4()),
            "severity": "critical",
            "fatal": True,
            "consent": True,
            "exception": "SmokeTestError",
            "frame": "package:nazar_e_alam/smoke_test.dart",
            "version": "0.0.0",
            "diagnostics": {"platform": "android", "device_model": "Smoke test"},
        }

        def report(p, status=200, token=a):
            return self.call(
                "POST", "/support/crash-report", status, token=token, json=p
            ).json()

        report(dict(crash, severity="warning"), 422)
        report(dict(crash, consent=False), 422)
        report(dict(crash, fatal=False), 422)
        first = report(crash)
        self.assertTrue(first["accepted"])
        self.assertTrue(report(crash)["duplicate"])
        report(crash, 409, b)
        for _ in range(19):
            self.assertEqual(
                report(dict(crash, event_id=str(uuid4())))["fingerprint"],
                first["fingerprint"],
            )
        report(dict(crash, event_id=str(uuid4())), 429)


if __name__ == "__main__":
    unittest.main(argv=["support_smoke", *REST], verbosity=2)
