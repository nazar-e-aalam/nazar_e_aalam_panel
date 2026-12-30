/* Nazar-e-Aalam — Support Notifications Inbox */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});

  function kindBadge(kind) {
    switch (kind) {
      case "crash":
        return NS.ui.badge("Crash", "danger");
      case "user_reply":
        return NS.ui.badge("User reply", "warn");
      case "new_report":
        return NS.ui.badge("New report", "open");
      case "webhook":
        return NS.ui.badge("GitHub webhook", "closed");
      default:
        return NS.ui.badge("Activity", "neutral");
    }
  }

  async function render(host, gen) {
    const ic = NS.ui.ic;
    const esc = NS.esc;
    let items = [];

    host.innerHTML =
      `<div class="sr-toolbar">` +
      `<div class="sr-segment" role="tablist">` +
      `<button type="button" class="${NS.state.notifFilter === "all" ? "is-active" : ""}" data-nf="all">All</button>` +
      `<button type="button" class="${NS.state.notifFilter === "unread" ? "is-active" : ""}" data-nf="unread">Unread</button>` +
      `</div>` +
      `<div style="display:flex;align-items:center;gap:8px">` +
      `<button type="button" class="sr-btn sr-btn-sm" id="sr-notif-refresh">${ic("refresh", "sr-ic-sm")} Refresh</button>` +
      `<button type="button" class="sr-btn sr-btn-sm" id="sr-notif-readall">${ic("check", "sr-ic-sm")} Mark all as read</button>` +
      `</div>` +
      `</div>` +
      `<div class="sr-list-box" id="sr-notif-list">${NS.ui.issueRowsSkeleton(5)}</div>`;

    const listEl = host.querySelector("#sr-notif-list");

    function draw() {
      const unreadTotal = items.filter((x) => !x.read).length;
      NS.state.unreadCount = unreadTotal;
      NS.syncUnreadBadge();

      const visible =
        NS.state.notifFilter === "unread"
          ? items.filter((x) => !x.read)
          : items;

      if (!visible.length) {
        listEl.innerHTML = NS.ui.emptyState(
          NS.state.notifFilter === "unread"
            ? "All caught up"
            : "No notifications yet",
          NS.state.notifFilter === "unread"
            ? "You have no unread support notifications."
            : "User reports, replies, crashes, and webhook updates appear here.",
          "",
          "bell",
        );
        return;
      }

      listEl.innerHTML = visible
        .map(
          (n) =>
            `<div class="sr-notif-row ${n.read ? "" : "is-unread"}">` +
            `<span class="sr-unread-dot ${n.read ? "is-read" : ""}" title="${n.read ? "Read" : "Unread"}"></span>` +
            `<div class="sr-issue-body">` +
            `<div class="sr-issue-title-line">` +
            `${kindBadge(n.kind)}` +
            `<button type="button" class="sr-link-btn" data-notif-open="${esc(n.id)}">${esc(n.text)}</button>` +
            `</div>` +
            `<div class="sr-muted" title="${esc(NS.ui.fullTime(n.created_at))}">${esc(NS.ui.relTime(n.created_at))}</div>` +
            `</div>` +
            `<div style="display:flex;align-items:center;gap:6px">` +
            (!n.read
              ? `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-notif-read="${esc(n.id)}">Mark read</button>`
              : "") +
            `</div>` +
            `</div>`,
        )
        .join("");
    }

    async function load() {
      listEl.innerHTML = NS.ui.issueRowsSkeleton(5);
      try {
        items = (await NS.api.listNotifications()) || [];
        if (!NS.isCurrent(gen)) return;
        draw();
      } catch (err) {
        if (!NS.isCurrent(gen)) return;
        listEl.innerHTML = `<div style="padding:16px">${NS.ui.errorBanner(err.message || "Failed to load notifications", "retry-notifs")}</div>`;
      }
    }

    host.querySelectorAll("[data-nf]").forEach((b) => {
      b.addEventListener("click", () => {
        NS.state.notifFilter = b.dataset.nf;
        host
          .querySelectorAll("[data-nf]")
          .forEach((x) =>
            x.classList.toggle(
              "is-active",
              x.dataset.nf === NS.state.notifFilter,
            ),
          );
        draw();
      });
    });

    host.querySelector("#sr-notif-refresh").addEventListener("click", load);
    host
      .querySelector("#sr-notif-readall")
      .addEventListener("click", async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true;
        try {
          await NS.api.markAllNotificationsRead();
          items.forEach((x) => {
            x.read = true;
          });
          draw();
          NS.toast("All notifications marked as read");
        } catch (err) {
          NS.toast(err.message || "Action failed", true);
        } finally {
          btn.disabled = false;
        }
      });

    listEl.addEventListener("click", async (e) => {
      if (e.target.closest("[data-sr-act='retry-notifs']")) {
        load();
        return;
      }
      const rBtn = e.target.closest("[data-notif-read]");
      if (rBtn) {
        const id = rBtn.dataset.notifRead;
        try {
          await NS.api.markNotificationRead(id);
          const found = items.find((x) => x.id === id);
          if (found) found.read = true;
          draw();
        } catch (err) {
          NS.toast(err.message || "Failed to mark read", true);
        }
        return;
      }
      const oBtn = e.target.closest("[data-notif-open]");
      if (oBtn) {
        const found = items.find((x) => x.id === oBtn.dataset.notifOpen);
        if (!found) return;
        if (!found.read) {
          found.read = true;
          draw();
          NS.api.markNotificationRead(found.id).catch(() => {});
        }
        if (found.ticket_id) {
          NS.openTicketDetail(found.ticket_id);
        } else if (found.github_number) {
          NS.openIssueDetail(found.github_number);
        } else if (found.crash_id) {
          NS.state.source = "crashes";
          NS.switchTab("issues");
        }
      }
    });

    await load();
  }

  NS.notifications = { render };
})(typeof window !== "undefined" ? window : globalThis);
