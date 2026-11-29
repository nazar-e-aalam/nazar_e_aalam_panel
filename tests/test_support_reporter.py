import unittest
from unittest.mock import Mock, patch

from services import github_reporter as g


class ReporterTests(unittest.TestCase):
    def setUp(self):
        g.invalidate_token()
        g.invalidate_issue_caches()

    def test_upload_separate_token(self):
        response = Mock(status_code=201, headers={})
        response.json.return_value = {
            "url": "https://github.com/user-attachments/assets/12345678-1234-1234-1234-123456789abc"
        }
        with (
            patch.dict(
                "os.environ",
                {
                    "GITHUB_ATTACHMENT_TOKEN": "upload-only",
                    "GITHUB_ATTACHMENT_UPLOAD_ENABLED": "true",
                },
            ),
            patch.object(g, "connect", return_value=("app-token", "/repos/o/r", {})),
            patch.object(g, "request", return_value={"id": 123}),
            patch.object(g.requests, "post", return_value=response) as post,
        ):
            self.assertEqual(g.upload_image(b"fake"), response.json.return_value["url"])
            self.assertEqual(
                post.call_args.kwargs["headers"]["Authorization"], "Bearer upload-only"
            )

    def test_upload_rejects_untrusted_url(self):
        response = Mock(status_code=201, headers={})
        response.json.return_value = {"url": "https://example.com/image"}
        with (
            patch.dict(
                "os.environ",
                {
                    "GITHUB_ATTACHMENT_TOKEN": "x",
                    "GITHUB_ATTACHMENT_UPLOAD_ENABLED": "true",
                },
            ),
            patch.object(g, "connect", return_value=("a", "/repos/o/r", {})),
            patch.object(g, "request", return_value={"id": 1}),
            patch.object(g.requests, "post", return_value=response),
        ):
            with self.assertRaises(g.ReporterError):
                g.upload_image(b"x")

    def test_seed_idempotent(self):
        with (
            patch.object(g, "connect", return_value=("a", "/repos/o/r", {})),
            patch.object(
                g, "request", return_value=[{"name": n} for n in g.LABELS]
            ) as req,
        ):
            self.assertEqual(g.init_labels()["created"], [])
            self.assertEqual(req.call_count, 1)

    def test_build_auto_labels_no_fabrication(self):
        self.assertEqual(
            g.build_auto_labels(category="bug"),
            ["bug"],
        )
        self.assertEqual(
            g.build_auto_labels(
                category="bug",
                platform="android",
                release_channel="production",
                app_version="2.4.1",
                severity="critical",
                source="user-report",
                explicit=["confirmed", "bug"],
            ),
            [
                "user-report",
                "bug",
                "critical",
                "android",
                "production",
                "v2.4.1",
                "confirmed",
            ],
        )
        self.assertEqual(
            g.build_auto_labels(category="crash", app_version="v1.0.0"),
            ["crash-report", "critical", "automated", "v1.0.0"],
        )

    def test_ensure_labels_exist_creates_missing_standard(self):
        calls = []

        def fake_request(method, path, token, **kwargs):
            calls.append((method, path, kwargs))
            if method == "GET":
                return [{"name": "bug"}]
            return {"name": "android"}

        with patch.object(g, "request", side_effect=fake_request):
            out = g.ensure_labels_exist(
                ["bug", "android", "custom-unknown"], "t", "/repos/o/r"
            )
        self.assertEqual(out, ["bug", "android", "custom-unknown"])
        post_calls = [c for c in calls if c[0] == "POST"]
        self.assertEqual(len(post_calls), 1)
        self.assertEqual(post_calls[0][2]["json"]["name"], "android")

    def test_repo_request_retries_once_on_401(self):
        with (
            patch.object(
                g,
                "connect",
                side_effect=[
                    ("old-tok", "/repos/o/r", {}),
                    ("new-tok", "/repos/o/r", {}),
                ],
            ),
            patch.object(
                g,
                "request",
                side_effect=[
                    g.ReporterError("Bad credentials", status_code=401),
                    {"number": 7},
                ],
            ) as req,
        ):
            res = g.repo_request("GET", "/issues/7")
        self.assertEqual(res, {"number": 7})
        self.assertEqual(req.call_count, 2)

    def test_list_issues_filters_prs_and_adds_pinned(self):
        with (
            patch.object(g, "get_issue_counts", return_value={"open": 12, "closed": 4}),
            patch.object(g, "get_pinned_issue_numbers", return_value={10}),
            patch.object(g, "connect", return_value=("tok", "/repos/o/r", {})),
            patch.object(
                g,
                "request",
                return_value=[
                    {"number": 10, "title": "Real issue"},
                    {"number": 11, "title": "PR", "pull_request": {}},
                ],
            ),
        ):
            out = g.list_issues(state="open", page=1, per_page=30)
        self.assertEqual(len(out["items"]), 1)
        self.assertTrue(out["items"][0]["pinned"])
        self.assertEqual(out["open_count"], 12)
        self.assertEqual(out["closed_count"], 4)

    def test_get_issue_counts_search_fallback(self):
        with (
            patch.object(g, "graphql", side_effect=g.ReporterError("no graphql")),
            patch.object(g, "connect", return_value=("tok", "/repos/o/r", {})),
            patch.object(
                g,
                "request",
                side_effect=[{"total_count": 9}, {"total_count": 21}],
            ),
        ):
            counts = g.get_issue_counts()
        self.assertEqual(counts, {"open": 9, "closed": 21})

    def test_pin_issue_calls_graphql(self):
        with (
            patch.object(
                g, "repo_request", return_value={"number": 5, "node_id": "NODE_5"}
            ),
            patch.object(
                g, "graphql", return_value={"pinIssue": {"issue": {"number": 5}}}
            ) as gql,
        ):
            res = g.set_issue_pinned(5, pin=True)
        self.assertTrue(res["pinned"])
        self.assertEqual(gql.call_args.args[1], {"id": "NODE_5"})
