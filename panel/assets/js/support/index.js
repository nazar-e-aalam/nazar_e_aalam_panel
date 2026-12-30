/* Nazar-e-Aalam — Support & Reliability Workspace Entry Point */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});

  // Safe no-ops if router.js was not loaded (e.g. a stale cached index.html)
  if (typeof NS.syncUrl !== "function") NS.syncUrl = function () {};
  if (typeof NS.applyRoute !== "function") NS.applyRoute = function () {};

  const TABS = [
    { id: "overview", label: "Overview", icon: "chart" },
    { id: "issues", label: "Issues", icon: "issue-open" },
    { id: "labels", label: "Labels", icon: "tag" },
    { id: "notifications", label: "Notifications", icon: "bell" },
    { id: "settings", label: "Settings", icon: "settings" },
  ];

  function syncUnreadBadge() {
    const badgeEl = document.getElementById("sr-notif-badge");
    if (!badgeEl) return;
    const count = Number(NS.state.unreadCount || 0);
    badgeEl.textContent = count > 99 ? "99+" : String(count);
    badgeEl.hidden = count <= 0;
  }
  NS.syncUnreadBadge = syncUnreadBadge;

  function renderShellHtml() {
    const ic = NS.ui.ic;
    const esc = NS.esc;
    const theme = NS.state.theme;

    const tabsHtml = TABS.map((t) => {
      const active = NS.state.tab === t.id;
      const counter =
        t.id === "notifications"
          ? `<span class="sr-counter is-accent" id="sr-notif-badge" ${NS.state.unreadCount > 0 ? "" : "hidden"}>${NS.state.unreadCount}</span>`
          : t.id === "issues" && NS.state.counts.open != null
            ? `<span class="sr-counter" id="sr-tab-issue-count">${NS.state.counts.open}</span>`
            : "";
      return (
        `<button type="button" class="sr-tab ${active ? "is-active" : ""}" data-sr-tab="${t.id}" role="tab" aria-selected="${active}">` +
        `${ic(t.icon, "sr-ic-sm")} <span>${esc(t.label)}</span> ${counter}</button>`
      );
    }).join("");

    return (
      `<div class="sr-shell glass s12" id="sr-shell" data-sr-theme="${esc(theme)}">` +
      `<div class="sr-head">` +
      `<div class="sr-head-meta">` +
      `<span class="sr-breadcrumb">Engineering & User Care</span>` +
      `<h2>Support &amp; Reliability</h2>` +
      `<p>Issue triage, crash diagnostics, private user reports, and GitHub repository synchronization.</p>` +
      `</div>` +
      `<div class="sr-head-actions">` +
      `<div class="sr-segment" role="group" aria-label="Workspace color theme">` +
      `<button type="button" class="${theme === "light" ? "is-active" : ""}" data-sr-theme-btn="light" title="Match admin Glass theme">${ic("sun", "sr-ic-sm")} Glass</button>` +
      `<button type="button" class="${theme === "dark" ? "is-active" : ""}" data-sr-theme-btn="dark" title="Dark theme">${ic("moon", "sr-ic-sm")} Dark</button>` +
      `<button type="button" class="${theme === "auto" ? "is-active" : ""}" data-sr-theme-btn="auto" title="Match system theme">${ic("monitor", "sr-ic-sm")} Auto</button>` +
      `</div>` +
      `<button type="button" class="sr-btn" id="sr-refresh-btn" title="Refresh active view">${ic("refresh", "sr-ic-sm")} Refresh</button>` +
      (NS.perm("support:write")
        ? `<button type="button" class="sr-btn sr-btn-primary" id="sr-top-new-issue">${ic("plus", "sr-ic-sm")} New issue</button>`
        : "") +
      `</div>` +
      `</div>` +
      `<div class="sr-tabs" role="tablist" aria-label="Support workspace sections">${tabsHtml}</div>` +
      `<div id="sr-content" style="min-width:0;display:grid;gap:14px"></div>` +
      `</div>`
    );
  }

  let keyListenerAttached = false;

  function attachGlobalShortcuts() {
    if (keyListenerAttached) return;
    keyListenerAttached = true;
    document.addEventListener("keydown", (e) => {
      if (!document.getElementById("sr-shell")) return;
      if (e.key === "/" && !e.metaKey && !e.ctrlKey && !e.altKey) {
        const tag = (e.target && e.target.tagName) || "";
        if (
          tag === "INPUT" ||
          tag === "TEXTAREA" ||
          tag === "SELECT" ||
          e.target?.isContentEditable
        ) {
          return;
        }
        const searchEl = document.getElementById("sr-issue-search");
        if (searchEl) {
          e.preventDefault();
          searchEl.focus();
          searchEl.select();
        }
      }
    });
  }

  async function renderWorkspace(opts) {
    const content = document.getElementById("sr-content");
    const shell = document.getElementById("sr-shell");
    if (!content || !shell) return;

    NS.syncUrl((opts && opts.urlMode) || "push");

    NS.ui.closePopover();
    const gen = NS.nextGen();

    shell.querySelectorAll("[data-sr-tab]").forEach((btn) => {
      const active = btn.dataset.srTab === NS.state.tab;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    });

    if (NS.state.view === "detail" && NS.state.detail?.type === "issue") {
      await NS.detail.renderIssueDetail(content, NS.state.detail.id, gen);
      return;
    }
    if (NS.state.view === "ticket" && NS.state.detail?.type === "ticket") {
      await NS.detail.renderTicketDetail(content, NS.state.detail.id, gen);
      return;
    }

    if (NS.state.view === "crash" && NS.state.detail?.type === "crash") {
      await NS.issues.renderCrashDetail(content, NS.state.detail.id, gen);
      return;
    }

    switch (NS.state.tab) {
      case "issues":
        await NS.issues.render(content, gen);
        break;
      case "labels":
        await NS.labels.render(content, gen);
        break;
      case "notifications":
        await NS.notifications.render(content, gen);
        break;
      case "settings":
        await NS.settings.render(content, gen);
        break;
      default:
        await NS.overview.render(content, gen);
        break;
    }
  }

  NS.renderWorkspace = renderWorkspace;

  NS.switchTab = function switchTab(tabId) {
    NS.state.tab = tabId;
    NS.state.view = "list";
    NS.state.detail = null;
    renderWorkspace();
  };

  NS.openIssueDetail = function openIssueDetail(number) {
    NS.state.tab = "issues";
    NS.state.view = "detail";
    NS.state.detail = { type: "issue", id: Number(number) };
    renderWorkspace();
  };

  NS.openCrashDetail = function (id) {
    NS.state.tab = "issues";
    NS.state.source = "crashes";
    NS.state.view = "crash";
    NS.state.detail = { type: "crash", id: String(id) };
    renderWorkspace();
  };

  NS.openTicketDetail = function openTicketDetail(id) {
    NS.state.tab = "issues";
    NS.state.view = "ticket";
    NS.state.detail = { type: "ticket", id: String(id) };
    renderWorkspace();
  };

  async function refreshUnreadCount() {
    try {
      const res = await NS.api.getUnreadCount();
      if (res && typeof res.count === "number") {
        NS.state.unreadCount = res.count;
        syncUnreadBadge();
      }
    } catch (_) {}
  }

  root.supportPage = async function supportPage() {
    return renderShellHtml();
  };

  root.initSupportPage = async function initSupportPage() {
    const shell = document.getElementById("sr-shell");
    if (!shell) return;

    attachGlobalShortcuts();

    shell.querySelectorAll("[data-sr-tab]").forEach((btn) => {
      btn.addEventListener("click", () => NS.switchTab(btn.dataset.srTab));
    });

    shell.querySelectorAll("[data-sr-theme-btn]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.dataset.srThemeBtn;
        NS.setTheme(mode);
        shell
          .querySelectorAll("[data-sr-theme-btn]")
          .forEach((b) =>
            b.classList.toggle("is-active", b.dataset.srThemeBtn === mode),
          );
      });
    });

    shell.querySelector("#sr-refresh-btn")?.addEventListener("click", () => {
      NS.api.invalidateMeta();
      refreshUnreadCount();
      renderWorkspace({ urlMode: "replace" });
    });

    shell.querySelector("#sr-top-new-issue")?.addEventListener("click", () => {
      NS.state.tab = "issues";
      NS.state.view = "compose";
      NS.state.detail = null;
      renderWorkspace();
    });

    refreshUnreadCount();
    await renderWorkspace({ urlMode: "replace" });
  };
})(typeof window !== "undefined" ? window : globalThis);
