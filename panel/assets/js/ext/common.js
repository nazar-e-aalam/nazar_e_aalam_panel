/* Shared helpers for extension pages. Loaded BEFORE app.js; everything here runs lazily, so it can use
   app.js globals (esc, ic, $, api, toast, openModal, closeModal, can, go, state, plural) at call time. */
"use strict";
window.NEA_EXT = { pages: {}, actions: {}, init: {}, nav: [] };

const X = {
  bytes(n) {
    n = Number(n) || 0;
    if (n < 1024) return n + " B";
    const u = ["KB", "MB", "GB", "TB"];
    let i = -1;
    do {
      n /= 1024;
      i++;
    } while (n >= 1024 && i < u.length - 1);
    return n.toFixed(n >= 100 ? 0 : 1) + " " + u[i];
  },
  date(s, withTime = true) {
    if (!s) return "—";
    const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : s + "Z");
    if (isNaN(d)) return esc(s);
    return d.toLocaleString(
      undefined,
      withTime
        ? {
            year: "numeric",
            month: "short",
            day: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
          }
        : { year: "numeric", month: "short", day: "2-digit" },
    );
  },
  ago(s) {
    if (!s) return "never";
    const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : s + "Z");
    const sec = Math.max(0, (Date.now() - d) / 1000);
    if (sec < 60) return "just now";
    if (sec < 3600) return Math.floor(sec / 60) + " min ago";
    if (sec < 86400) return Math.floor(sec / 3600) + " h ago";
    if (sec < 86400 * 30) return Math.floor(sec / 86400) + " d ago";
    return X.date(s, false);
  },
  pill(text, kind = "") {
    return `<span class="pill ${kind}">${esc(text)}</span>`;
  },
  /* Keep a single tag of kv rows */
  kv(rows) {
    return `<div class="kv">${rows
      .filter(Boolean)
      .map(
        ([k, v, full]) =>
          `<div${full ? ' class="full"' : ""}><label>${esc(k)}</label><b>${v == null || v === "" ? "—" : v}</b></div>`,
      )
      .join("")}</div>`;
  },
  head(icon, title, sub, actions = "") {
    return `<div class="eh"><div class="ic">${ic(icon)}</div><div><h3>${esc(title)}</h3><p>${esc(sub)}</p></div>
      <div class="eh-act">${actions}</div></div>`;
  },
  empty(msg, icon = "search") {
    return `<div class="empty">${ic(icon)} ${esc(msg)}</div>`;
  },
  denied(perm) {
    return `<div class="card glass s12"><div class="empty">${ic("lock")}
      <b style="display:block;margin:12px 0 6px">You don't have permission to view this.</b>
      <small>Ask an administrator for <code>${esc(perm)}</code>.</small></div></div>`;
  },
  error(e, retryAct = "reload") {
    return `<div class="empty">${ic("x")} ${esc(e.message || "Something went wrong")}
      <button type="button" class="b3" data-act="${retryAct}">${ic("refresh")}Retry</button></div>`;
  },
  skeleton(rows = 6) {
    return `<div class="sk">${Array.from({ length: rows }, () => "<i></i>").join("")}</div>`;
  },
  qs(params) {
    const u = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v == null || v === "" || v === false) continue;
      if (Array.isArray(v)) v.forEach((x) => u.append(k, x));
      else u.append(k, v);
    }
    const s = u.toString();
    return s ? "?" + s : "";
  },
  pager(total, skip, limit, act) {
    if (total <= limit)
      return `<div class="pg"><small>${plural(total, "result")}</small></div>`;
    const page = Math.floor(skip / limit) + 1,
      pages = Math.ceil(total / limit);
    return `<div class="pg"><small>${skip + 1}–${Math.min(total, skip + limit)} of ${total}</small>
      <span><button type="button" class="b3" data-act="${act}" data-skip="${Math.max(0, skip - limit)}" ${page <= 1 ? "disabled" : ""}>Prev</button>
      <small>Page ${page} / ${pages}</small>
      <button type="button" class="b3" data-act="${act}" data-skip="${skip + limit}" ${page >= pages ? "disabled" : ""}>Next</button></span></div>`;
  },
  debounce(fn, ms = 300) {
    let t;
    return (...a) => {
      clearTimeout(t);
      t = setTimeout(() => fn(...a), ms);
    };
  },
  /* Run async work while a button shows a spinner. */
  async busy(btn, fn) {
    if (btn) {
      btn.disabled = true;
      btn.classList.add("load");
    }
    try {
      return await fn();
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.classList.remove("load");
      }
    }
  },
  json(v) {
    return `<pre class="code">${esc(typeof v === "string" ? v : JSON.stringify(v, null, 2))}</pre>`;
  },
  /* Poll a backup/restore job until it finishes. */
  async pollJob(id, onTick) {
    for (let i = 0; i < 1800; i++) {
      const j = await api.get(`/admin/backups/jobs/${id}`);
      onTick && onTick(j);
      if (j.status !== "running") return j;
      await new Promise((r) => setTimeout(r, 1500));
    }
    throw new Error("Timed out waiting for the job.");
  },
};

/* Destructive operation dialog: preview -> typed phrase -> emailed OTP -> execute.
   NEA_UI.destructive({ operation, scope, title, onDone }) */
window.NEA_UI = {
  async destructive({ operation, scope = {}, title, onDone }) {
    let pv;
    try {
      pv = await api.post("/admin/maintenance/preview", { operation, scope });
    } catch (e) {
      if (e.code === "reauth_required")
        return toast(
          "Please sign in again to confirm your identity, then retry.",
          true,
        );
      return toast(e.message, true);
    }
    const rows = pv.tables
      .map(
        (t) =>
          `<tr><td><code>${esc(t.table)}</code></td><td>${t.rows.toLocaleString()}</td></tr>`,
      )
      .join("");
    const bk = pv.requires_backup
      ? `<div class="note ${pv.backup.ok ? "ok" : "bad"}">${
          pv.backup.ok
            ? `Recent backup found (${pv.backup.age_hours} h old).`
            : `A backup newer than ${pv.backup.required_max_age_hours} h is required first. Create one in Backups.`
        }</div>`
      : "";
    openModal(
      `${modalHeader(title || pv.label)}
      <div class="dzx">
        ${pv.tables.length ? `<div class="tw"><table><thead><tr><th>Table</th><th>Rows affected</th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
        ${pv.warnings.map((w) => `<p class="note warn">${esc(w)}</p>`).join("")}
        ${
          pv.preserved?.length
            ? `<p class="hint">Never touched: ${pv.preserved
                .slice(0, 8)
                .map((t) => `<code>${esc(t)}</code>`)
                .join(" ")}</p>`
            : ""
        }
        ${bk}
        <div id="dz-step1">
          <label for="dz-phrase">Type <code>${esc(pv.confirm_phrase)}</code> to continue</label>
          <input class="in" id="dz-phrase" autocomplete="off" spellcheck="false">
          <div class="mfoot"><button type="button" class="b3" data-act="close">Cancel</button>
            <button type="button" class="btn danger" id="dz-send" disabled>Email me a code</button></div>
        </div>
        <div id="dz-step2" hidden>
          <p class="hint" id="dz-sent"></p>
          <label for="dz-otp">6-digit code</label>
          <input class="in" id="dz-otp" inputmode="numeric" maxlength="8" autocomplete="one-time-code">
          <div class="err" id="dz-err" role="alert"></div>
          <div class="mfoot"><button type="button" class="b3" data-act="close">Cancel</button>
            <button type="button" class="btn danger" id="dz-go">Run operation</button></div>
        </div>
      </div>`,
      "md",
    );
    const phrase = $("#dz-phrase"),
      send = $("#dz-send");
    const blocked = pv.requires_backup && !pv.backup.ok;
    phrase.addEventListener("input", () => {
      send.disabled = blocked || phrase.value.trim() !== pv.confirm_phrase;
    });
    let otp;
    send.onclick = () =>
      X.busy(send, async () => {
        try {
          otp = await api.post("/admin/maintenance/otp", { operation, scope });
          $("#dz-step1").hidden = true;
          $("#dz-step2").hidden = false;
          $("#dz-sent").textContent =
            `A code was emailed to ${otp.email_hint || "you"}. It expires in ${Math.round((otp.expires_in || 300) / 60)} min.`;
          $("#dz-otp").focus();
        } catch (e) {
          toast(e.message, true);
        }
      });
    $("#dz-go").onclick = (ev) =>
      X.busy(ev.currentTarget, async () => {
        try {
          const r = await api.post("/admin/maintenance/execute", {
            operation,
            scope,
            otp_id: otp.otp_id,
            otp: $("#dz-otp").value.trim(),
            confirm: phrase.value.trim(),
          });
          closeModal();
          toast(
            r.job_id
              ? "Started — follow progress on the Backups page."
              : "Done.",
          );
          onDone && onDone(r);
        } catch (e) {
          $("#dz-err").textContent = e.message;
        }
      });
  },
};
