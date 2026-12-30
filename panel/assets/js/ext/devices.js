"use strict";
/* Devices: stats, filterable server-paginated list, detail drawer with sessions/FCM/activity. */
(() => {
  const E = NEA_EXT;
  const S = {
    f: { skip: 0, limit: 25, sort: "last_seen", order: "desc" },
    filters: null,
  };
  const LIM = [25, 50, 100];

  const platIcon = (p) =>
    p === "ios" ? "iOS" : p === "android" ? "Android" : cap(p || "?");
  const statusPill = (s) =>
    X.pill(cap(s), s === "active" ? "ok" : s === "revoked" ? "bad" : "off");
  const CERT = {
    match: ["Cert match", "ok"],
    mismatch: ["Cert mismatch", "warn"],
    not_reported: ["Not reported", "off"],
    unconfigured: ["No reference", "off"],
    na: ["n/a", "off"],
    legacy: ["Legacy", "off"],
  };
  const certPill = (c) => {
    const [t, k] = CERT[c.status] || CERT.legacy;
    return X.pill(t, k);
  };
  const fcmPill = (f) =>
    X.pill(
      f.status === "valid"
        ? "Valid"
        : f.status === "invalid"
          ? "Invalid"
          : "No token",
      f.status === "valid" ? "ok" : f.status === "invalid" ? "bad" : "off",
    );

  function statCards(s) {
    const c = (label, v, hint) =>
      `<div class="xs"><span>${esc(label)}</span><b>${Number(v || 0).toLocaleString()}</b>${hint ? `<small>${esc(hint)}</small>` : ""}</div>`;
    return `<div class="xstats">
      ${c("Registered devices", s.total)}${c("Active", s.active, s.definitions?.active)}
      ${c("Android", s.android)}${c("iOS", s.ios)}
      ${c("New today", s.registered_today, s.definitions?.registered_today)}
      ${c("Recently active", s.recently_active, s.definitions?.recently_active)}
      ${c("Cert matches", s.cert_match)}${c("Cert mismatches", s.cert_mismatch)}${c("Revoked", s.revoked)}${c("Valid push tokens", s.fcm_valid)}</div>`;
  }

  function filterBar(opt) {
    const f = S.f;
    const sel = (
      id,
      label,
      vals,
      cur,
    ) => `<label class="fl"><span>${label}</span><select class="in" id="${id}" data-dev-filter>
      <option value="">All</option>${vals.map(([v, t]) => `<option value="${esc(v)}"${String(cur) === String(v) ? " selected" : ""}>${esc(t)}</option>`).join("")}</select></label>`;
    return `<div class="fbar">
      <label class="fl grow"><span>Search</span><input class="in" id="dev-search" placeholder="Model, brand, app version, ID…" value="${esc(f.search || "")}"></label>
      ${sel(
        "dev-platform",
        "Platform",
        [
          ["android", "Android"],
          ["ios", "iOS"],
        ],
        f.platform,
      )}
      ${sel(
        "dev-status",
        "Status",
        [
          ["active", "Active"],
          ["inactive", "Inactive"],
          ["revoked", "Revoked"],
        ],
        f.status,
      )}
      ${sel(
        "dev-certificate",
        "Certificate",
        [
          ["match", "Match"],
          ["mismatch", "Mismatch"],
          ["not_reported", "Not reported"],
          ["unconfigured", "No reference"],
          ["na", "n/a"],
        ],
        f.certificate,
      )}
      ${sel(
        "dev-fcm",
        "Push",
        [
          ["valid", "Valid"],
          ["invalid", "Invalid"],
          ["none", "No token"],
        ],
        f.fcm,
      )}
      ${sel(
        "dev-version",
        "App version",
        (opt.app_versions || []).map((v) => [v, v]),
        f.app_version,
      )}
      ${sel(
        "dev-channel",
        "Channel",
        (opt.release_channels || []).map((v) => [v, v]),
        f.release_channel,
      )}
      <label class="fl"><span>Sort</span><select class="in" id="dev-sort" data-dev-filter>
        ${[
          ["last_seen", "Last seen"],
          ["registered", "Registered"],
          ["model", "Model"],
          ["platform", "Platform"],
          ["app_version", "App version"],
        ]
          .map(
            ([v, t]) =>
              `<option value="${v}"${f.sort === v ? " selected" : ""}>${t}</option>`,
          )
          .join("")}</select></label>
      <button type="button" class="b3" data-act="dev-order" title="Toggle sort order">${f.order === "desc" ? "↓ Newest" : "↑ Oldest"}</button>
      <button type="button" class="b3" data-act="dev-reset">Reset</button></div>`;
  }

  function rows(items) {
    if (!items.length)
      return X.empty("No devices match these filters.", "mobile");
    return `<div class="tw"><table class="dtab"><thead><tr><th>Device</th><th>Platform</th><th>App</th><th>Status</th><th>Certificate</th><th>Push</th><th>Location</th><th>Last seen</th><th></th></tr></thead><tbody>${items
      .map(
        (
          d,
        ) => `<tr class="clk" data-act="dev-open" data-id="${esc(d.id)}" tabindex="0">
        <td><b>${esc([d.manufacturer || d.brand, d.model].filter(Boolean).join(" ") || d.name || "Unknown device")}</b>
            <small class="sub">${esc(d.os_name || "")} ${esc(d.os_version || "")}</small></td>
        <td>${esc(platIcon(d.platform))}</td>
        <td>${esc(d.app_version || "—")}<small class="sub">${esc(d.release_channel || "")}${d.build_number ? " · #" + esc(d.build_number) : ""}</small></td>
        <td>${statusPill(d.status)}</td><td>${certPill(d.certificate)}</td><td>${fcmPill(d.fcm)}</td>
        <td>${esc([d.location?.city, d.location?.country].filter(Boolean).join(", ") || "—")}</td>
        <td title="${esc(d.last_seen_at || "")}">${X.ago(d.last_seen_at)}</td>
        <td><button type="button" class="b3" data-act="dev-open" data-id="${esc(d.id)}">View</button></td></tr>`,
      )
      .join("")}</tbody></table></div>`;
  }

  async function loadList() {
    const box = $("#dev-list");
    if (!box) return;
    box.classList.add("busy");
    try {
      const r = await api.get("/admin/devices" + X.qs(S.f));
      box.innerHTML =
        rows(r.items) + X.pager(r.total, r.skip, r.limit, "dev-page");
    } catch (e) {
      box.innerHTML = X.error(e, "dev-refresh");
    }
    box.classList.remove("busy");
  }

  E.pages["Devices"] = async () => {
    const [stats, filters] = await Promise.all([
      api.get("/admin/devices/stats"),
      api.get("/admin/devices/filters").catch(() => ({})),
    ]);
    S.filters = filters;
    return `<div class="card glass s12">${X.head(
      "mobile",
      "Devices",
      "Every installation registered through verified anonymous sign-in",
      `<button type="button" class="b3" data-act="dev-refresh">${ic("refresh")}Refresh</button>`,
    )}
      ${statCards(stats)}</div>
      <div class="card glass s12">${filterBar(filters)}<div id="dev-list" class="listbox">${X.skeleton(8)}</div></div>`;
  };
  E.init["Devices"] = () => loadList();

  const reload = () => loadList();
  const readFilters = () => {
    const v = (id) => $(id)?.value || undefined;
    Object.assign(S.f, {
      platform: v("#dev-platform"),
      status: v("#dev-status"),
      certificate: v("#dev-certificate"),
      fcm: v("#dev-fcm"),
      app_version: v("#dev-version"),
      release_channel: v("#dev-channel"),
      sort: v("#dev-sort") || "last_seen",
      skip: 0,
    });
  };
  document.addEventListener("change", (e) => {
    if (e.target.matches("[data-dev-filter]")) {
      readFilters();
      reload();
    }
  });
  document.addEventListener(
    "input",
    X.debounce((e) => {
      if (e.target.id === "dev-search") {
        S.f.search = e.target.value.trim() || undefined;
        S.f.skip = 0;
        reload();
      }
    }, 350),
  );
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches?.("tr.clk[data-act=dev-open]"))
      e.target.click();
  });

  /* ----------------------------------------------------------------- detail */
  const sens = (d, v) =>
    v == null
      ? '<span class="mut">Hidden — needs devices:sensitive</span>'
      : esc(v);

  async function openDetail(id) {
    openModal(
      `${modalHeader("Device")}<div class="dd">${X.skeleton(8)}</div>`,
      "lg",
    );
    let r;
    try {
      r = await api.get(`/admin/devices/${encodeURIComponent(id)}`);
    } catch (e) {
      $(".dd").innerHTML = X.error(e, "close");
      return;
    }
    const d = r.device;
    const title =
      [d.manufacturer || d.brand, d.model].filter(Boolean).join(" ") ||
      d.name ||
      "Device";
    const tab = (k, t) =>
      `<button type="button" data-act="dev-tab" data-t="${k}" class="${k === "overview" ? "on" : ""}">${t}</button>`;
    const section = (k, html) =>
      `<div class="dtab-pane" data-pane="${k}"${k === "overview" ? "" : " hidden"}>${html}</div>`;
    $("#modal .mh h3").textContent = title;
    $(".dd").innerHTML = `
      <div class="dd-top">${statusPill(d.status)} ${certPill(d.certificate)} ${fcmPill(d.fcm)}
        <span class="mut">${esc(platIcon(d.platform))} · registered ${X.date(d.registered_at)}</span></div>
      <div class="seg dd-tabs">${tab("overview", "Overview")}${tab("sessions", `Sessions (${r.sessions.length})`)}${tab("push", "Push")}${tab("support", `Support (${r.tickets.length + r.crashes.length})`)}${tab("activity", "Activity")}</div>
      ${section(
        "overview",
        X.kv([
          ["Model", esc(title)],
          [
            "OS",
            esc(
              `${d.os_name || ""} ${d.os_version || ""}${d.sdk_int ? " (SDK " + d.sdk_int + ")" : ""}`,
            ),
          ],
          ["CPU", esc(d.cpu_arch)],
          [
            "Screen",
            d.screen?.width
              ? `${d.screen.width}×${d.screen.height} @${d.screen.density || "?"}`
              : "",
          ],
          [
            "App version",
            esc(
              `${d.app_version || "—"}${d.build_number ? " (" + d.build_number + ")" : ""}`,
            ),
          ],
          ["Release channel", esc(d.release_channel)],
          ["Locale", esc(d.locale)],
          ["Timezone", esc(d.timezone)],
          ["Last seen", X.date(d.last_seen_at)],
          ["Registered", X.date(d.registered_at)],
          [
            "Signing certificate",
            `${esc(d.certificate.status)}${d.certificate.build_mode ? " · " + esc(d.certificate.build_mode) + " build" : ""}${d.certificate.reported_at ? "<br><small>" + X.date(d.certificate.reported_at) + "</small>" : ""}<br><small>Client-reported hint, not proof of integrity</small>`,
          ],
          [
            "Approx. location",
            `${esc([d.location?.city, d.location?.region, d.location?.country].filter(Boolean).join(", ") || "—")}<br><small>From IP address — approximate, not GPS</small>`,
          ],
          ["Device ID", `<code>${esc(d.id)}</code>`],
          ["Firebase UID", sens(d, d.firebase_uid)],
          ["Installation", sens(d, d.installation_uuid)],
          ["Registration IP", sens(d, d.registration_ip)],
          ["Last IP", sens(d, d.last_ip)],
          d.revoked
            ? [
                "Revoked",
                `${X.date(d.revoked_at)}${d.revoked_reason ? " — " + esc(d.revoked_reason) : ""}`,
                true,
              ]
            : null,
        ]),
      )}
      ${section(
        "sessions",
        r.sessions.length
          ? `<div class="tw"><table><thead><tr><th>Started</th><th>Expires</th><th>IP</th><th>Client</th></tr></thead><tbody>${r.sessions
              .map(
                (s) =>
                  `<tr><td>${X.date(s.created_at)}</td><td>${X.date(s.expires_at)}</td><td>${esc(s.last_ip || "—")}</td><td class="wrap">${esc(s.user_agent || "—")}</td></tr>`,
              )
              .join("")}</tbody></table></div>`
          : X.empty("No active sessions."),
      )}
      ${section(
        "push",
        `${X.kv([
          ["Token status", fcmPill(d.fcm)],
          ["Updated", X.date(d.fcm.updated_at)],
          ["Failures", d.fcm.failure_count],
          ["Last error", esc(d.fcm.last_error)],
        ])}
        <h4 class="sub-h">Recent notification attempts</h4>
        ${
          r.notifications.length
            ? `<div class="tw"><table><thead><tr><th>When</th><th>Kind</th><th>Status</th><th>Attempts</th><th>Error</th></tr></thead><tbody>${r.notifications
                .map(
                  (n) =>
                    `<tr><td>${X.date(n.at)}</td><td>${esc(n.kind)}</td><td>${X.pill(n.status, n.status === "sent" ? "ok" : "bad")}</td><td>${n.attempts}</td><td>${esc(n.error_code || "—")}</td></tr>`,
                )
                .join("")}</tbody></table></div>`
            : X.empty("None yet.")
        }`,
      )}
      ${section(
        "support",
        `<h4 class="sub-h">Tickets</h4>${
          r.tickets.length
            ? r.tickets
                .map(
                  (t) =>
                    `<div class="li"><b>${esc(t.title)}</b><span>${X.pill(t.status)} ${esc(t.category || "")} · ${X.date(t.created_at, false)}</span></div>`,
                )
                .join("")
            : X.empty("No tickets.")
        }
        <h4 class="sub-h">Crash groups</h4>${
          r.crashes.length
            ? r.crashes
                .map(
                  (c) =>
                    `<div class="li"><b>${esc(c.exception)}</b><span>v${esc(c.version)} · ${c.events} event(s) · ${X.ago(c.last_at)}</span></div>`,
                )
                .join("")
            : X.empty("No crashes.")
        }`,
      )}
      ${section(
        "activity",
        r.activity.length
          ? `<div class="tw"><table><thead><tr><th>When</th><th>Action</th><th>Result</th></tr></thead><tbody>${r.activity
              .map(
                (a) =>
                  `<tr><td>${X.date(a.at)}</td><td><code>${esc(a.action)}</code></td><td>${X.pill(a.result, a.result === "success" ? "ok" : "bad")}</td></tr>`,
              )
              .join("")}</tbody></table></div>`
          : X.empty("No activity recorded."),
      )}
      <div class="mfoot dd-foot">
        ${can("devices:fcm-test") && d.fcm.has_token ? `<button type="button" class="b3" data-act="dev-test" data-id="${esc(d.id)}">Send test notification</button>` : ""}
        ${can("devices:sensitive") && d.fcm.has_token ? `<button type="button" class="b3" data-act="dev-reveal" data-id="${esc(d.id)}">Reveal push token</button>` : ""}
        ${
          can("devices:write")
            ? `<button type="button" class="b3" data-act="dev-sessions" data-id="${esc(d.id)}">Sign out sessions</button>
          ${
            d.revoked
              ? `<button type="button" class="b2" data-act="dev-restore" data-id="${esc(d.id)}">Restore device</button>`
              : `<button type="button" class="b3 warn" data-act="dev-revoke" data-id="${esc(d.id)}">Revoke device</button>`
          }`
            : ""
        }
        ${can("devices:delete") ? `<button type="button" class="btn danger" data-act="dev-delete" data-id="${esc(d.id)}">Delete</button>` : ""}
      </div>`;
  }

  const A = E.actions;
  A["dev-open"] = (el) => openDetail(el.dataset.id);
  A["dev-refresh"] = () => go("Devices");
  A["dev-reset"] = () => {
    S.f = { skip: 0, limit: 25, sort: "last_seen", order: "desc" };
    go("Devices");
  };
  A["dev-order"] = (el) => {
    S.f.order = S.f.order === "desc" ? "asc" : "desc";
    S.f.skip = 0;
    el.textContent = S.f.order === "desc" ? "↓ Newest" : "↑ Oldest";
    reload();
  };
  A["dev-page"] = (el) => {
    S.f.skip = parseInt(el.dataset.skip, 10) || 0;
    reload();
  };
  A["dev-tab"] = (el) => {
    $$(".dd-tabs button").forEach((b) => b.classList.toggle("on", b === el));
    $$(".dtab-pane").forEach(
      (p) => (p.hidden = p.dataset.pane !== el.dataset.t),
    );
  };
  const post = async (id, path, body, msg) => {
    await api.post(
      `/admin/devices/${encodeURIComponent(id)}/${path}`,
      body || {},
    );
    toast(msg);
  };
  A["dev-revoke"] = (el) =>
    formModal({
      title: "Revoke device",
      okLabel: "Revoke",
      fields: [
        {
          k: "reason",
          l: "Reason (optional)",
          t: "area",
          rows: 2,
          full: true,
          h: "The device is signed out and cannot register again until restored.",
        },
      ],
      onSubmit: async (v) => {
        await post(
          el.dataset.id,
          "revoke",
          { reason: v.reason },
          "Device revoked",
        );
        setTimeout(() => openDetail(el.dataset.id), 80);
        reload();
      },
    });
  A["dev-restore"] = async (el) => {
    await post(el.dataset.id, "restore", {}, "Device restored");
    openDetail(el.dataset.id);
    reload();
  };
  A["dev-sessions"] = (el) =>
    confirmBox({
      title: "Sign out all sessions?",
      msg: "The app will need to refresh its session; it can do so unless the device is revoked.",
      ok: "Sign out",
      onOk: async () => {
        await post(el.dataset.id, "sessions/revoke", {}, "Sessions revoked");
        openDetail(el.dataset.id);
      },
    });
  A["dev-test"] = (el) =>
    formModal({
      title: "Send test notification",
      okLabel: "Send",
      fields: [
        {
          k: "title",
          l: "Title",
          def: "Test notification",
          req: true,
          full: true,
        },
        {
          k: "body",
          l: "Message",
          def: "This is a test from the admin panel.",
          req: true,
          t: "area",
          rows: 2,
          full: true,
        },
      ],
      onSubmit: async (v) => {
        try {
          const r = await api.post(
            `/admin/devices/${encodeURIComponent(el.dataset.id)}/test-notification`,
            v,
          );
          toast(`Delivered (${plural(r.attempts || 1, "attempt")})`);
        } catch (e) {
          return e.message;
        }
      },
    });
  A["dev-reveal"] = (el) =>
    confirmBox({
      title: "Reveal push token?",
      msg: "This is recorded in the audit log. Treat the token like a credential.",
      ok: "Reveal",
      onOk: async () => {
        const r = await api.post(
          `/admin/devices/${encodeURIComponent(el.dataset.id)}/reveal-fcm-token`,
          {},
        );
        openModal(
          `${modalHeader("Push token")}<p class="hint">Visible once — copy it if you need it.</p><textarea class="in code" rows="5" readonly>${esc(r.fcm_token)}</textarea><div class="mfoot"><button type="button" class="b3" data-act="close">Close</button></div>`,
          "md",
        );
      },
    });
  A["dev-delete"] = (el) =>
    formModal({
      title: "Delete device permanently",
      okLabel: "Delete",
      fields: [
        {
          k: "confirm",
          l: `Type the device ID to confirm`,
          req: true,
          full: true,
          h: el.dataset.id,
        },
      ],
      onSubmit: async (v) => {
        try {
          await api.del(`/admin/devices/${encodeURIComponent(el.dataset.id)}`, {
            confirm: v.confirm,
          });
          toast("Device deleted");
          closeModal();
          reload();
        } catch (e) {
          return e.message;
        }
      },
    });
})();
