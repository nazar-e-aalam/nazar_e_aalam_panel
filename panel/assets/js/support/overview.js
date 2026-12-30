/* Nazar-e-Aalam — Support & Reliability Overview Dashboard */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});

  function skeletonView() {
    return (
      `<div class="sr-overview-grid">` +
      `<div class="sr-kpi-strip">` +
      Array.from({ length: 6 })
        .map(
          () =>
            `<div class="sr-kpi" aria-hidden="true"><div class="sr-skel sr-skel-line" style="width:60%"></div><div class="sr-skel" style="width:45%;height:26px"></div><div class="sr-skel sr-skel-line" style="width:75%;height:10px"></div></div>`,
        )
        .join("") +
      `</div>` +
      `<div class="sr-ov-two">` +
      `<div class="sr-card"><div class="sr-skel" style="height:190px"></div></div>` +
      `<div class="sr-card"><div class="sr-skel" style="height:190px"></div></div>` +
      `</div>` +
      `</div>`
    );
  }

  function renderTrendsChart(trends) {
    const days = trends?.days || [];
    const tickets = trends?.tickets || [];
    const crashes = trends?.crashes || [];
    if (!days.length) {
      return NS.ui.emptyState(
        "No trend history",
        "Activity trends populate from database events.",
        "",
        "chart",
      );
    }

    const totalT = tickets.reduce((a, b) => a + b, 0);
    const totalC = crashes.reduce((a, b) => a + b, 0);
    const maxVal = Math.max(1, ...tickets, ...crashes);
    const W = 560;
    const H = 155;
    const padL = 26;
    const padB = 22;
    const padT = 12;
    const plotW = W - padL - 10;
    const plotH = H - padT - padB;
    const colW = plotW / days.length;

    const bars = days
      .map((day, idx) => {
        const tVal = tickets[idx] || 0;
        const cVal = crashes[idx] || 0;
        const x = padL + idx * colW;
        const bw = Math.max(4, colW * 0.34);
        const tH = Math.round((tVal / maxVal) * plotH);
        const cH = Math.round((cVal / maxVal) * plotH);
        const tY = padT + plotH - tH;
        const cY = padT + plotH - cH;
        const lbl =
          idx % 3 === 0 || idx === days.length - 1 ? day.slice(5) : "";
        return (
          `<g>` +
          `<title>${NS.esc(day)}: ${tVal} user reports, ${cVal} crashes</title>` +
          `<rect x="${(x + 2).toFixed(1)}" y="${tY}" width="${bw.toFixed(1)}" height="${tH}" rx="2" fill="var(--sr-accent)" opacity="0.88"/>` +
          `<rect x="${(x + bw + 4).toFixed(1)}" y="${cY}" width="${bw.toFixed(1)}" height="${cH}" rx="2" fill="var(--sr-danger)" opacity="0.82"/>` +
          (lbl
            ? `<text x="${(x + colW / 2).toFixed(1)}" y="${H - 5}" text-anchor="middle" font-size="9.5" fill="var(--sr-text-subtle)">${NS.esc(lbl)}</text>`
            : "") +
          `</g>`
        );
      })
      .join("");

    const gridLines = [0, Math.ceil(maxVal / 2), maxVal]
      .filter((v, i, a) => a.indexOf(v) === i)
      .map((v) => {
        const y = Math.round(padT + plotH - (v / maxVal) * plotH);
        return (
          `<line x1="${padL}" y1="${y}" x2="${W - 8}" y2="${y}" stroke="var(--sr-border)" stroke-dasharray="3 3"/>` +
          `<text x="${padL - 5}" y="${y + 3}" text-anchor="end" font-size="9.5" fill="var(--sr-text-subtle)">${v}</text>`
        );
      })
      .join("");

    return (
      `<div class="sr-chart-wrap">` +
      `<div class="sr-chart-legend">` +
      `<span class="sr-legend-item"><span class="sr-legend-swatch" style="background:var(--sr-accent)"></span>User reports (${totalT} in 14d)</span>` +
      `<span class="sr-legend-item"><span class="sr-legend-swatch" style="background:var(--sr-danger)"></span>Crash events (${totalC} in 14d)</span>` +
      `</div>` +
      `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block" role="img" aria-label="14-day support and crash trends">${gridLines}${bars}</svg>` +
      `</div>`
    );
  }

  function renderDistributionBars(title, entries, colorFn, note = "") {
    const list = entries.filter(([, count]) => count > 0);
    if (!list.length) {
      return NS.ui.emptyState(
        `No ${title.toLowerCase()} data`,
        "No matching open issues recorded yet.",
      );
    }
    const max = Math.max(1, ...list.map(([, c]) => c));
    return (
      `<div class="sr-bars">` +
      list
        .map(([name, count]) => {
          const pct = Math.round((count / max) * 100);
          return (
            `<div class="sr-bar-row">` +
            `<span class="sr-bar-name" title="${NS.esc(name)}">${NS.esc(name)}</span>` +
            `<div class="sr-bar-track"><div class="sr-bar-fill" style="width:${pct}%;background:${colorFn(name)}"></div></div>` +
            `<span class="sr-bar-count">${count}</span>` +
            `</div>`
          );
        })
        .join("") +
      (note
        ? `<div class="sr-muted" style="margin-top:4px">${NS.esc(note)}</div>`
        : "") +
      `</div>`
    );
  }

  async function render(host, gen) {
    const ic = NS.ui.ic;
    const esc = NS.esc;

    host.innerHTML =
      `<div class="sr-overview-grid">` +
      `<div id="sr-ov-kpis">${skeletonView()}</div>` +
      `<div class="sr-ov-two">` +
      `<div class="sr-card" id="sr-ov-trends"><div class="sr-card-head"><h3>${ic("chart")} 14-day Reliability & Report Trend</h3></div><div class="sr-skel" style="height:175px"></div></div>` +
      `<div class="sr-card" id="sr-ov-dist"><div class="sr-card-head"><h3>${ic("tag")} Issue Distribution</h3></div><div class="sr-skel" style="height:175px"></div></div>` +
      `</div>` +
      `<div class="sr-ov-equal">` +
      `<div class="sr-card" id="sr-ov-issues"><div class="sr-card-head"><h3>${ic("issue-open")} Recently Updated Issues</h3></div><div class="sr-skel" style="height:180px"></div></div>` +
      `<div class="sr-card" id="sr-ov-tickets"><div class="sr-card-head"><h3>${ic("inbox")} User Reports & Activity</h3></div><div class="sr-skel" style="height:180px"></div></div>` +
      `</div>` +
      `<div class="sr-card" id="sr-ov-health"><div class="sr-skel sr-skel-line" style="width:55%"></div></div>` +
      `</div>`;

    let dbStats = null;
    let ghData = null;
    let dbErr = null;
    let ghErr = null;

    const kpiBox = host.querySelector("#sr-ov-kpis");
    const trendsBox = host.querySelector("#sr-ov-trends");
    const distBox = host.querySelector("#sr-ov-dist");
    const issuesBox = host.querySelector("#sr-ov-issues");
    const ticketsBox = host.querySelector("#sr-ov-tickets");
    const healthBox = host.querySelector("#sr-ov-health");

    function updateKpis() {
      if (!NS.isCurrent(gen)) return;
      const openIss = ghData ? ghData.open_count : "—";
      const closedIss = ghData ? ghData.closed_count : "—";
      const critIss = ghData ? ghData.critical_count : "—";
      const unresCrashes = dbStats
        ? (dbStats.crashes?.unlinked_groups ?? 0)
        : "—";
      const openReports = dbStats
        ? (dbStats.open || 0) + (dbStats.in_review || 0)
        : "—";
      const awaitingResp = dbStats ? (dbStats.awaiting_response ?? 0) : "—";

      kpiBox.innerHTML =
        `<div class="sr-kpi-strip">` +
        `<button type="button" class="sr-kpi" data-ov-go="issues-open">` +
        `<span class="sr-kpi-top"><span>Open issues</span>${ic("issue-open", "sr-ic-sm")}</span>` +
        `<span class="sr-kpi-val">${esc(openIss)}</span>` +
        `<span class="sr-kpi-sub">${ghErr ? "GitHub unavailable" : "Active in repository"}</span>` +
        `</button>` +
        `<button type="button" class="sr-kpi" data-ov-go="issues-closed">` +
        `<span class="sr-kpi-top"><span>Closed issues</span>${ic("issue-closed", "sr-ic-sm")}</span>` +
        `<span class="sr-kpi-val">${esc(closedIss)}</span>` +
        `<span class="sr-kpi-sub">${ghErr ? "GitHub unavailable" : "Resolved & archived"}</span>` +
        `</button>` +
        `<button type="button" class="sr-kpi" data-ov-go="issues-critical">` +
        `<span class="sr-kpi-top"><span>Critical / priority</span>${ic("flame", "sr-ic-sm")}</span>` +
        `<span class="sr-kpi-val">${esc(critIss)}</span>` +
        `<span class="sr-kpi-sub">Critical or regression</span>` +
        `</button>` +
        `<button type="button" class="sr-kpi" data-ov-go="crashes">` +
        `<span class="sr-kpi-top"><span>Unlinked crashes</span>${ic("alert", "sr-ic-sm")}</span>` +
        `<span class="sr-kpi-val">${esc(unresCrashes)}</span>` +
        `<span class="sr-kpi-sub">${dbStats ? `${dbStats.crashes?.total_occurrences || 0} total events` : "Crash telemetry"}</span>` +
        `</button>` +
        `<button type="button" class="sr-kpi" data-ov-go="tickets">` +
        `<span class="sr-kpi-top"><span>Open user reports</span>${ic("inbox", "sr-ic-sm")}</span>` +
        `<span class="sr-kpi-val">${esc(openReports)}</span>` +
        `<span class="sr-kpi-sub">${dbStats ? `${dbStats.total || 0} total tickets` : "Private queue"}</span>` +
        `</button>` +
        `<button type="button" class="sr-kpi" data-ov-go="tickets-awaiting">` +
        `<span class="sr-kpi-top"><span>Awaiting response</span>${ic("comment", "sr-ic-sm")}</span>` +
        `<span class="sr-kpi-val">${esc(awaitingResp)}</span>` +
        `<span class="sr-kpi-sub">Needs admin reply</span>` +
        `</button>` +
        `</div>`;

      kpiBox.querySelectorAll("[data-ov-go]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const dest = btn.dataset.ovGo;
          if (dest === "issues-open") {
            NS.resetFilters();
            NS.state.source = "github";
            NS.state.filters.state = "open";
            NS.switchTab("issues");
          } else if (dest === "issues-closed") {
            NS.resetFilters();
            NS.state.source = "github";
            NS.state.filters.state = "closed";
            NS.switchTab("issues");
          } else if (dest === "issues-critical") {
            NS.resetFilters();
            NS.state.source = "github";
            NS.state.filters.state = "open";
            NS.state.filters.labels = ["critical"];
            NS.switchTab("issues");
          } else if (dest === "crashes") {
            NS.state.source = "crashes";
            NS.switchTab("issues");
          } else if (dest === "tickets" || dest === "tickets-awaiting") {
            NS.state.source = "tickets";
            NS.state.ticketFilters.status =
              dest === "tickets-awaiting" ? "open" : "";
            NS.switchTab("issues");
          }
        });
      });
    }

    function loadDbSection() {
      return NS.api
        .getStats()
        .then((res) => {
          if (!NS.isCurrent(gen)) return;
          dbStats = res;
          dbErr = null;
          updateKpis();

          trendsBox.innerHTML =
            `<div class="sr-card-head"><h3>${ic("chart")} 14-day Reliability & Report Trend</h3>` +
            `<span class="sr-muted">${res.total} private tickets · ${res.crashes?.groups || 0} crash groups</span></div>` +
            renderTrendsChart(res.trends);

          const recentTickets = res.recent_tickets || [];
          const actList = ghData?.recent_activity || [];
          renderActivityAndReports(recentTickets, actList);
        })
        .catch((err) => {
          if (!NS.isCurrent(gen)) return;
          dbErr = err;
          updateKpis();
          trendsBox.innerHTML =
            `<div class="sr-card-head"><h3>${ic("chart")} 14-day Reliability & Report Trend</h3></div>` +
            NS.ui.errorBanner(
              err.message || "Failed to load database stats",
              "retry-overview-db",
            );
          ticketsBox.innerHTML =
            `<div class="sr-card-head"><h3>${ic("inbox")} User Reports & Activity</h3></div>` +
            NS.ui.errorBanner(
              err.message || "Failed to load user reports",
              "retry-overview-db",
            );
        });
    }

    function renderActivityAndReports(recentTickets, ghActivity) {
      if (!NS.isCurrent(gen)) return;
      const ticketsHtml = recentTickets.length
        ? recentTickets
            .slice(0, 5)
            .map(
              (t) =>
                `<div class="sr-list-item">` +
                `<div class="sr-list-main">` +
                `<button type="button" class="sr-link-btn" data-ov-ticket="${esc(t.id)}">${esc(t.title)}</button>` +
                `<span class="sr-muted">${esc(t.category)} · ${NS.ui.relTime(t.created_at)}</span>` +
                `</div>` +
                NS.ui.badge(
                  t.status.replace("_", " "),
                  t.status === "open"
                    ? "open"
                    : t.status === "closed" || t.status === "resolved"
                      ? "closed"
                      : "warn",
                ) +
                `</div>`,
            )
            .join("")
        : `<div class="sr-muted" style="padding:8px 0">No open private user reports.</div>`;

      const actHtml = ghActivity.length
        ? `<div style="margin-top:12px;padding-top:12px;border-top:1px solid var(--sr-border)">` +
          `<div class="sr-muted" style="font-weight:700;margin-bottom:6px">Recent GitHub Events</div>` +
          ghActivity
            .slice(0, 5)
            .map(
              (ev) =>
                `<div class="sr-list-item">` +
                `<div class="sr-list-main">` +
                `<button type="button" class="sr-link-btn" data-ov-issue="${ev.issue_number}">#${ev.issue_number} ${esc(ev.issue_title || "Issue event")}</button>` +
                `<span class="sr-muted">${esc(ev.actor || "system")} · ${esc(ev.event)}${ev.label ? ` (${esc(ev.label)})` : ""} · ${NS.ui.relTime(ev.created_at)}</span>` +
                `</div>` +
                `</div>`,
            )
            .join("") +
          `</div>`
        : "";

      ticketsBox.innerHTML =
        `<div class="sr-card-head"><h3>${ic("inbox")} User Reports & Activity</h3>` +
        `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-ov-go-tickets>View queue</button></div>` +
        `<div class="sr-row-list">${ticketsHtml}</div>${actHtml}`;

      ticketsBox
        .querySelector("[data-ov-go-tickets]")
        ?.addEventListener("click", () => {
          NS.state.source = "tickets";
          NS.switchTab("issues");
        });
      ticketsBox.querySelectorAll("[data-ov-ticket]").forEach((b) => {
        b.addEventListener("click", () =>
          NS.openTicketDetail(b.dataset.ovTicket),
        );
      });
      ticketsBox.querySelectorAll("[data-ov-issue]").forEach((b) => {
        b.addEventListener("click", () =>
          NS.openIssueDetail(Number(b.dataset.ovIssue)),
        );
      });
    }

    function loadGithubSection() {
      return NS.api
        .getGithubOverview()
        .then((res) => {
          if (!NS.isCurrent(gen)) return;
          ghData = res;
          ghErr = null;
          if (NS.state.counts) {
            NS.state.counts.open = res.open_count;
            NS.state.counts.closed = res.closed_count;
          }
          updateKpis();

          const sampleNote =
            res.open_count > res.sampled_open_count
              ? `Based on latest ${res.sampled_open_count} of ${res.open_count} open issues`
              : "";
          const catEntries = Object.entries(res.by_category || {}).map(
            ([k, v]) => [k, v],
          );
          const platEntries = Object.entries(res.by_platform || {}).map(
            ([k, v]) => [k, v],
          );

          distBox.innerHTML =
            `<div class="sr-card-head"><h3>${ic("tag")} Open Issues Breakdown</h3>` +
            `<span class="sr-muted">${res.sampled_open_count} active issues</span></div>` +
            `<div style="display:grid;gap:14px">` +
            `<div><div class="sr-muted" style="font-weight:700;margin-bottom:6px">By Category</div>` +
            renderDistributionBars(
              "Category",
              catEntries,
              () => "var(--sr-accent)",
            ) +
            `</div>` +
            `<div><div class="sr-muted" style="font-weight:700;margin-bottom:6px">By Platform</div>` +
            renderDistributionBars(
              "Platform",
              platEntries,
              (n) =>
                n === "ios"
                  ? "var(--sr-closed)"
                  : n === "android"
                    ? "var(--sr-open)"
                    : "var(--sr-neutral)",
              sampleNote,
            ) +
            `</div>` +
            `</div>`;

          const rec = res.recent_issues || [];
          issuesBox.innerHTML =
            `<div class="sr-card-head"><h3>${ic("issue-open")} Recently Updated Issues</h3>` +
            `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-ov-all-issues>All issues</button></div>` +
            (rec.length
              ? `<div class="sr-row-list">` +
                rec
                  .map(
                    (it) =>
                      `<div class="sr-list-item">` +
                      `<div class="sr-list-main">` +
                      `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">` +
                      `<button type="button" class="sr-link-btn" data-ov-issue="${it.number}">${esc(it.title)}</button>` +
                      (it.labels || [])
                        .slice(0, 3)
                        .map((l) => NS.ui.labelChip(l))
                        .join("") +
                      `</div>` +
                      `<span class="sr-muted sr-num">#${it.number} · updated ${NS.ui.relTime(it.updated_at)} · ${it.comments || 0} comments</span>` +
                      `</div>` +
                      `<div class="sr-avatar-stack">${(it.assignees || [])
                        .slice(0, 3)
                        .map((u) => NS.ui.avatar(u))
                        .join("")}</div>` +
                      `</div>`,
                  )
                  .join("") +
                `</div>`
              : NS.ui.emptyState(
                  "No open repository issues",
                  "Create an issue to begin tracking.",
                  "",
                  "issue-open",
                ));

          issuesBox
            .querySelector("[data-ov-all-issues]")
            ?.addEventListener("click", () => {
              NS.state.source = "github";
              NS.switchTab("issues");
            });
          issuesBox.querySelectorAll("[data-ov-issue]").forEach((b) => {
            b.addEventListener("click", () =>
              NS.openIssueDetail(Number(b.dataset.ovIssue)),
            );
          });

          const h = res.health || {};
          const rl = h.rate_limit || {};
          healthBox.innerHTML =
            `<div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">` +
            `<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">` +
            NS.ui.badge("GitHub App Connected", "open", "shield") +
            `<strong class="sr-mono">${esc(h.owner || "")}/${esc(h.repo || "")}</strong>` +
            (rl.limit != null
              ? `<span class="sr-muted sr-num">API rate limit: ${rl.remaining}/${rl.limit} remaining</span>`
              : "") +
            `</div>` +
            `<button type="button" class="sr-btn sr-btn-sm" data-ov-settings>${ic("settings", "sr-ic-sm")} Integration settings</button>` +
            `</div>`;
          healthBox
            .querySelector("[data-ov-settings]")
            ?.addEventListener("click", () => NS.switchTab("settings"));

          renderActivityAndReports(
            dbStats?.recent_tickets || [],
            res.recent_activity || [],
          );
        })
        .catch((err) => {
          if (!NS.isCurrent(gen)) return;
          ghErr = err;
          updateKpis();
          distBox.innerHTML =
            `<div class="sr-card-head"><h3>${ic("tag")} Issue Distribution</h3></div>` +
            NS.ui.errorBanner(
              err.message || "GitHub unreachable",
              "retry-overview-gh",
            );
          issuesBox.innerHTML =
            `<div class="sr-card-head"><h3>${ic("issue-open")} Recently Updated Issues</h3></div>` +
            NS.ui.errorBanner(
              err.message || "GitHub unreachable",
              "retry-overview-gh",
            );
          healthBox.innerHTML = NS.ui.errorBanner(
            `GitHub integration error: ${err.message || "Disconnected"}`,
            "retry-overview-gh",
          );
        });
    }

    host.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-sr-act]");
      if (!btn) return;
      if (btn.dataset.srAct === "retry-overview-db") loadDbSection();
      else if (btn.dataset.srAct === "retry-overview-gh") loadGithubSection();
    });

    await Promise.allSettled([loadDbSection(), loadGithubSection()]);
  }

  NS.overview = { render };
})(typeof window !== "undefined" ? window : globalThis);
