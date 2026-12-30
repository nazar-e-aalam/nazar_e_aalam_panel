"use strict";
/* Backups workspace: health, create/verify/download, schedule, restore & migration. */
(() => {
  const E = NEA_EXT,
    A = E.actions;
  const S = { tab: "backups", sel: new Set(), items: [] };
  const TABS = [
    ["backups", "Backups"],
    ["schedule", "Schedule"],
    ["restore", "Restore & migration"],
  ];
  const HEALTH = {
    healthy: ["Healthy", "ok"],
    warning: ["Attention", "warn"],
    failing: ["Failing", "bad"],
    disabled: ["Auto-backup off", "off"],
    empty: ["No backups", "off"],
  };
  const kindPill = (k) =>
    X.pill(
      {
        manual: "Manual",
        scheduled: "Scheduled",
        migration: "Migration",
        pre_restore: "Pre-restore",
      }[k] || k,
      k === "pre_restore" ? "warn" : "",
    );

  E.pages["Backup"] = async () => `<div class="card glass s12">${X.head(
    "down",
    "Backups",
    "Logical database backups in a consistent snapshot, stored under their own isolated prefix.",
  )}
    <div class="seg dbtabs">${TABS.map(([k, t]) => `<button type="button" data-act="bk-tab" data-t="${k}" class="${S.tab === k ? "on" : ""}">${t}</button>`).join("")}</div>
    <div id="bk-body" class="dbbody">${X.skeleton(6)}</div></div>`;
  E.init["Backup"] = () => render();
  async function render() {
    const b = $("#bk-body");
    if (!b) return;
    try {
      b.innerHTML = await { backups, schedule, restore }[S.tab]();
      enhanceAllSelects?.(b);
    } catch (e) {
      b.innerHTML = X.error(e, "bk-refresh");
    }
  }
  A["bk-refresh"] = () => render();
  A["bk-tab"] = (el) => {
    S.tab = el.dataset.t;
    $$(".dbtabs button").forEach((b) => b.classList.toggle("on", b === el));
    render();
  };

  /* ---------------------------------------------------------------- backups */
  async function backups() {
    const [o, list] = await Promise.all([
      api.get("/admin/backups/overview"),
      api.get("/admin/backups"),
    ]);
    S.items = list.items;
    S.sel.clear();
    const [ht, hk] = HEALTH[o.health] || HEALTH.empty;
    const w = can("backup:write");
    return `<div class="health ${hk}"><b>${X.pill(ht, hk)}</b><span>${esc(o.health_reason)}</span></div>
      <div class="xstats">
        <div class="xs"><span>Backups</span><b>${o.total}</b><small>${X.bytes(o.total_bytes)} total</small></div>
        <div class="xs"><span>Last success</span><b>${o.last_success_at ? X.ago(o.last_success_at) : "never"}</b><small>${o.last_success_at ? X.date(o.last_success_at) : ""}</small></div>
        <div class="xs"><span>Next scheduled</span><b>${o.next_scheduled_at ? X.date(o.next_scheduled_at, false) : "off"}</b><small>${o.next_scheduled_at ? new Date(o.next_scheduled_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) + " " + esc(o.schedule.timezone) : ""}</small></div>
        <div class="xs"><span>Storage</span><b>${o.storage.backend === "r2" ? "Cloudflare R2" : "Local disk"}</b><small>${esc(o.storage.prefix)}</small></div></div>
      ${o.recent_failures.length ? `<p class="note bad">Last failure: ${esc(o.recent_failures[0].error || "unknown")} (${X.ago(o.recent_failures[0].started_at)})</p>` : ""}
      <div id="bk-job"></div>
      <div class="fbar">${w ? `<button type="button" class="btn" data-act="bk-create">${ic("plus")}Create backup now</button>` : ""}
        <span class="grow"></span>
        ${
          can("backup:delete")
            ? `<button type="button" class="b3" data-act="bk-del-sel" id="bk-del-sel" hidden>Delete selected</button>
          <button type="button" class="b3" data-act="bk-op" data-op="backup.delete_expired">Delete expired</button>
          <button type="button" class="b3 warn" data-act="bk-op" data-op="backup.delete_all">Delete all…</button>`
            : ""
        }</div>
      ${
        list.items.length
          ? `<div class="tw"><table class="dtab"><thead><tr>${can("backup:delete") ? '<th class="ck"></th>' : ""}<th>Backup</th><th>Type</th><th>Created</th><th>Size</th><th>Contents</th><th></th></tr></thead><tbody>${list.items
              .map(
                (
                  b,
                  i,
                ) => `<tr>${can("backup:delete") ? `<td class="ck"><input type="checkbox" data-bk="${esc(b.filename)}" aria-label="Select"></td>` : ""}
          <td><code>${esc(b.filename)}</code><small class="sub">${b.encrypted ? "🔒 encrypted · " : ""}sha256 ${esc((b.sha256 || "").slice(0, 12) || "—")}</small></td>
          <td>${kindPill(b.kind)}</td><td>${X.date(b.created_at)}</td><td>${X.bytes(b.size_bytes)}</td>
          <td>${b.tables ? `${b.tables} tables · ${Number(b.rows).toLocaleString()} rows` : "—"}</td>
          <td><span class="act-b">
            <button type="button" title="Verify integrity" data-act="bk-verify" data-f="${esc(b.filename)}">${ic("check")}</button>
            ${can("backup:download") ? `<button type="button" title="Download" data-act="bk-dl" data-f="${esc(b.filename)}">${ic("down")}</button>` : ""}
            ${can("backup:restore") ? `<button type="button" title="Restore" data-act="bk-restore" data-f="${esc(b.filename)}">${ic("refresh")}</button>` : ""}
            ${can("backup:delete") ? `<button type="button" class="d" title="Delete" data-act="bk-del" data-f="${esc(b.filename)}">${ic("trash")}</button>` : ""}</span></td></tr>`,
              )
              .join("")}</tbody></table></div>`
          : X.empty("No backups yet. Create the first one.", "down")
      }`;
  }
  document.addEventListener("change", (e) => {
    const f = e.target.dataset?.bk;
    if (!f) return;
    e.target.checked ? S.sel.add(f) : S.sel.delete(f);
    const b = $("#bk-del-sel");
    if (b) {
      b.hidden = !S.sel.size;
      b.textContent = `Delete ${S.sel.size} selected`;
    }
  });

  const showJob = (j) => {
    const el = $("#bk-job");
    if (el)
      el.innerHTML = `<div class="job"><div class="bar"><i style="width:${j.progress || 0}%"></i></div><small>${esc(j.message || j.status)} · ${j.progress || 0}%</small></div>`;
  };
  async function runJob(id, okMsg) {
    try {
      const j = await X.pollJob(id, showJob);
      if (j.status === "success") toast(okMsg);
      else toast(j.error || "Failed", true);
    } catch (e) {
      toast(e.message, true);
    }
    if ($("#bk-body")) render();
  }
  A["bk-create"] = (el) =>
    X.busy(el, async () => {
      const r = await api.post("/admin/backups", { kind: "manual" });
      showJob({ progress: 1, message: "Queued" });
      await runJob(r.job_id, "Backup created");
    });
  A["bk-verify"] = async (el) => {
    openModal(
      `${modalHeader("Verifying backup")}<div class="dd">${X.skeleton(4)}</div>`,
      "md",
    );
    try {
      const r = await api.post(
        `/admin/backups/${encodeURIComponent(el.dataset.f)}/verify`,
        {},
      );
      $(".dd").innerHTML =
        `<p class="note ${r.ok ? "ok" : "bad"}">${r.ok ? "Backup is intact and restorable." : "Problems found."}</p>${r.checks
          .map(
            (c) =>
              `<div class="li"><b>${c.ok ? "✓" : "✗"} ${esc(c.name)}</b><span>${esc(c.detail || "")}</span></div>`,
          )
          .join(
            "",
          )}<div class="mfoot"><button type="button" class="b3" data-act="close">Close</button></div>`;
    } catch (e) {
      $(".dd").innerHTML = X.error(e, "close");
    }
  };
  A["bk-dl"] = (el) =>
    X.busy(el, () =>
      api.download(
        `/admin/backups/${encodeURIComponent(el.dataset.f)}/download`,
        el.dataset.f,
      ),
    );
  A["bk-del"] = (el) =>
    formModal({
      title: "Delete backup",
      okLabel: "Delete",
      fields: [
        {
          k: "confirm",
          l: "Type the filename to confirm",
          req: true,
          full: true,
          h: el.dataset.f,
        },
      ],
      onSubmit: async (v) => {
        try {
          await api.del(`/admin/backups/${encodeURIComponent(el.dataset.f)}`, {
            confirm: v.confirm,
          });
          toast("Backup deleted");
          setTimeout(render, 50);
        } catch (e) {
          return e.message;
        }
      },
    });
  A["bk-del-sel"] = () =>
    NEA_UI.destructive({
      operation: "backup.delete_selected",
      scope: { filenames: [...S.sel] },
      onDone: render,
    });
  A["bk-op"] = (el) =>
    NEA_UI.destructive({ operation: el.dataset.op, onDone: render });
  A["bk-restore"] = (el) =>
    NEA_UI.destructive({
      operation: "backup.restore",
      scope: { filename: el.dataset.f },
      title: "Restore database",
      onDone: (r) => {
        if (r.job_id) watchRestore(r.job_id);
      },
    });

  async function watchRestore(id) {
    openModal(
      `${modalHeader("Restoring…")}<div class="dd"><div id="rs"></div><p class="hint">Keep this window open. A safety backup is taken first; if anything fails the restore is rolled back.</p></div>`,
      "md",
    );
    try {
      const j = await X.pollJob(id, (j) => {
        const r = $("#rs");
        if (r)
          r.innerHTML = `<div class="job"><div class="bar"><i style="width:${j.progress || 0}%"></i></div><small>${esc(j.message || j.status)} · ${j.progress || 0}%</small></div>`;
      });
      $(".dd").innerHTML =
        j.status === "success"
          ? `<p class="note ok">Restore complete. All sessions were revoked — you will be asked to sign in again.</p><div class="mfoot"><button type="button" class="btn" id="rs-ok">Sign in again</button></div>`
          : `<p class="note bad">${esc(j.error || "Restore failed")}</p><div class="mfoot"><button type="button" class="b3" data-act="close">Close</button></div>`;
      $("#rs-ok")?.addEventListener("click", () => {
        api.logout?.();
        api.redirectLogin?.();
      });
    } catch (e) {
      $(".dd").innerHTML = X.error(e, "close");
    }
  }

  /* --------------------------------------------------------------- schedule */
  async function schedule() {
    const o = await api.get("/admin/backups/overview"),
      s = o.schedule,
      w = can("backup:write");
    const days = [
      "Monday",
      "Tuesday",
      "Wednesday",
      "Thursday",
      "Friday",
      "Saturday",
      "Sunday",
    ];
    return `<form id="bk-sched" class="sched"><label class="sw"><input type="checkbox" name="enabled" ${s.enabled ? "checked" : ""} ${w ? "" : "disabled"}> Automatic weekly backup</label>
      <div class="fbar"><label class="fl"><span>Day</span><select class="in" name="weekday" ${w ? "" : "disabled"}>${days.map((d, i) => `<option value="${i}"${s.weekday === i ? " selected" : ""}>${d}</option>`).join("")}</select></label>
      <label class="fl"><span>Time (${esc(s.timezone)})</span><input class="in" type="time" name="time" value="${String(s.hour).padStart(2, "0")}:${String(s.minute).padStart(2, "0")}" ${w ? "" : "disabled"}></label>
      <label class="fl"><span>Keep last</span><input class="in" type="number" min="1" max="100" name="retention" value="${s.retention_count}" ${w ? "" : "disabled"}></label>
      ${w ? '<button class="btn" type="submit">Save schedule</button>' : ""}</div></form>
      <p class="hint">Next run: <b>${o.next_scheduled_at ? X.date(o.next_scheduled_at) : "none (disabled)"}</b>. Runs are triggered by the server's <code>nea-backup.timer</code> (systemd) so they survive worker restarts and never run twice. Old automatic backups beyond the retention count are pruned; migration and pre-restore archives are kept.</p>
      <h4 class="sub-h">Recent runs</h4>${
        o.runs.length
          ? `<div class="tw"><table><thead><tr><th>Started</th><th>Type</th><th>Status</th><th>Attempts</th><th>Detail</th></tr></thead><tbody>${o.runs
              .map(
                (r) =>
                  `<tr><td>${X.date(r.started_at)}</td><td>${kindPill(r.kind)}</td><td>${X.pill(r.status, r.status === "success" ? "ok" : r.status === "failed" ? "bad" : "warn")}</td><td>${r.attempt}</td><td class="wrap">${esc(r.error || r.filename || "")}</td></tr>`,
              )
              .join("")}</tbody></table></div>`
          : X.empty("No runs yet.")
      }`;
  }
  document.addEventListener("submit", async (e) => {
    if (e.target.id !== "bk-sched") return;
    e.preventDefault();
    const f = e.target,
      [h, m] = f.time.value.split(":").map(Number);
    try {
      await api.put("/admin/backups/schedule", {
        enabled: f.enabled.checked,
        weekday: +f.weekday.value,
        hour: h,
        minute: m,
        retention_count: +f.retention.value || null,
      });
      toast("Schedule saved");
      render();
    } catch (err) {
      toast(err.message, true);
    }
  });

  /* ---------------------------------------------------------------- restore */
  async function restore() {
    const cl = await api
      .get("/admin/backups/migration-checklist")
      .catch(() => ({ markdown: "" }));
    return `<div class="two"><div><h4 class="sub-h">Restore from a file</h4>
      <p class="hint">Upload a backup created by this panel (<code>.tar.gz</code> or <code>.tar.gz.enc</code>). It is validated and previewed before anything changes.</p>
      ${can("backup:restore") ? `<input type="file" id="bk-file" accept=".gz,.enc"><div id="bk-up"></div>` : "<p>You do not have permission to restore.</p>"}</div>
      <div><h4 class="sub-h">Migrate to another server</h4>
      <p class="hint">Create a migration export, then follow the checklist. Sessions are not carried over; people sign in again.</p>
      ${can("backup:write") ? `<button type="button" class="b2" data-act="bk-migrate">${ic("down")}Create migration export</button>` : ""}<div id="bk-job"></div></div></div>
      <details open><summary>Migration checklist</summary><div class="md">${renderMd(cl.markdown)}</div></details>`;
  }
  const renderMd = (m) =>
    esc(m)
      .replace(/^# (.*)$/gm, "<h4>$1</h4>")
      .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/^(\d+)\. (.*)$/gm, "<p class='li2'><i>$1</i>$2</p>");
  A["bk-migrate"] = (el) =>
    X.busy(el, async () => {
      const r = await api.post("/admin/backups/migration-export", {});
      showJob({ progress: 1, message: "Queued" });
      await runJob(
        r.job_id,
        "Migration export ready — download it from the Backups tab",
      );
    });
  document.addEventListener("change", async (e) => {
    if (e.target.id !== "bk-file" || !e.target.files[0]) return;
    const box = $("#bk-up");
    box.innerHTML = X.skeleton(3);
    try {
      const fd = new FormData();
      fd.append("file", e.target.files[0]);
      const r = await api.post("/admin/backups/upload", fd);
      if (!r.valid) {
        box.innerHTML = `<p class="note bad">${esc((r.problems || ["Invalid backup"]).join("; "))}</p>`;
        return;
      }
      const pv = await api.post("/admin/backups/restore/preview", {
        upload_id: r.upload_id,
      });
      box.innerHTML = `<p class="note ok">Valid backup from ${X.date(pv.manifest.created_at)} (${esc(pv.manifest.kind || "")}).</p>
        <div class="tw"><table><thead><tr><th>Table</th><th>Now</th><th>Backup</th></tr></thead><tbody>${pv.tables.map((t) => `<tr><td><code>${esc(t.table)}</code></td><td>${t.current_rows}</td><td>${t.backup_rows}</td></tr>`).join("")}</tbody></table></div>
        ${pv.warnings.map((w) => `<p class="note warn">${esc(w)}</p>`).join("")}
        <button type="button" class="btn danger" data-act="bk-restore-up" data-u="${esc(r.upload_id)}">Restore this file…</button>`;
    } catch (err) {
      box.innerHTML = X.error(err, "bk-refresh");
    }
  });
  A["bk-restore-up"] = (el) =>
    NEA_UI.destructive({
      operation: "backup.restore",
      scope: { upload_id: el.dataset.u },
      title: "Restore database from upload",
      onDone: (r) => {
        if (r.job_id) watchRestore(r.job_id);
      },
    });
})();
