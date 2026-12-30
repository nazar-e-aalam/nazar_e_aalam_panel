"use strict";
/* Audit log viewer: filters, detail with field-level diff, CSV/JSON export. Read-only by design. */
(() => {
  const S = { f: { skip: 0, limit: 50 }, opts: null };
  const sev = (s) =>
    X.pill(
      cap(s),
      { critical: "bad", warning: "warn", notice: "", info: "off" }[s] || "off",
    );
  const res = (r) => X.pill(cap(r), r === "success" ? "ok" : "bad");

  const bar = (o) => {
    const f = S.f;
    const sel = (id, label, vals, cur) =>
      `<label class="fl"><span>${label}</span><select class="in" id="${id}" data-audit-filter><option value="">All</option>${vals
        .map((v) => {
          const [val, t] = Array.isArray(v) ? v : [v, v];
          return `<option value="${esc(val)}"${String(cur) === String(val) ? " selected" : ""}>${esc(t)}</option>`;
        })
        .join("")}</select></label>`;
    return `<div class="fbar">
      <label class="fl grow"><span>Search</span><input class="in" id="au-search" placeholder="Action, actor, resource, IP, request ID…" value="${esc(f.search || "")}"></label>
      ${sel("au-severity", "Severity", ["info", "notice", "warning", "critical"], f.severity)}
      ${sel("au-result", "Result", ["success", "failure", "denied"], f.result)}
      ${sel("au-actor-type", "Actor type", ["admin", "device", "system"], f.actor_type)}
      ${sel("au-action", "Action", o.actions || [], f.action)}
      ${sel("au-resource", "Resource", o.resource_types || [], f.resource_type)}
      ${sel(
        "au-actor",
        "Actor",
        (o.actors || []).map((a) => [a.id, a.label]),
        f.actor_id,
      )}
      <label class="fl"><span>From</span><input class="in" type="date" id="au-from" data-audit-filter value="${esc(f.date_from || "")}"></label>
      <label class="fl"><span>To</span><input class="in" type="date" id="au-to" data-audit-filter value="${esc(f.date_to || "")}"></label>
      <button type="button" class="b3" data-act="au-reset">Reset</button></div>`;
  };

  const table = (r) =>
    !r.items.length
      ? X.empty("No events match these filters.", "book")
      : `<div class="tw"><table class="dtab"><thead><tr><th>Time</th><th>Severity</th><th>Action</th><th>Actor</th><th>Resource</th><th>Result</th><th>IP</th></tr></thead><tbody>${r.items
          .map(
            (
              a,
            ) => `<tr class="clk" data-act="au-open" data-id="${esc(a.id)}" tabindex="0">
        <td title="${esc(a.created_at)}">${X.date(a.created_at)}</td><td>${sev(a.severity)}</td><td><code>${esc(a.action)}</code></td>
        <td>${esc(a.actor_label || a.actor_type || "—")}<small class="sub">${esc(a.actor_type || "")}</small></td>
        <td>${esc(a.resource_type || "—")}<small class="sub">${esc(a.resource_id || "")}</small></td>
        <td>${res(a.result)}</td><td>${esc(a.ip_address || "—")}</td></tr>`,
          )
          .join(
            "",
          )}</tbody></table></div>${X.pager(r.total, r.skip, r.limit, "au-page")}`;

  async function load() {
    const box = $("#au-list");
    if (!box) return;
    box.classList.add("busy");
    try {
      box.innerHTML = table(await api.get("/admin/audit" + X.qs(S.f)));
    } catch (e) {
      box.innerHTML = X.error(e, "au-refresh");
    }
    box.classList.remove("busy");
  }

  NEA_EXT.pages["Audit Logs"] = async () => {
    S.opts = await api.get("/admin/audit/filters").catch(() => ({}));
    const exp = can("audit:export")
      ? `<button type="button" class="b3" data-act="au-export" data-fmt="csv">${ic("down")}CSV</button><button type="button" class="b3" data-act="au-export" data-fmt="json">${ic("down")}JSON</button>`
      : "";
    return `<div class="card glass s12">${X.head(
      "book",
      "Audit logs",
      "Append-only record of security, device and data events. Entries cannot be edited or deleted.",
      `<button type="button" class="b3" data-act="au-refresh">${ic("refresh")}Refresh</button>${exp}`,
    )}${bar(S.opts)}<div id="au-list" class="listbox">${X.skeleton(8)}</div></div>`;
  };
  NEA_EXT.init["Audit Logs"] = load;

  const read = () => {
    const v = (id) => $(id)?.value || undefined;
    Object.assign(S.f, {
      severity: v("#au-severity"),
      result: v("#au-result"),
      actor_type: v("#au-actor-type"),
      action: v("#au-action"),
      resource_type: v("#au-resource"),
      actor_id: v("#au-actor"),
      date_from: v("#au-from"),
      date_to: v("#au-to"),
      skip: 0,
    });
  };
  document.addEventListener("change", (e) => {
    if (e.target.matches("[data-audit-filter]")) {
      read();
      load();
    }
  });
  document.addEventListener(
    "input",
    X.debounce((e) => {
      if (e.target.id === "au-search") {
        S.f.search = e.target.value.trim() || undefined;
        S.f.skip = 0;
        load();
      }
    }, 350),
  );
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches?.("tr.clk[data-act=au-open]"))
      e.target.click();
  });

  const A = NEA_EXT.actions;
  A["au-refresh"] = () => go("Audit Logs");
  A["au-reset"] = () => {
    S.f = { skip: 0, limit: 50 };
    go("Audit Logs");
  };
  A["au-page"] = (el) => {
    S.f.skip = parseInt(el.dataset.skip, 10) || 0;
    load();
  };
  A["au-export"] = async (el) => {
    const { skip, limit, ...rest } = S.f;
    await X.busy(el, () =>
      api.download(
        "/admin/audit/export" + X.qs({ ...rest, format: el.dataset.fmt }),
        `audit.${el.dataset.fmt}`,
      ),
    );
  };
  A["au-open"] = async (el) => {
    openModal(
      `${modalHeader("Audit event")}<div class="dd">${X.skeleton(6)}</div>`,
      "lg",
    );
    try {
      const a = await api.get(
        `/admin/audit/${encodeURIComponent(el.dataset.id)}`,
      );
      const ch =
        a.changes && Object.keys(a.changes).length
          ? `<h4 class="sub-h">Changes</h4><div class="tw"><table><thead><tr><th>Field</th><th>From</th><th>To</th></tr></thead><tbody>${Object.entries(
              a.changes,
            )
              .map(
                ([k, v]) =>
                  `<tr><td><code>${esc(k)}</code></td><td class="wrap">${esc(JSON.stringify(v?.from ?? null))}</td><td class="wrap">${esc(JSON.stringify(v?.to ?? null))}</td></tr>`,
              )
              .join("")}</tbody></table></div>`
          : "";
      $(".dd").innerHTML =
        `<div class="dd-top">${sev(a.severity)} ${res(a.result)} <code>${esc(a.action)}</code></div>${X.kv(
          [
            ["When", X.date(a.created_at)],
            [
              "Actor",
              esc(a.actor_label || "—") +
                `<br><small>${esc(a.actor_type || "")}${a.actor_id ? " #" + a.actor_id : ""}</small>`,
            ],
            [
              "Resource",
              esc(
                [a.resource_type, a.resource_id].filter(Boolean).join(" · ") ||
                  "—",
              ),
            ],
            ["IP address", esc(a.ip_address)],
            ["Request ID", `<code>${esc(a.request_id || "—")}</code>`],
            ["Client", esc(a.user_agent), true],
            a.error_code
              ? [
                  "Error",
                  esc(
                    `${a.error_code}${a.error_message ? " — " + a.error_message : ""}`,
                  ),
                  true,
                ]
              : null,
          ],
        )}
        ${ch}${a.context ? `<h4 class="sub-h">Context</h4>${X.json(a.context)}` : ""}
        <div class="mfoot"><button type="button" class="b3" data-act="close">Close</button></div>`;
    } catch (e) {
      $(".dd").innerHTML = X.error(e, "close");
    }
  };
})();
