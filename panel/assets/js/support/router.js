/* Nazar-e-Aalam — Support workspace URL router (History API).
 *
 *   /support                  overview
 *   /support/issues           repository issues   (?state=closed|all &q=text &page=2)
 *   /support/issues/new       new issue
 *   /support/issue/123        issue detail
 *   /support/tickets          user reports
 *   /support/ticket/<id>      user report detail
 *   /support/crashes          crash groups
 *   /support/labels | /support/notifications | /support/settings
 *
 * The URL prefix (e.g. "/panel/") is detected at runtime in index.html (window.NEA_BASE).
 */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});
  const SLUG = "support";
  const STATES = ["open", "closed", "all"];
  const SIMPLE_TABS = ["labels", "notifications", "settings"];

  const base = () => root.NEA_BASE || "/panel/";

  function buildUrl() {
    const s = NS.state;
    let sub = "";
    let qs = "";

    if (s.view === "detail" && s.detail && s.detail.type === "issue") {
      sub = `issue/${s.detail.id}`;
    } else if (s.view === "ticket" && s.detail && s.detail.type === "ticket") {
      sub = `ticket/${encodeURIComponent(s.detail.id)}`;
    } else if (s.view === "crash" && s.detail?.type === "crash") {
      sub = `crash/${encodeURIComponent(s.detail.id)}`;
    } else if (s.tab === "issues") {
      if (s.view === "compose") sub = "issues/new";
      else if (s.source === "tickets") sub = "tickets";
      else if (s.source === "crashes") sub = "crashes";
      else {
        sub = "issues";
        const q = new URLSearchParams();
        if (s.filters.state && s.filters.state !== "open")
          q.set("state", s.filters.state);
        if (s.filters.q) q.set("q", s.filters.q);
        if (s.page > 1) q.set("page", String(s.page));
        qs = q.toString();
      }
    } else if (SIMPLE_TABS.includes(s.tab)) {
      sub = s.tab;
    }

    return base() + SLUG + (sub ? `/${sub}` : "") + (qs ? `?${qs}` : "");
  }

  /** Apply a parsed location (segments after /support + query string) to workspace state. */
  function applyRoute(segs, search) {
    const s = NS.state;
    const [a, b] = Array.isArray(segs) ? segs : [];
    const q = new URLSearchParams(search || "");
    const isNum = (v) => /^\d+$/.test(v || "");

    s.view = "list";
    s.detail = null;

    if ((a === "issue" || a === "issues") && isNum(b)) {
      s.tab = "issues";
      s.source = "github";
      s.view = "detail";
      s.detail = { type: "issue", id: Number(b) };
    } else if ((a === "ticket" || a === "tickets") && b) {
      s.tab = "issues";
      s.source = "tickets";
      s.view = "ticket";
      s.detail = { type: "ticket", id: decodeURIComponent(b) };
    } else if (a === "crash" && /^[a-f0-9]{64}$/.test(b || "")) {
      s.tab = "issues";
      s.source = "crashes";
      s.view = "crash";
      s.detail = { type: "crash", id: b };
    } else if (a === "issues" && b === "new") {
      s.tab = "issues";
      s.source = "github";
      s.view = "compose";
    } else if (a === "issues") {
      s.tab = "issues";
      s.source = "github";
      const st = q.get("state");
      s.filters.state = STATES.includes(st) ? st : "open";
      s.filters.q = (q.get("q") || "").slice(0, 200);
      s.page = Math.max(1, parseInt(q.get("page") || "1", 10) || 1);
    } else if (a === "tickets" || a === "crashes") {
      s.tab = "issues";
      s.source = a;
    } else if (SIMPLE_TABS.includes(a)) {
      s.tab = a;
    } else {
      s.tab = "overview";
    }
  }

  /** mode: "push" (new history entry) | "replace" | "none". No-op when URL is unchanged. */
  function syncUrl(mode) {
    if (mode === "none") return;
    const url = buildUrl();
    if (url === location.pathname + location.search) return;
    try {
      if (mode === "replace") history.replaceState(null, "", url);
      else history.pushState(null, "", url);
    } catch (_) {}
  }

  NS.router = { buildUrl, applyRoute, syncUrl };
  NS.applyRoute = applyRoute;
  NS.syncUrl = syncUrl;
})(typeof window !== "undefined" ? window : globalThis);
