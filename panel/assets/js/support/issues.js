/* Nazar-e-Aalam — Issues, User Reports, Crash Groups & Issue Composer */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});

  const ISSUE_TYPES = [
    {
      value: "bug",
      label: "Bug",
      desc: "An unexpected problem or behavior",
      color: "d73a4a",
    },
    {
      value: "enhancement",
      label: "Feature",
      desc: "A request, idea, or new functionality",
      color: "0e8a16",
    },
    {
      value: "content-correction",
      label: "Content Correction",
      desc: "Quran, dua, dhikr, or prayer accuracy",
      color: "fbca04",
    },
    {
      value: "crash-report",
      label: "Crash Report",
      desc: "Application crash or stack trace",
      color: "b60205",
    },
    {
      value: "other",
      label: "Task / Other",
      desc: "General support task or inquiry",
      color: "6e7781",
    },
  ];

  const PLATFORMS = [
    {
      value: "android",
      label: "Android",
      desc: "Android mobile client",
      color: "3ddc84",
    },
    {
      value: "ios",
      label: "iOS",
      desc: "iOS / iPadOS client",
      color: "0a84ff",
    },
  ];

  const CHANNELS = [
    {
      value: "production",
      label: "Production",
      desc: "Live store release",
      color: "0052cc",
    },
    {
      value: "development",
      label: "Development",
      desc: "Staging / QA build",
      color: "d93f0b",
    },
  ];

  const SORT_OPTIONS = [
    { value: "created:desc", label: "Newest" },
    { value: "created:asc", label: "Oldest" },
    { value: "updated:desc", label: "Recently updated" },
    { value: "comments:desc", label: "Most commented" },
  ];

  const AUTO_LABEL_COLORS = {
    bug: "d73a4a",
    enhancement: "0e8a16",
    "content-correction": "fbca04",
    "crash-report": "b60205",
    other: "6e7781",
    android: "3ddc84",
    ios: "0a84ff",
    production: "0052cc",
    development: "d93f0b",
    critical: "b60205",
    "high-priority": "d93f0b",
    "user-report": "1d76db",
    automated: "6e7781",
  };

  function computePreviewLabels({
    category,
    platform,
    release_channel,
    severity,
    explicit,
  }) {
    const catMap = {
      bug: "bug",
      feature: "enhancement",
      content: "content-correction",
      other: "other",
      crash: "crash-report",
    };
    const out = [];
    const add = (n) => {
      if (n && !out.includes(n)) out.push(n);
    };
    add(catMap[category]);
    add(platform);
    add(release_channel);
    add(severity);
    (explicit || []).forEach(add);
    return out;
  }

  function renderFilterChips() {
    const f = NS.state.filters;
    const chips = [];
    if (f.q) chips.push({ key: "q", label: `Search: "${f.q}"` });
    f.labels.forEach((l) =>
      chips.push({ key: "label", val: l, label: `label:${l}` }),
    );
    if (f.author) chips.push({ key: "author", label: `author:${f.author}` });
    if (f.assignee)
      chips.push({ key: "assignee", label: `assignee:${f.assignee}` });
    if (f.milestone)
      chips.push({
        key: "milestone",
        label: `milestone:${f.milestone === "none" ? "none" : "#" + f.milestone}`,
      });
    if (f.issue_type)
      chips.push({ key: "issue_type", label: `type:${f.issue_type}` });
    if (f.platform)
      chips.push({ key: "platform", label: `platform:${f.platform}` });
    if (f.channel)
      chips.push({ key: "channel", label: `channel:${f.channel}` });
    if (!chips.length) return "";
    return (
      `<div class="sr-active-filters">` +
      chips
        .map(
          (c) =>
            `<span class="sr-filter-chip">${NS.esc(c.label)}` +
            `<button type="button" data-chip-key="${NS.esc(c.key)}" data-chip-val="${NS.esc(c.val || "")}" aria-label="Remove filter">${NS.ui.ic("x", "sr-ic-sm")}</button></span>`,
        )
        .join("") +
      `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-clear-filters>Clear filters</button>` +
      `</div>`
    );
  }

  function issueStateIcon(it) {
    if (it.state === "open") {
      return `<span class="sr-issue-state-ic is-open" title="Open">${NS.ui.ic("issue-open")}</span>`;
    }
    if (it.state_reason === "not_planned") {
      return `<span class="sr-issue-state-ic is-not-planned" title="Closed as not planned">${NS.ui.ic("issue-skip")}</span>`;
    }
    return `<span class="sr-issue-state-ic is-closed" title="Closed">${NS.ui.ic("issue-closed")}</span>`;
  }

  async function renderGithubIssues(bodyEl, gen) {
    const ic = NS.ui.ic;
    const esc = NS.esc;
    const f = NS.state.filters;
    NS.syncUrl("replace");
    const canBulk =
      NS.perm("support:close") ||
      NS.perm("support:write") ||
      NS.perm("support:labels");

    bodyEl.innerHTML =
      `<div class="sr-toolbar">` +
      `<div class="sr-search-wrap">` +
      `${ic("search", "sr-ic-sm")}` +
      `<input type="search" id="sr-issue-search" class="sr-input" value="${esc(f.q)}" placeholder="Search repository issues (title, body, #number)…" aria-label="Search repository issues">` +
      (f.q
        ? `<button type="button" class="sr-search-clear" id="sr-search-clear" aria-label="Clear search">${ic("x", "sr-ic-sm")}</button>`
        : `<span class="sr-kbd">/</span>`) +
      `</div>` +
      `<button type="button" class="sr-btn" data-nav-tab="labels">${ic("tag", "sr-ic-sm")} Labels</button>` +
      `</div>` +
      renderFilterChips() +
      `<div class="sr-list-box">` +
      `<div class="sr-list-head">` +
      `<div class="sr-list-states">` +
      (canBulk
        ? `<input type="checkbox" class="sr-check-all" id="sr-select-all" aria-label="Select all visible issues">`
        : "") +
      `<button type="button" class="sr-state-tab ${f.state === "open" ? "is-active" : ""}" data-state="open">${ic("issue-open", "sr-ic-sm")} Open <span class="sr-num" id="sr-open-count">${NS.state.counts.open ?? ""}</span></button>` +
      `<button type="button" class="sr-state-tab ${f.state === "closed" ? "is-active" : ""}" data-state="closed">${ic("issue-closed", "sr-ic-sm")} Closed <span class="sr-num" id="sr-closed-count">${NS.state.counts.closed ?? ""}</span></button>` +
      `<button type="button" class="sr-state-tab ${f.state === "all" ? "is-active" : ""}" data-state="all">All</button>` +
      `</div>` +
      `<div class="sr-filter-bar">` +
      `<button type="button" class="sr-filter-trigger ${f.author ? "has-val" : ""}" data-filter-pop="author">Author ${ic("chevron-down", "sr-ic-sm")}</button>` +
      `<button type="button" class="sr-filter-trigger ${f.labels.length ? "has-val" : ""}" data-filter-pop="labels">Labels${f.labels.length ? ` (${f.labels.length})` : ""} ${ic("chevron-down", "sr-ic-sm")}</button>` +
      `<button type="button" class="sr-filter-trigger ${f.milestone ? "has-val" : ""}" data-filter-pop="milestone">Milestones ${ic("chevron-down", "sr-ic-sm")}</button>` +
      `<button type="button" class="sr-filter-trigger ${f.assignee ? "has-val" : ""}" data-filter-pop="assignee">Assignees ${ic("chevron-down", "sr-ic-sm")}</button>` +
      `<button type="button" class="sr-filter-trigger ${f.issue_type ? "has-val" : ""}" data-filter-pop="issue_type">Types ${ic("chevron-down", "sr-ic-sm")}</button>` +
      `<button type="button" class="sr-filter-trigger ${f.platform ? "has-val" : ""}" data-filter-pop="platform">Platform ${ic("chevron-down", "sr-ic-sm")}</button>` +
      `<button type="button" class="sr-filter-trigger ${f.channel ? "has-val" : ""}" data-filter-pop="channel">Channel ${ic("chevron-down", "sr-ic-sm")}</button>` +
      `<button type="button" class="sr-filter-trigger" data-filter-pop="sort">Sort ${ic("chevron-down", "sr-ic-sm")}</button>` +
      `</div>` +
      `</div>` +
      `<div id="sr-bulk-host" hidden></div>` +
      `<div id="sr-issues-rows">${NS.ui.issueRowsSkeleton(7)}</div>` +
      `</div>` +
      `<div class="sr-pagination" id="sr-issues-pager"></div>`;

    let currentItems = [];
    const rowsEl = bodyEl.querySelector("#sr-issues-rows");
    const pagerEl = bodyEl.querySelector("#sr-issues-pager");
    const bulkHost = bodyEl.querySelector("#sr-bulk-host");
    const selectAllEl = bodyEl.querySelector("#sr-select-all");
    const searchEl = bodyEl.querySelector("#sr-issue-search");

    function updateBulkBar() {
      const selCount = NS.state.selected.size;
      if (selectAllEl) {
        const visibleNums = currentItems.map((x) => x.number);
        selectAllEl.checked =
          visibleNums.length > 0 &&
          visibleNums.every((n) => NS.state.selected.has(n));
        selectAllEl.indeterminate = selCount > 0 && !selectAllEl.checked;
      }
      if (!canBulk || selCount === 0) {
        bulkHost.hidden = true;
        bulkHost.innerHTML = "";
        return;
      }
      bulkHost.hidden = false;
      bulkHost.innerHTML =
        `<div class="sr-bulk-bar">` +
        `<div style="display:flex;align-items:center;gap:10px">` +
        `<strong class="sr-num">${selCount} selected</strong>` +
        `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-bulk-clear>Deselect all</button>` +
        `</div>` +
        `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">` +
        (NS.perm("support:write") || NS.perm("support:labels")
          ? `<button type="button" class="sr-btn sr-btn-sm" data-bulk-labels>Add labels ${ic("chevron-down", "sr-ic-sm")}</button>`
          : "") +
        (NS.perm("support:close")
          ? `<button type="button" class="sr-btn sr-btn-sm" data-bulk-act="close">Close completed</button>` +
            `<button type="button" class="sr-btn sr-btn-sm" data-bulk-act="not_planned">Close not planned</button>` +
            `<button type="button" class="sr-btn sr-btn-sm" data-bulk-act="reopen">Reopen</button>`
          : "") +
        `</div>` +
        `</div>`;

      bulkHost
        .querySelector("[data-bulk-clear]")
        ?.addEventListener("click", () => {
          NS.state.selected.clear();
          rowsEl.querySelectorAll("[data-row-check]").forEach((cb) => {
            cb.checked = false;
            cb.closest(".sr-issue-row")?.classList.remove("is-selected");
          });
          updateBulkBar();
        });

      bulkHost
        .querySelector("[data-bulk-labels]")
        ?.addEventListener("click", async (e) => {
          const anchor = e.currentTarget;
          try {
            const allLabels = await NS.api.getAllLabels();
            NS.ui.openPopover({
              anchor,
              title: "Add labels to selected",
              items: allLabels.map((l) => ({
                value: l.name,
                label: l.name,
                desc: l.description || "",
                color: l.color,
              })),
              selected: [],
              multi: true,
              async onApply(chosen) {
                if (!chosen.length) return;
                await runBulk("add_labels", chosen);
              },
            });
          } catch (err) {
            NS.toast(err.message || "Could not load labels", true);
          }
        });

      bulkHost.querySelectorAll("[data-bulk-act]").forEach((btn) => {
        btn.addEventListener("click", () => runBulk(btn.dataset.bulkAct, []));
      });
    }

    async function runBulk(action, labels) {
      const numbers = Array.from(NS.state.selected);
      if (!numbers.length) return;
      try {
        const res = await NS.api.bulkIssues({ numbers, action, labels });
        const okCount = (res.succeeded || []).length;
        const failCount = (res.failed || []).length;
        if (okCount) {
          NS.toast(
            `Updated ${okCount} issue${okCount === 1 ? "" : "s"}${failCount ? ` (${failCount} failed)` : ""}`,
          );
        } else if (failCount) {
          NS.toast(res.failed[0].error || "Bulk update failed", true);
        }
        NS.state.selected.clear();
        await fetchList();
      } catch (err) {
        NS.toast(err.message || "Bulk update failed", true);
      }
    }

    async function fetchList() {
      rowsEl.innerHTML = NS.ui.issueRowsSkeleton(7);
      try {
        const res = await NS.api.listIssues({
          state: f.state,
          page: NS.state.page,
          per_page: NS.state.per_page,
          q: f.q,
          labels: f.labels,
          assignee: f.assignee,
          author: f.author,
          milestone: f.milestone,
          platform: f.platform,
          channel: f.channel,
          issue_type: f.issue_type,
          sort: f.sort,
          direction: f.direction,
        });
        if (!NS.isCurrent(gen)) return;

        currentItems = res.items || [];
        if (res.open_count != null) {
          NS.state.counts.open = res.open_count;
          const el = bodyEl.querySelector("#sr-open-count");
          if (el) el.textContent = res.open_count;
        }
        if (res.closed_count != null) {
          NS.state.counts.closed = res.closed_count;
          const el = bodyEl.querySelector("#sr-closed-count");
          if (el) el.textContent = res.closed_count;
        }

        if (!currentItems.length) {
          const hasFilters = NS.activeFilterCount() > 0;
          rowsEl.innerHTML = NS.ui.emptyState(
            hasFilters
              ? "No issues match your filters"
              : `No ${f.state} issues`,
            hasFilters
              ? "Try adjusting search terms or clearing active filters."
              : "Repository issues reported from admin or sync appear here.",
            hasFilters
              ? `<button type="button" class="sr-btn" id="sr-empty-clear">Clear filters</button>`
              : "",
            "issue-open",
          );
          rowsEl
            .querySelector("#sr-empty-clear")
            ?.addEventListener("click", () => {
              NS.resetFilters();
              renderGithubIssues(bodyEl, gen);
            });
        } else {
          rowsEl.innerHTML = currentItems
            .map((it) => {
              const checked = NS.state.selected.has(it.number);
              const subBits = [`#${it.number}`];
              if (it.state === "closed" && it.closed_at) {
                subBits.push(`closed ${NS.ui.relTime(it.closed_at)}`);
              } else {
                subBits.push(
                  `opened ${NS.ui.relTime(it.created_at)} by ${it.user?.login || "unknown"}`,
                );
              }
              if (it.milestone?.title) {
                subBits.push(
                  `${ic("milestone", "sr-ic-sm")} ${esc(it.milestone.title)}`,
                );
              }
              return (
                `<div class="sr-issue-row ${canBulk ? "" : "no-check"} ${checked ? "is-selected" : ""}">` +
                (canBulk
                  ? `<input type="checkbox" data-row-check="${it.number}" ${checked ? "checked" : ""} aria-label="Select issue #${it.number}">`
                  : "") +
                issueStateIcon(it) +
                `<div class="sr-issue-body">` +
                `<div class="sr-issue-title-line">` +
                (it.pinned
                  ? `<span title="Pinned issue" style="color:var(--sr-accent)">${ic("pin", "sr-ic-sm")}</span>`
                  : "") +
                `<button type="button" class="sr-issue-title" data-open-issue="${it.number}">${esc(it.title)}</button>` +
                `<span class="sr-issue-labels">${(it.labels || []).map((l) => NS.ui.labelChip(l)).join("")}</span>` +
                `</div>` +
                `<div class="sr-issue-sub">${subBits.join(" · ")}</div>` +
                `</div>` +
                `<div class="sr-issue-right">` +
                `<div class="sr-avatar-stack">${(it.assignees || [])
                  .slice(0, 3)
                  .map((u) => NS.ui.avatar(u))
                  .join("")}</div>` +
                (it.comments > 0
                  ? `<span class="sr-comment-pill" title="${it.comments} comments">${ic("comment", "sr-ic-sm")} ${it.comments}</span>`
                  : "") +
                `</div>` +
                `</div>`
              );
            })
            .join("");
        }

        pagerEl.innerHTML =
          `<div class="sr-muted sr-num">Page ${res.page || NS.state.page} · showing ${currentItems.length} issues</div>` +
          `<div style="display:flex;align-items:center;gap:6px">` +
          `<button type="button" class="sr-btn sr-btn-sm" id="sr-pg-prev" ${NS.state.page <= 1 ? "disabled" : ""}>${ic("chevron-left", "sr-ic-sm")} Previous</button>` +
          `<button type="button" class="sr-btn sr-btn-sm" id="sr-pg-next" ${!res.has_more ? "disabled" : ""}>Next ${ic("chevron-right", "sr-ic-sm")}</button>` +
          `</div>`;

        pagerEl.querySelector("#sr-pg-prev")?.addEventListener("click", () => {
          if (NS.state.page > 1) {
            NS.state.page -= 1;
            fetchList();
          }
        });
        pagerEl.querySelector("#sr-pg-next")?.addEventListener("click", () => {
          if (res.has_more) {
            NS.state.page += 1;
            fetchList();
          }
        });

        updateBulkBar();
        if (NS.state.scrollY > 0) {
          const y = NS.state.scrollY;
          NS.state.scrollY = 0;
          requestAnimationFrame(() => window.scrollTo(0, y));
        }
      } catch (err) {
        if (!NS.isCurrent(gen) || err.name === "AbortError") return;
        rowsEl.innerHTML = `<div style="padding:16px">${NS.ui.errorBanner(err.message || "Failed to load issues", "retry-issues")}</div>`;
      }
    }

    rowsEl.addEventListener("click", (e) => {
      const titleBtn = e.target.closest("[data-open-issue]");
      if (titleBtn) {
        NS.state.scrollY = window.scrollY || 0;
        NS.openIssueDetail(Number(titleBtn.dataset.openIssue));
        return;
      }
      if (e.target.closest("[data-sr-act='retry-issues']")) {
        fetchList();
      }
    });

    rowsEl.addEventListener("change", (e) => {
      const cb = e.target.closest("[data-row-check]");
      if (!cb) return;
      const num = Number(cb.dataset.rowCheck);
      if (cb.checked) NS.state.selected.add(num);
      else NS.state.selected.delete(num);
      cb.closest(".sr-issue-row")?.classList.toggle("is-selected", cb.checked);
      updateBulkBar();
    });

    if (selectAllEl) {
      selectAllEl.addEventListener("change", () => {
        currentItems.forEach((it) => {
          if (selectAllEl.checked) NS.state.selected.add(it.number);
          else NS.state.selected.delete(it.number);
        });
        rowsEl.querySelectorAll("[data-row-check]").forEach((cb) => {
          cb.checked = selectAllEl.checked;
          cb.closest(".sr-issue-row")?.classList.toggle(
            "is-selected",
            cb.checked,
          );
        });
        updateBulkBar();
      });
    }

    let searchTimer = null;
    searchEl.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        f.q = searchEl.value.trim();
        NS.state.page = 1;
        renderGithubIssues(bodyEl, gen);
      }, 320);
    });
    searchEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        clearTimeout(searchTimer);
        f.q = searchEl.value.trim();
        NS.state.page = 1;
        renderGithubIssues(bodyEl, gen);
      }
    });
    bodyEl.querySelector("#sr-search-clear")?.addEventListener("click", () => {
      f.q = "";
      NS.state.page = 1;
      renderGithubIssues(bodyEl, gen);
    });

    bodyEl.querySelectorAll("[data-nav-tab]").forEach((b) => {
      b.addEventListener("click", () => NS.switchTab(b.dataset.navTab));
    });

    bodyEl.querySelectorAll("[data-state]").forEach((b) => {
      b.addEventListener("click", () => {
        f.state = b.dataset.state;
        NS.state.page = 1;
        NS.state.selected.clear();
        renderGithubIssues(bodyEl, gen);
      });
    });

    bodyEl
      .querySelector("[data-clear-filters]")
      ?.addEventListener("click", () => {
        NS.resetFilters();
        renderGithubIssues(bodyEl, gen);
      });
    bodyEl.querySelectorAll("[data-chip-key]").forEach((b) => {
      b.addEventListener("click", () => {
        const key = b.dataset.chipKey;
        const val = b.dataset.chipVal;
        if (key === "label") f.labels = f.labels.filter((x) => x !== val);
        else f[key] = "";
        NS.state.page = 1;
        renderGithubIssues(bodyEl, gen);
      });
    });

    bodyEl.querySelectorAll("[data-filter-pop]").forEach((trigger) => {
      trigger.addEventListener("click", async () => {
        const kind = trigger.dataset.filterPop;
        if (kind === "labels") {
          try {
            const labels = await NS.api.getAllLabels();
            NS.ui.openPopover({
              anchor: trigger,
              title: "Select labels",
              subtitle: "Use labels to organize and filter issues",
              items: labels.map((l) => ({
                value: l.name,
                label: l.name,
                desc: l.description || "",
                color: l.color,
              })),
              selected: f.labels,
              multi: true,
              onChange(vals) {
                f.labels = vals;
              },
              onClose() {
                NS.state.page = 1;
                renderGithubIssues(bodyEl, gen);
              },
            });
          } catch (err) {
            NS.toast(err.message || "Failed to load labels", true);
          }
        } else if (kind === "assignee") {
          try {
            const users = await NS.api.getAllAssignees();
            const items = [
              {
                value: "none",
                label: "Unassigned",
                desc: "Issues without assignees",
              },
              ...users.map((u) => ({
                value: u.login,
                label: u.login,
                avatar: u,
              })),
            ];
            NS.ui.openPopover({
              anchor: trigger,
              title: "Filter by assignee",
              items,
              selected: f.assignee ? [f.assignee] : [],
              onChange(val) {
                f.assignee = val;
                NS.state.page = 1;
                renderGithubIssues(bodyEl, gen);
              },
            });
          } catch (err) {
            NS.toast(err.message || "Failed to load assignees", true);
          }
        } else if (kind === "author") {
          try {
            const users = await NS.api.getAllAssignees();
            const knownAuthors = Array.from(
              new Set([
                ...users.map((u) => u.login),
                ...currentItems.map((it) => it.user?.login).filter(Boolean),
              ]),
            );
            NS.ui.openPopover({
              anchor: trigger,
              title: "Filter by author",
              items: knownAuthors.map((login) => ({
                value: login,
                label: login,
              })),
              selected: f.author ? [f.author] : [],
              onChange(val) {
                f.author = val;
                NS.state.page = 1;
                renderGithubIssues(bodyEl, gen);
              },
            });
          } catch (err) {
            NS.toast(err.message || "Failed to load authors", true);
          }
        } else if (kind === "milestone") {
          try {
            const miles = await NS.api.getAllMilestones();
            const items = [
              { value: "none", label: "No milestone" },
              ...miles.map((m) => ({
                value: String(m.number),
                label: m.title,
                desc: `${m.open_issues || 0} open · ${m.closed_issues || 0} closed`,
              })),
            ];
            NS.ui.openPopover({
              anchor: trigger,
              title: "Filter by milestone",
              items,
              selected: f.milestone ? [f.milestone] : [],
              onChange(val) {
                f.milestone = val;
                NS.state.page = 1;
                renderGithubIssues(bodyEl, gen);
              },
            });
          } catch (err) {
            NS.toast(err.message || "Failed to load milestones", true);
          }
        } else if (kind === "issue_type") {
          NS.ui.openPopover({
            anchor: trigger,
            title: "Filter by issue type",
            items: ISSUE_TYPES,
            selected: f.issue_type ? [f.issue_type] : [],
            onChange(val) {
              f.issue_type = val;
              NS.state.page = 1;
              renderGithubIssues(bodyEl, gen);
            },
          });
        } else if (kind === "platform") {
          NS.ui.openPopover({
            anchor: trigger,
            title: "Filter by platform",
            items: PLATFORMS,
            searchable: false,
            selected: f.platform ? [f.platform] : [],
            onChange(val) {
              f.platform = val;
              NS.state.page = 1;
              renderGithubIssues(bodyEl, gen);
            },
          });
        } else if (kind === "channel") {
          NS.ui.openPopover({
            anchor: trigger,
            title: "Filter by release channel",
            items: CHANNELS,
            searchable: false,
            selected: f.channel ? [f.channel] : [],
            onChange(val) {
              f.channel = val;
              NS.state.page = 1;
              renderGithubIssues(bodyEl, gen);
            },
          });
        } else if (kind === "sort") {
          NS.ui.openPopover({
            anchor: trigger,
            title: "Sort by",
            items: SORT_OPTIONS,
            searchable: false,
            selected: [`${f.sort}:${f.direction}`],
            onChange(val) {
              if (!val) return;
              const [s, d] = val.split(":");
              f.sort = s || "created";
              f.direction = d || "desc";
              NS.state.page = 1;
              renderGithubIssues(bodyEl, gen);
            },
          });
        }
      });
    });

    await fetchList();
  }

  async function renderTickets(bodyEl, gen) {
    const ic = NS.ui.ic;
    const esc = NS.esc;
    const tf = NS.state.ticketFilters;

    bodyEl.innerHTML =
      `<div class="sr-toolbar">` +
      `<div class="sr-search-wrap">` +
      `${ic("search", "sr-ic-sm")}` +
      `<input type="search" id="sr-tkt-search" class="sr-input" value="${esc(tf.q)}" placeholder="Search private user reports…" aria-label="Search private user reports">` +
      `</div>` +
      `<select class="sr-select" id="sr-tkt-status" style="width:auto;min-width:150px" aria-label="Ticket status">` +
      `<option value="">All statuses</option>` +
      `<option value="open" ${tf.status === "open" ? "selected" : ""}>Open</option>` +
      `<option value="in_review" ${tf.status === "in_review" ? "selected" : ""}>In review</option>` +
      `<option value="awaiting_user" ${tf.status === "awaiting_user" ? "selected" : ""}>Awaiting user</option>` +
      `<option value="resolved" ${tf.status === "resolved" ? "selected" : ""}>Resolved</option>` +
      `<option value="closed" ${tf.status === "closed" ? "selected" : ""}>Closed</option>` +
      `</select>` +
      `<select class="sr-select" id="sr-tkt-cat" style="width:auto;min-width:140px" aria-label="Ticket category">` +
      `<option value="">All categories</option>` +
      `<option value="bug" ${tf.category === "bug" ? "selected" : ""}>Bug</option>` +
      `<option value="feature" ${tf.category === "feature" ? "selected" : ""}>Feature</option>` +
      `<option value="content" ${tf.category === "content" ? "selected" : ""}>Content</option>` +
      `<option value="other" ${tf.category === "other" ? "selected" : ""}>Other</option>` +
      `</select>` +
      `</div>` +
      `<div class="sr-list-box" id="sr-tkt-rows">${NS.ui.issueRowsSkeleton(6)}</div>` +
      `<div class="sr-pagination" id="sr-tkt-pager"></div>`;

    const rowsEl = bodyEl.querySelector("#sr-tkt-rows");
    const pagerEl = bodyEl.querySelector("#sr-tkt-pager");

    async function load() {
      rowsEl.innerHTML = NS.ui.issueRowsSkeleton(6);
      try {
        const skip = (tf.page - 1) * tf.per_page;
        const res = await NS.api.listTickets({
          skip,
          limit: tf.per_page,
          status: tf.status,
          category: tf.category,
          q: tf.q,
        });
        if (!NS.isCurrent(gen)) return;
        const items = res.items || [];
        if (!items.length) {
          rowsEl.innerHTML = NS.ui.emptyState(
            "No private user reports",
            "User-submitted reports from the mobile app appear here.",
            "",
            "inbox",
          );
          pagerEl.innerHTML = "";
          return;
        }
        rowsEl.innerHTML = items
          .map((t) => {
            const variant =
              t.status === "open"
                ? "open"
                : t.status === "closed" || t.status === "resolved"
                  ? "closed"
                  : "warn";
            return (
              `<div class="sr-issue-row no-check">` +
              `<span class="sr-issue-state-ic ${t.status === "closed" || t.status === "resolved" ? "is-closed" : "is-open"}">${ic(t.status === "closed" || t.status === "resolved" ? "issue-closed" : "issue-open")}</span>` +
              `<div class="sr-issue-body">` +
              `<div class="sr-issue-title-line">` +
              `<button type="button" class="sr-issue-title" data-open-ticket="${esc(t.id)}">${esc(t.title)}</button>` +
              NS.ui.badge(t.status.replace("_", " "), variant) +
              (t.awaiting_response
                ? NS.ui.badge("Needs reply", "danger")
                : "") +
              (t.github_number
                ? `<span class="sr-badge sr-badge-neutral sr-mono">#${t.github_number}</span>`
                : "") +
              `</div>` +
              `<div class="sr-issue-sub">` +
              `${esc(t.category)} · created ${NS.ui.relTime(t.created_at)} · ${t.message_count ?? 0} messages` +
              `</div>` +
              `</div>` +
              `<div class="sr-issue-right">` +
              `<button type="button" class="sr-btn sr-btn-sm" data-open-ticket="${esc(t.id)}">Open</button>` +
              `</div>` +
              `</div>`
            );
          })
          .join("");

        const total = res.total || 0;
        const maxPage = Math.max(1, Math.ceil(total / tf.per_page));
        pagerEl.innerHTML =
          `<span class="sr-muted sr-num">Showing ${items.length} of ${total} reports (Page ${tf.page}/${maxPage})</span>` +
          `<div style="display:flex;gap:6px">` +
          `<button type="button" class="sr-btn sr-btn-sm" id="sr-tp-prev" ${tf.page <= 1 ? "disabled" : ""}>Previous</button>` +
          `<button type="button" class="sr-btn sr-btn-sm" id="sr-tp-next" ${tf.page >= maxPage ? "disabled" : ""}>Next</button>` +
          `</div>`;
        pagerEl.querySelector("#sr-tp-prev")?.addEventListener("click", () => {
          tf.page -= 1;
          load();
        });
        pagerEl.querySelector("#sr-tp-next")?.addEventListener("click", () => {
          tf.page += 1;
          load();
        });
      } catch (err) {
        if (!NS.isCurrent(gen)) return;
        rowsEl.innerHTML = `<div style="padding:16px">${NS.ui.errorBanner(err.message || "Failed to load reports", "retry-tkts")}</div>`;
      }
    }

    rowsEl.addEventListener("click", (e) => {
      const b = e.target.closest("[data-open-ticket]");
      if (b) NS.openTicketDetail(b.dataset.openTicket);
      if (e.target.closest("[data-sr-act='retry-tkts']")) load();
    });

    let tTimer = null;
    bodyEl.querySelector("#sr-tkt-search").addEventListener("input", (e) => {
      clearTimeout(tTimer);
      tTimer = setTimeout(() => {
        tf.q = e.target.value.trim();
        tf.page = 1;
        load();
      }, 300);
    });
    bodyEl.querySelector("#sr-tkt-status").addEventListener("change", (e) => {
      tf.status = e.target.value;
      tf.page = 1;
      load();
    });
    bodyEl.querySelector("#sr-tkt-cat").addEventListener("change", (e) => {
      tf.category = e.target.value;
      tf.page = 1;
      load();
    });

    await load();
  }

  async function renderCrashDetail(content, id, gen) {
    const esc = NS.esc;
    const ic = NS.ui.ic;
    content.innerHTML = `<section class="sr-crash-page"><div class="sr-crash-toolbar"><button class="sr-btn" data-back>${ic("chevron-left")} Crash groups</button><span class="sr-muted">Reliability / Crash details</span></div><div data-crash-main>Loading crash details…</div></section>`;
    const page = content.firstElementChild,
      host = page.querySelector("[data-crash-main]");
    const active = () => page.isConnected && NS.isCurrent(gen);
    let c,
      data,
      skip = 0,
      selected = 0,
      busy = false;
    const limit = 20;
    const trace = (event) =>
      (event?.stack || [])
        .map(
          (f, i) =>
            `#${i} ${f.symbol} (${f.file}${f.line ? ":" + f.line : ""}${f.column ? ":" + f.column : ""})`,
        )
        .join("\n");
    const fields = (obj) =>
      Object.entries(obj || {})
        .map(
          ([k, v]) =>
            `<div><small>${esc(k.replaceAll("_", " "))}</small><strong>${esc(String(v))}</strong></div>`,
        )
        .join("");
    function draw() {
      const event = data.items[selected];
      host.innerHTML = `<div class="sr-crash-heading"><div><span class="sr-crash-critical">Critical exception</span><h1>${esc(c.exception)}</h1><p class="sr-mono">${esc(c.frame)}</p><p class="sr-muted">First seen ${esc(NS.ui.fullTime(c.created_at))}</p></div><div class="sr-crash-toolbar">${c.github_number ? `<button class="sr-btn" data-github>GitHub #${esc(String(c.github_number))}</button>` : NS.perm("support:write") ? '<button class="sr-btn sr-btn-primary" data-publish>Publish to GitHub</button>' : ""}<button class="sr-btn" data-refresh>Refresh</button></div></div><div class="sr-crash-metrics">${fields({ Occurrences: data.occurrences, "Recorded events": data.recorded_events, "Affected users (recorded)": data.affected_users_recorded, Release: c.version })}</div><div class="sr-crash-layout"><section class="sr-crash-card"><div class="sr-crash-toolbar"><h2>Stack trace</h2>${event ? '<button class="sr-btn sr-btn-sm" data-copy>Copy stack</button><button class="sr-btn sr-btn-sm" data-export>Export JSON</button>' : ""}</div>${event ? `<div class="sr-crash-toolbar sr-crash-event-nav"><button class="sr-btn" data-prev ${skip === 0 && selected === 0 ? "disabled" : ""}>Previous</button><select class="sr-input" data-event aria-label="Select occurrence">${data.items.map((v, i) => `<option value="${i}" ${i === selected ? "selected" : ""}>Event ${skip + i + 1} · ${esc(NS.ui.fullTime(v.created_at))}</option>`).join("")}</select><button class="sr-btn" data-next ${selected === data.items.length - 1 && skip + data.items.length >= data.recorded_events ? "disabled" : ""}>Next</button></div><div class="sr-crash-stack">${(event.stack || []).map((f, i) => `<div class="sr-crash-frame"><span class="sr-muted">#${i}</span><div><strong>${esc(f.symbol)}</strong><code>${esc(f.file)}${f.line ? ":" + esc(String(f.line)) : ""}${f.column ? ":" + esc(String(f.column)) : ""}</code></div></div>`).join("") || '<div class="sr-crash-empty"><strong>No stack frames recorded</strong><p>This event did not include a stack trace. Device information is still available.</p></div>'}</div>` : "<p>No diagnostic events recorded.</p>"}</section><section class="sr-crash-card sr-crash-device"><h2>Device & application</h2><div class="sr-crash-fields">${fields(event?.diagnostics) || "<p>No device information recorded.</p>"}</div>${event ? `<p class="sr-muted sr-mono">Event ${esc(event.event_id)}</p>` : ""}<p class="sr-muted sr-mono">Group ${esc(id)}</p></section></div>`;
    }
    async function load() {
      if (busy) return;
      busy = true;
      host.textContent = "Loading crash diagnostics…";
      try {
        const result = await NS.api.crashDiagnostics(id, { skip, limit });
        if (!active()) return;
        c = result.group;
        if (!c) throw Error("Crash group not found in current list");
        data = result;
        selected = 0;
        draw();
      } catch (err) {
        if (active())
          host.innerHTML = `<p>${esc(err.message || "Unable to load diagnostics")}</p><button class="sr-btn" data-refresh>Retry</button>`;
      } finally {
        busy = false;
      }
    }
    page.addEventListener("change", (e) => {
      if (e.target.matches("[data-event]") && !busy) {
        selected = Number(e.target.value);
        draw();
      }
    });
    page.addEventListener("click", async (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.hasAttribute("data-back")) {
        NS.state.view = "list";
        NS.state.detail = null;
        NS.state.source = "crashes";
        NS.renderWorkspace();
        return;
      }
      if (busy) return;
      if (b.hasAttribute("data-refresh")) await load();
      else if (b.hasAttribute("data-prev")) {
        if (selected > 0) {
          selected--;
          draw();
        } else if (skip > 0) {
          skip = Math.max(0, skip - limit);
          await load();
          if (active() && data?.items?.length) {
            selected = data.items.length - 1;
            draw();
          }
        }
      } else if (b.hasAttribute("data-next")) {
        if (selected + 1 < data.items.length) {
          selected++;
          draw();
        } else if (skip + data.items.length < data.recorded_events) {
          skip += limit;
          await load();
        }
      } else if (b.hasAttribute("data-github"))
        NS.openIssueDetail(c.github_number);
      else if (b.hasAttribute("data-publish")) {
        busy = true;
        b.disabled = true;
        b.textContent = "Publishing…";
        try {
          const r = await NS.api.publishCrash(id);
          if (active()) {
            c.github_number = r.github_number;
            NS.toast("Published GitHub #" + r.github_number);
            draw();
          }
        } catch (err) {
          if (active()) {
            NS.toast(err.message || "Publish failed", true);
            draw();
          }
        } finally {
          busy = false;
        }
      } else if (b.hasAttribute("data-copy")) {
        try {
          await navigator.clipboard.writeText(trace(data.items[selected]));
          NS.toast("Stack copied");
        } catch (_) {
          NS.toast("Clipboard unavailable", true);
        }
      } else if (b.hasAttribute("data-export")) {
        const event = data.items[selected];
        const url = URL.createObjectURL(
          new Blob([JSON.stringify(event, null, 2)], {
            type: "application/json",
          }),
        );
        const a = document.createElement("a");
        a.href = url;
        a.download = "crash-" + event.event_id + ".json";
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    });
    await load();
  }

  async function renderCrashes(bodyEl, gen) {
    const ic = NS.ui.ic;
    const esc = NS.esc;
    bodyEl.innerHTML = `<div class="sr-list-box" id="sr-crash-rows">${NS.ui.issueRowsSkeleton(5)}</div>`;
    const rowsEl = bodyEl.querySelector("#sr-crash-rows");

    let crashItems = [];
    async function load() {
      rowsEl.innerHTML = NS.ui.issueRowsSkeleton(5);
      try {
        const items = await NS.api.listCrashes();
        crashItems = items || [];
        if (!NS.isCurrent(gen)) return;
        if (!items || !items.length) {
          rowsEl.innerHTML = NS.ui.emptyState(
            "No crash groups recorded",
            "Structured opt-in client crash groups will appear here.",
            "",
            "alert",
          );
          return;
        }
        rowsEl.innerHTML = items
          .map(
            (c) =>
              `<div class="sr-issue-row no-check">` +
              `<span class="sr-issue-state-ic" style="color:var(--sr-danger)">${ic("alert")}</span>` +
              `<div class="sr-issue-body">` +
              `<div class="sr-issue-title-line">` +
              `<button type="button" class="sr-link-btn sr-mono" data-crash-detail="${esc(c.id)}">${esc(c.exception)}</button>` +
              NS.ui.badge(`${c.count} occurrences`, "danger") +
              NS.ui.badge(`v${c.version}`, "neutral") +
              (c.github_number
                ? `<button type="button" class="sr-link-btn sr-mono" data-open-crash-issue="${c.github_number}">GitHub #${c.github_number}</button>`
                : "") +
              `</div>` +
              `<div class="sr-issue-sub sr-mono">${esc(c.frame)} · first seen ${NS.ui.relTime(c.created_at)}</div>` +
              `</div>` +
              `<div class="sr-issue-right">` +
              (!c.github_number && NS.perm("support:write")
                ? `<button type="button" class="sr-btn sr-btn-sm" data-publish-crash="${esc(c.id)}">Create GitHub issue</button>`
                : "") +
              `</div>` +
              `</div>`,
          )
          .join("");
      } catch (err) {
        if (!NS.isCurrent(gen)) return;
        rowsEl.innerHTML = `<div style="padding:16px">${NS.ui.errorBanner(err.message || "Failed to load crashes", "retry-crashes")}</div>`;
      }
    }

    rowsEl.addEventListener("click", async (e) => {
      const detailBtn = e.target.closest("[data-crash-detail]");
      if (detailBtn) {
        const c = crashItems.find(
          (x) => x.id === detailBtn.dataset.crashDetail,
        );
        if (c) NS.openCrashDetail(c.id);
        return;
      }
      const openBtn = e.target.closest("[data-open-crash-issue]");
      if (openBtn) {
        NS.openIssueDetail(Number(openBtn.dataset.openCrashIssue));
        return;
      }
      const pubBtn = e.target.closest("[data-publish-crash]");
      if (pubBtn) {
        const cid = pubBtn.dataset.publishCrash;
        pubBtn.disabled = true;
        pubBtn.textContent = "Creating…";
        try {
          const res = await NS.api.publishCrash(cid);
          NS.toast(`Published crash to GitHub #${res.github_number}`);
          await load();
        } catch (err) {
          pubBtn.disabled = false;
          pubBtn.textContent = "Create GitHub issue";
          NS.toast(err.message || "Publish failed", true);
        }
        return;
      }
      if (e.target.closest("[data-sr-act='retry-crashes']")) load();
    });

    await load();
  }

  async function renderCompose(host, gen) {
    const ic = NS.ui.ic;
    const esc = NS.esc;
    let selectedLabels = [];
    let selectedAssignees = [];
    let selectedMilestone = null;

    host.innerHTML =
      `<div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">` +
      `<div style="display:flex;align-items:center;gap:10px">` +
      `<button type="button" class="sr-btn sr-btn-sm" id="sr-comp-back">${ic("chevron-left", "sr-ic-sm")} Back to issues</button>` +
      `<h3 style="margin:0;font-size:17px">New repository issue</h3>` +
      `</div>` +
      `</div>` +
      `<div class="sr-compose-grid">` +
      `<div class="sr-compose-main">` +
      `<div class="sr-field">` +
      `<label class="sr-field-label" for="sr-comp-title">Title</label>` +
      `<input id="sr-comp-title" type="text" class="sr-input" maxlength="160" placeholder="Short, descriptive summary of the issue" value="${esc(NS.getDraft("new-issue:title"))}">` +
      `</div>` +
      `<div id="sr-comp-editor"></div>` +
      `<div id="sr-comp-err"></div>` +
      `</div>` +
      `<div class="sr-sidebar">` +
      `<div class="sr-side-block">` +
      `<div class="sr-field">` +
      `<span class="sr-field-label">Issue Category</span>` +
      `<select id="sr-comp-cat" class="sr-select">` +
      `<option value="bug">Bug report</option>` +
      `<option value="feature">Feature / enhancement</option>` +
      `<option value="content">Content correction</option>` +
      `<option value="crash">Crash report</option>` +
      `<option value="other">Other</option>` +
      `</select>` +
      `</div>` +
      `<div class="sr-field">` +
      `<span class="sr-field-label">Platform</span>` +
      `<select id="sr-comp-plat" class="sr-select">` +
      `<option value="">Unspecified</option>` +
      `<option value="android">Android</option>` +
      `<option value="ios">iOS</option>` +
      `</select>` +
      `</div>` +
      `<div class="sr-field">` +
      `<span class="sr-field-label">Release channel</span>` +
      `<select id="sr-comp-chan" class="sr-select">` +
      `<option value="">Unspecified</option>` +
      `<option value="production">Production</option>` +
      `<option value="development">Development</option>` +
      `</select>` +
      `</div>` +
      `<div class="sr-field">` +
      `<span class="sr-field-label">Severity / Priority</span>` +
      `<select id="sr-comp-sev" class="sr-select">` +
      `<option value="">Normal</option>` +
      `<option value="high-priority">High priority</option>` +
      `<option value="critical">Critical</option>` +
      `</select>` +
      `</div>` +
      `<div class="sr-field">` +
      `<label class="sr-field-label" for="sr-comp-ver">App version (optional)</label>` +
      `<input id="sr-comp-ver" type="text" class="sr-input" maxlength="40" placeholder="e.g. 2.4.1">` +
      `</div>` +
      `</div>` +
      `<div class="sr-side-block">` +
      `<div class="sr-side-head"><span>Assignees</span><button type="button" class="sr-side-gear" id="sr-comp-assign-btn" title="Select assignees">${ic("settings", "sr-ic-sm")}</button></div>` +
      `<div class="sr-side-list" id="sr-comp-assignees"><span class="sr-muted">No one assigned</span></div>` +
      `</div>` +
      `<div class="sr-side-block">` +
      `<div class="sr-side-head"><span>Labels (Auto + Manual)</span><button type="button" class="sr-side-gear" id="sr-comp-lbl-btn" title="Select additional labels">${ic("settings", "sr-ic-sm")}</button></div>` +
      `<div class="sr-side-list" id="sr-comp-labels"></div>` +
      `</div>` +
      `<div class="sr-side-block">` +
      `<div class="sr-side-head"><span>Milestone</span><button type="button" class="sr-side-gear" id="sr-comp-ms-btn" title="Select milestone">${ic("settings", "sr-ic-sm")}</button></div>` +
      `<div id="sr-comp-ms"><span class="sr-muted">No milestone</span></div>` +
      `</div>` +
      `<div class="sr-side-block">` +
      `<label class="sr-check-row">` +
      `<input type="checkbox" id="sr-comp-consent">` +
      `<span>I confirm this public issue contains no private user data, credentials, or secrets.</span>` +
      `</label>` +
      `<button type="button" class="sr-btn sr-btn-primary" id="sr-comp-submit" style="width:100%">Create repository issue</button>` +
      `</div>` +
      `</div>` +
      `</div>`;

    const titleEl = host.querySelector("#sr-comp-title");
    const catEl = host.querySelector("#sr-comp-cat");
    const platEl = host.querySelector("#sr-comp-plat");
    const chanEl = host.querySelector("#sr-comp-chan");
    const sevEl = host.querySelector("#sr-comp-sev");
    const verEl = host.querySelector("#sr-comp-ver");
    const consentEl = host.querySelector("#sr-comp-consent");
    const errBox = host.querySelector("#sr-comp-err");
    const submitBtn = host.querySelector("#sr-comp-submit");

    const editor = NS.editor.create({
      mountEl: host.querySelector("#sr-comp-editor"),
      id: "sr-new-issue-ed",
      draftKey: "new-issue:body",
      withAttachments: true,
      fillHeight: true,
      minRows: 16,
      placeholder:
        "Describe the issue, steps to reproduce, expected behavior, or context…",
      onSubmit: () => handleSubmit(),
    });

    function refreshSidebarPreview() {
      const cat = catEl.value;
      const plat = platEl.value;
      const chan = chanEl.value;
      const sev = sevEl.value;
      const combined = computePreviewLabels({
        category: cat,
        platform: plat,
        release_channel: chan,
        severity: sev,
        explicit: selectedLabels,
      });
      host.querySelector("#sr-comp-labels").innerHTML = combined.length
        ? combined
            .map((name) =>
              NS.ui.labelChip({
                name,
                color: AUTO_LABEL_COLORS[name] || "6e7781",
              }),
            )
            .join("")
        : `<span class="sr-muted">None</span>`;
    }
    refreshSidebarPreview();

    titleEl.addEventListener("input", () =>
      NS.setDraft("new-issue:title", titleEl.value),
    );
    [catEl, platEl, chanEl, sevEl].forEach((el) =>
      el.addEventListener("change", refreshSidebarPreview),
    );

    host.querySelector("#sr-comp-back").addEventListener("click", () => {
      NS.state.view = "list";
      NS.renderWorkspace();
    });

    host
      .querySelector("#sr-comp-lbl-btn")
      .addEventListener("click", async (e) => {
        const anchor = e.currentTarget;
        try {
          const all = await NS.api.getAllLabels();
          NS.ui.openPopover({
            anchor,
            title: "Select labels",
            items: all.map((l) => ({
              value: l.name,
              label: l.name,
              desc: l.description,
              color: l.color,
            })),
            selected: selectedLabels,
            multi: true,
            onChange(vals) {
              selectedLabels = vals;
              refreshSidebarPreview();
            },
          });
        } catch (err) {
          NS.toast(err.message || "Could not load labels", true);
        }
      });

    host
      .querySelector("#sr-comp-assign-btn")
      .addEventListener("click", async (e) => {
        const anchor = e.currentTarget;
        try {
          const users = await NS.api.getAllAssignees();
          NS.ui.openPopover({
            anchor,
            title: "Assign up to 10 people",
            items: users.map((u) => ({
              value: u.login,
              label: u.login,
              avatar: u,
            })),
            selected: selectedAssignees,
            multi: true,
            onChange(vals) {
              selectedAssignees = vals.slice(0, 10);
              host.querySelector("#sr-comp-assignees").innerHTML =
                selectedAssignees.length
                  ? selectedAssignees
                      .map(
                        (login) =>
                          `<span class="sr-badge sr-badge-neutral">@${esc(login)}</span>`,
                      )
                      .join("")
                  : `<span class="sr-muted">No one assigned</span>`;
            },
          });
        } catch (err) {
          NS.toast(err.message || "Could not load assignees", true);
        }
      });

    host
      .querySelector("#sr-comp-ms-btn")
      .addEventListener("click", async (e) => {
        const anchor = e.currentTarget;
        try {
          const miles = await NS.api.getAllMilestones();
          NS.ui.openPopover({
            anchor,
            title: "Set milestone",
            items: miles.map((m) => ({
              value: String(m.number),
              label: m.title,
            })),
            selected: selectedMilestone
              ? [String(selectedMilestone.number)]
              : [],
            onChange(val) {
              selectedMilestone = val
                ? miles.find((m) => String(m.number) === val) || null
                : null;
              host.querySelector("#sr-comp-ms").innerHTML = selectedMilestone
                ? `<span class="sr-badge sr-badge-neutral">${esc(selectedMilestone.title)}</span>`
                : `<span class="sr-muted">No milestone</span>`;
            },
          });
        } catch (err) {
          NS.toast(err.message || "Could not load milestones", true);
        }
      });

    async function handleSubmit() {
      errBox.innerHTML = "";
      const title = titleEl.value.trim();
      const description = editor.getValue().trim();
      if (title.length < 3) {
        errBox.innerHTML = NS.ui.errorBanner(
          "Title must be at least 3 characters.",
        );
        titleEl.focus();
        return;
      }
      if (!description) {
        errBox.innerHTML = NS.ui.errorBanner(
          "Please provide an issue description.",
        );
        editor.focus();
        return;
      }
      if (!consentEl.checked) {
        errBox.innerHTML = NS.ui.errorBanner(
          "Please confirm the public repository privacy check.",
        );
        return;
      }

      submitBtn.disabled = true;
      submitBtn.textContent = "Creating issue…";
      editor.setSubmitting(true);

      try {
        const attMgr = editor.getAttachmentsManager();
        const images = attMgr ? await attMgr.uploadAll() : [];
        const created = await NS.api.createIssue({
          category: catEl.value,
          title,
          description,
          labels: selectedLabels,
          assignees: selectedAssignees,
          milestone: selectedMilestone ? selectedMilestone.number : null,
          platform: platEl.value || null,
          release_channel: chanEl.value || null,
          app_version: verEl.value.trim() || null,
          severity: sevEl.value || null,
          images,
          consent: true,
        });
        NS.clearDraft("new-issue:title");
        editor.clearDraft();
        editor.destroy();
        NS.toast(`Created issue #${created.number}`);
        NS.openIssueDetail(created.number);
      } catch (err) {
        if (!NS.isCurrent(gen)) return;
        errBox.innerHTML = NS.ui.errorBanner(
          err.message || "Failed to create issue",
        );
        submitBtn.disabled = false;
        submitBtn.textContent = "Create repository issue";
        editor.setSubmitting(false);
      }
    }

    submitBtn.addEventListener("click", handleSubmit);
  }

  async function render(host, gen) {
    if (NS.state.view === "compose") {
      await renderCompose(host, gen);
      return;
    }

    const ic = NS.ui.ic;
    const src = NS.state.source;

    host.innerHTML =
      `<div class="sr-toolbar">` +
      `<div class="sr-segment" role="tablist" aria-label="Support queues">` +
      `<button type="button" class="${src === "github" ? "is-active" : ""}" data-src="github">${ic("issue-open", "sr-ic-sm")} Repository Issues</button>` +
      `<button type="button" class="${src === "tickets" ? "is-active" : ""}" data-src="tickets">${ic("inbox", "sr-ic-sm")} User Reports</button>` +
      `<button type="button" class="${src === "crashes" ? "is-active" : ""}" data-src="crashes">${ic("alert", "sr-ic-sm")} Crash Groups</button>` +
      `</div>` +
      (NS.perm("support:write")
        ? `<button type="button" class="sr-btn sr-btn-primary" id="sr-btn-new-issue">${ic("plus", "sr-ic-sm")} New issue</button>`
        : "") +
      `</div>` +
      `<div id="sr-issues-view" style="display:grid;gap:14px"></div>`;

    host.querySelectorAll("[data-src]").forEach((btn) => {
      btn.addEventListener("click", () => {
        NS.state.source = btn.dataset.src;
        NS.syncUrl("push");
        render(host, gen);
      });
    });

    host.querySelector("#sr-btn-new-issue")?.addEventListener("click", () => {
      NS.state.view = "compose";
      NS.renderWorkspace();
    });

    const bodyEl = host.querySelector("#sr-issues-view");
    if (src === "tickets") await renderTickets(bodyEl, gen);
    else if (src === "crashes") await renderCrashes(bodyEl, gen);
    else await renderGithubIssues(bodyEl, gen);
  }

  NS.issues = { render, renderCrashDetail, ISSUE_TYPES, PLATFORMS, CHANNELS };
})(typeof window !== "undefined" ? window : globalThis);
