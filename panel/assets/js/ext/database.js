"use strict";
/* Database workspace: overview, table browser/editor, maintenance (OTP-gated), seeding. No raw SQL. */
(() => {
  const E = NEA_EXT,
    A = E.actions;
  const S = {
    tab: "overview",
    table: null,
    view: "data",
    struct: null,
    q: { skip: 0, limit: 50 },
    sel: new Set(),
    rows: null,
    filter: null,
  };
  const PROT = {
    readonly: ["Read-only", "warn"],
    blocked: ["Hidden", "bad"],
    none: ["Editable", "ok"],
  };
  const TABS = [
    ["overview", "Overview"],
    ["tables", "Tables"],
    ["maintenance", "Maintenance"],
    ["seed", "Seed & reset"],
  ];

  const shell = (
    inner,
  ) => `<div class="card glass s12">${X.head("set", "Database", "Inspect, edit and maintain MySQL safely — no raw SQL, protected tables are guarded.")}
    <div class="seg dbtabs">${TABS.filter(
      ([k]) =>
        k !== "maintenance" ||
        can("mysql:maintenance") ||
        can("support:delete") ||
        can("crashes:delete") ||
        can("mysql:reset") ||
        can("backup:delete"),
    )
      .filter(([k]) => k !== "seed" || can("mysql:seed") || can("mysql:reset"))
      .map(
        ([k, t]) =>
          `<button type="button" data-act="db-tab" data-t="${k}" class="${S.tab === k ? "on" : ""}">${t}</button>`,
      )
      .join("")}</div>
    <div id="db-body" class="dbbody">${inner}</div></div>`;

  E.pages["Database"] = async () => shell(X.skeleton(6));
  E.init["Database"] = () => render();

  async function render() {
    const body = $("#db-body");
    if (!body) return;
    body.innerHTML = X.skeleton(6);
    try {
      body.innerHTML = await { overview, tables, maintenance, seed }[S.tab]();
      enhanceAllSelects?.(body);
    } catch (e) {
      body.innerHTML = X.error(e, "db-refresh");
    }
  }
  A["db-tab"] = (el) => {
    S.tab = el.dataset.t;
    S.table = null;
    $$(".dbtabs button").forEach((b) => b.classList.toggle("on", b === el));
    render();
  };
  A["db-refresh"] = () => render();

  /* ---------------------------------------------------------------- overview */
  async function overview() {
    const o = await api.get("/admin/mysql/overview");
    const h = o.health || {};
    const c = (l, v, s) =>
      `<div class="xs"><span>${l}</span><b>${v}</b>${s ? `<small>${esc(s)}</small>` : ""}</div>`;
    return `<div class="xstats">${c("Connection", o.connected ? "Connected" : "Down")}${c("Engine", esc(`${o.engine} ${o.version || ""}`))}
      ${c("Database", esc(o.database || "—"))}${c("Tables", o.table_count)}${c("Total size", X.bytes(o.size_bytes), `${X.bytes(o.data_bytes)} data · ${X.bytes(o.index_bytes)} index`)}
      ${h.uptime_seconds != null ? c("Uptime", fmtDuration(h.uptime_seconds)) : ""}${h.threads_connected != null ? c("Connections", `${h.threads_connected}${h.max_connections ? " / " + h.max_connections : ""}`) : ""}
      ${h.slow_queries != null ? c("Slow queries", h.slow_queries) : ""}</div>
      <p class="hint">${esc((o.notes || []).join(" "))}</p>${tableList(o.tables)}`;
  }

  const tableList = (list) =>
    `<div class="tw"><table class="dtab"><thead><tr><th>Table</th><th>Rows</th><th>Size</th><th>Engine</th><th>Access</th></tr></thead><tbody>${list
      .map(
        (
          t,
        ) => `<tr class="clk" data-act="db-open" data-t="${esc(t.name)}" tabindex="0"><td><b>${esc(t.name)}</b></td>
      <td>${t.rows_exact ? "" : "≈ "}${t.rows.toLocaleString()}</td><td>${X.bytes(t.data_bytes + t.index_bytes)}</td><td>${esc(t.engine || "—")}</td>
      <td>${X.pill(...(PROT[t.protection] || PROT.none))}</td></tr>`,
      )
      .join("")}</tbody></table></div>`;

  async function tables() {
    if (S.table) return tableView();
    return tableList(await api.get("/admin/mysql/tables"));
  }
  A["db-open"] = (el) => {
    S.tab = "tables";
    S.table = el.dataset.t;
    S.view = "data";
    S.struct = null;
    S.q = { skip: 0, limit: 50 };
    S.sel.clear();
    S.filter = null;
    $$(".dbtabs button").forEach((b) =>
      b.classList.toggle("on", b.dataset.t === "tables"),
    );
    render();
  };
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches?.("tr.clk[data-act=db-open]"))
      e.target.click();
  });

  /* -------------------------------------------------------------- table view */
  async function tableView() {
    S.struct =
      S.struct ||
      (await api.get(
        `/admin/mysql/tables/${encodeURIComponent(S.table)}/structure`,
      ));
    const st = S.struct,
      [pt, pk] = PROT[st.protection.level] || PROT.none;
    return `<div class="crumb"><button type="button" class="b3" data-act="db-back">← All tables</button><h4>${esc(S.table)}</h4>${X.pill(pt, pk)}
      <span class="mut">${esc(st.protection.reason || "")}</span></div>
      <div class="seg"><button type="button" data-act="db-view" data-v="data" class="${S.view === "data" ? "on" : ""}">Data</button>
      <button type="button" data-act="db-view" data-v="structure" class="${S.view === "structure" ? "on" : ""}">Structure</button></div>
      <div id="db-view">${S.view === "data" ? '<div class="listbox">' + X.skeleton(6) + "</div>" : structure(st)}</div>`;
  }
  A["db-back"] = () => {
    S.table = null;
    render();
  };
  A["db-view"] = async (el) => {
    S.view = el.dataset.v;
    $$("[data-act=db-view]").forEach((b) => b.classList.toggle("on", b === el));
    $("#db-view").innerHTML =
      S.view === "data"
        ? '<div class="listbox">' + X.skeleton(6) + "</div>"
        : structure(S.struct);
    if (S.view === "data") loadRows();
  };
  E.init["__db_rows"] = () => loadRows();
  const _render = render;
  render = async function () {
    await _render();
    if (S.tab === "tables" && S.table && S.view === "data") loadRows();
  };

  function structure(st) {
    const cols = st.columns
      .map(
        (
          c,
        ) => `<tr><td><b>${esc(c.name)}</b>${c.primary_key ? " 🔑" : ""}</td><td><code>${esc(c.type)}</code></td><td>${c.nullable ? "yes" : "no"}</td><td>${esc(c.default ?? "—")}</td>
      <td>${
        [c.unique && "unique", c.auto_increment && "auto", c.hidden && "hidden"]
          .filter(Boolean)
          .map((t) => X.pill(t))
          .join(" ") || "—"
      }</td></tr>`,
      )
      .join("");
    const fk = st.foreign_keys
      .map(
        (f) =>
          `<li><code>${esc(f.columns.join(", "))}</code> → <b>${esc(f.ref_table)}</b>(${esc(f.ref_columns.join(", "))})${f.on_delete ? ` <small>on delete ${esc(f.on_delete)}</small>` : ""}</li>`,
      )
      .join("");
    const ix = st.indexes
      .map(
        (i) =>
          `<li><code>${esc(i.name || "")}</code> (${esc(i.columns.join(", "))})${i.unique ? " " + X.pill("unique") : ""}</li>`,
      )
      .join("");
    const rb = st.referenced_by
      .map(
        (r) => `<li><b>${esc(r.table)}</b>.${esc(r.columns.join(", "))}</li>`,
      )
      .join("");
    return `<div class="tw"><table><thead><tr><th>Column</th><th>Type</th><th>Null</th><th>Default</th><th>Flags</th></tr></thead><tbody>${cols}</tbody></table></div>
      <div class="two"><div><h4 class="sub-h">Foreign keys</h4><ul class="ul">${fk || "<li>None</li>"}</ul><h4 class="sub-h">Referenced by</h4><ul class="ul">${rb || "<li>None</li>"}</ul></div>
      <div><h4 class="sub-h">Indexes</h4><ul class="ul">${ix || "<li>None</li>"}</ul></div></div>
      ${st.create_sql ? `<details><summary>CREATE TABLE statement</summary>${X.json(st.create_sql)}</details>` : ""}`;
  }

  /* -------------------------------------------------------------------- rows */
  function qparams() {
    const f = S.filter
      ? [
          `${S.filter.col}:${S.filter.op}${S.filter.op === "null" || S.filter.op === "notnull" ? "" : ":" + S.filter.val}`,
        ]
      : [];
    return { ...S.q, f };
  }
  async function loadRows() {
    const box = $("#db-view .listbox") || $("#db-view");
    if (!box || S.view !== "data") return;
    try {
      const r = await api.get(
        `/admin/mysql/tables/${encodeURIComponent(S.table)}/rows` +
          X.qs(qparams()),
      );
      S.rows = r;
      const st = S.struct,
        colsOpt = st.columns
          .filter((c) => !c.hidden)
          .map(
            (c) =>
              `<option value="${esc(c.name)}"${S.filter?.col === c.name ? " selected" : ""}>${esc(c.name)}</option>`,
          )
          .join("");
      const ops = [
        ["eq", "="],
        ["ne", "≠"],
        ["like", "contains"],
        ["gt", ">"],
        ["lt", "<"],
        ["null", "is null"],
        ["notnull", "not null"],
      ];
      const edit = r.editable && can("mysql:write");
      $("#db-view").innerHTML = `<div class="fbar">
        <label class="fl grow"><span>Search</span><input class="in" id="db-search" value="${esc(S.q.search || "")}" placeholder="Search text columns"></label>
        <label class="fl"><span>Filter column</span><select class="in" id="db-fcol"><option value="">None</option>${colsOpt}</select></label>
        <label class="fl"><span>Operator</span><select class="in" id="db-fop">${ops.map(([v, t]) => `<option value="${v}"${S.filter?.op === v ? " selected" : ""}>${t}</option>`).join("")}</select></label>
        <label class="fl"><span>Value</span><input class="in" id="db-fval" value="${esc(S.filter?.val || "")}"></label>
        <button type="button" class="b2" data-act="db-apply">Apply</button>
        ${edit ? `<button type="button" class="btn" data-act="db-new">${ic("plus")}New row</button>` : ""}
        ${can("mysql:export") ? `<button type="button" class="b3" data-act="db-export" data-fmt="csv">${ic("down")}CSV</button><button type="button" class="b3" data-act="db-export" data-fmt="json">${ic("down")}JSON</button>` : ""}
        ${edit && S.sel.size ? `<button type="button" class="btn danger" data-act="db-bulk">Delete ${S.sel.size} selected</button>` : ""}</div>
        ${r.hidden_columns.length ? `<p class="hint">Hidden for safety: ${r.hidden_columns.map((c) => `<code>${esc(c)}</code>`).join(" ")}</p>` : ""}
        ${
          r.rows.length
            ? `<div class="tw"><table class="dtab"><thead><tr>${edit ? '<th class="ck"></th>' : ""}${r.columns
                .map(
                  (c) =>
                    `<th><button type="button" class="th" data-act="db-sort" data-c="${esc(c.name)}">${esc(c.name)}${S.q.sort === c.name ? (S.q.order === "asc" ? " ↑" : " ↓") : ""}</button></th>`,
                )
                .join("")}</tr></thead><tbody>${r.rows
                .map((row, i) => {
                  const key = keyOf(row);
                  return `<tr class="clk" data-act="db-row" data-i="${i}" tabindex="0">${edit ? `<td class="ck"><input type="checkbox" data-sel="${esc(JSON.stringify(key))}" ${S.sel.has(JSON.stringify(key)) ? "checked" : ""} aria-label="Select row"></td>` : ""}${r.columns
                    .map((c) => `<td class="cell">${cell(row[c.name])}</td>`)
                    .join("")}</tr>`;
                })
                .join("")}</tbody></table></div>`
            : X.empty("No rows.")
        }
        ${X.pager(r.total, r.skip ?? S.q.skip, S.q.limit, "db-page")}`;
      enhanceAllSelects?.($("#db-view"));
    } catch (e) {
      $("#db-view").innerHTML = X.error(e, "db-refresh");
    }
  }
  const keyOf = (row) =>
    Object.fromEntries(S.rows.primary_key.map((k) => [k, row[k]]));
  const cell = (v) =>
    v === null
      ? '<span class="nul">NULL</span>'
      : typeof v === "object"
        ? `<code>${esc(JSON.stringify(v)).slice(0, 120)}</code>`
        : esc(String(v)).slice(0, 160);

  document.addEventListener(
    "input",
    X.debounce((e) => {
      if (e.target.id === "db-search") {
        S.q.search = e.target.value.trim() || undefined;
        S.q.skip = 0;
        loadRows();
      }
    }, 350),
  );
  document.addEventListener("change", (e) => {
    const k = e.target.dataset?.sel;
    if (!k) return;
    e.target.checked ? S.sel.add(k) : S.sel.delete(k);
    const b = $('[data-act="db-bulk"]');
    if (b) b.textContent = `Delete ${S.sel.size} selected`;
    else loadRows();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches?.("tr.clk[data-act=db-row]"))
      e.target.click();
  });
  A["db-page"] = (el) => {
    S.q.skip = parseInt(el.dataset.skip, 10) || 0;
    loadRows();
  };
  A["db-sort"] = (el) => {
    const c = el.dataset.c;
    S.q.order = S.q.sort === c && S.q.order === "desc" ? "asc" : "desc";
    S.q.sort = c;
    S.q.skip = 0;
    loadRows();
  };
  A["db-apply"] = () => {
    const col = $("#db-fcol").value;
    S.filter = col
      ? { col, op: $("#db-fop").value, val: $("#db-fval").value }
      : null;
    S.q.skip = 0;
    loadRows();
  };
  A["db-export"] = (el) => {
    const { skip, limit, ...rest } = qparams();
    return X.busy(el, () =>
      api.download(
        `/admin/mysql/tables/${encodeURIComponent(S.table)}/export` +
          X.qs({ ...rest, format: el.dataset.fmt }),
        `${S.table}.${el.dataset.fmt}`,
      ),
    );
  };

  /* ----------------------------------------------------------------- editing */
  function recordForm(row, creating) {
    const cols = S.struct.columns.filter(
      (c) => !c.hidden && !c.generated && !(creating && c.auto_increment),
    );
    const fields = cols.map((c) => {
      const v = row ? row[c.name] : null;
      const ro = !creating && c.primary_key;
      const isNull = v === null || v === undefined;
      const long = /text|json/i.test(c.type);
      const ctl = /bool|tinyint\(1\)/i.test(c.type)
        ? `<select class="in" name="${esc(c.name)}" ${ro ? "disabled" : ""}><option value="1"${v === true || v === 1 ? " selected" : ""}>true</option><option value="0"${v === false || v === 0 ? " selected" : ""}>false</option></select>`
        : long
          ? `<textarea class="in" name="${esc(c.name)}" rows="3" ${ro ? "readonly" : ""}>${esc(isNull ? "" : typeof v === "object" ? JSON.stringify(v, null, 2) : v)}</textarea>`
          : `<input class="in" name="${esc(c.name)}" value="${esc(isNull ? "" : v)}" ${ro ? "readonly" : ""}>`;
      return `<div class="${long ? "full" : ""} rf"><label>${esc(c.name)} <small>${esc(c.type)}${c.primary_key ? " · key" : ""}${c.nullable ? "" : " · required"}</small></label>${ctl}
        ${c.nullable && !ro ? `<label class="nl"><input type="checkbox" data-null="${esc(c.name)}" ${isNull && !creating ? "checked" : creating ? "checked" : ""}> NULL</label>` : ""}</div>`;
    });
    return fields.join("");
  }
  function collect(form, creating) {
    const out = {};
    for (const c of S.struct.columns) {
      const el = form.elements[c.name];
      if (!el || el.disabled || el.readOnly) continue;
      const nul = form.querySelector(`[data-null="${CSS.escape(c.name)}"]`);
      if (nul?.checked) {
        out[c.name] = null;
        continue;
      }
      if (creating && el.value === "" && (!c.nullable || c.default != null))
        continue; // let the DB default apply
      out[c.name] = el.value;
    }
    return out;
  }
  function editor(row, creating) {
    const edit = S.rows.editable && can("mysql:write");
    openModal(
      `<form id="recform" novalidate>${modalHeader(creating ? `New row in ${S.table}` : `${S.table} · record`)}
      <div class="mf rfg">${recordForm(row, creating)}</div><div class="err" id="merr" role="alert"></div>
      <div class="mfoot">${!creating && edit ? `<button type="button" class="btn danger" id="rec-del" style="margin-right:auto">Delete</button>` : ""}
      <button type="button" class="b3" data-act="close">${edit ? "Cancel" : "Close"}</button>${edit ? `<button class="btn" type="submit">${creating ? "Insert" : "Save"}</button>` : ""}</div></form>`,
      "lg",
    );
    const form = $("#recform");
    if (!edit)
      $$("input,textarea,select", form).forEach((x) => (x.disabled = true));
    form.addEventListener("input", (e) => {
      const n = form.querySelector(
        `[data-null="${CSS.escape(e.target.name || "")}"]`,
      );
      if (n && e.target.type !== "checkbox") n.checked = false;
    });
    form.onsubmit = async (e) => {
      e.preventDefault();
      try {
        const values = collect(form, creating);
        if (creating)
          await api.post(
            `/admin/mysql/tables/${encodeURIComponent(S.table)}/rows`,
            { values },
          );
        else {
          const key = keyOf(row);
          for (const k of Object.keys(key)) delete values[k];
          await api.patch(
            `/admin/mysql/tables/${encodeURIComponent(S.table)}/rows`,
            { key, values },
          );
        }
        toast(creating ? "Row inserted" : "Row saved");
        closeModal();
        loadRows();
      } catch (err) {
        $("#merr").textContent = err.message;
      }
    };
    $("#rec-del")?.addEventListener("click", () =>
      confirmBox({
        title: "Delete this row?",
        msg: "This cannot be undone.",
        ok: "Delete",
        onOk: async () => {
          await api.del(
            `/admin/mysql/tables/${encodeURIComponent(S.table)}/rows`,
            { key: keyOf(row) },
          );
          toast("Row deleted");
          loadRows();
        },
      }),
    );
  }
  A["db-row"] = async (el, ev) => {
    if (ev.target.closest(".ck")) return;
    const row = S.rows.rows[+el.dataset.i];
    try {
      const full = await api.get(
        `/admin/mysql/tables/${encodeURIComponent(S.table)}/record?key=${encodeURIComponent(JSON.stringify(keyOf(row)))}`,
      );
      editor(full.record, false);
    } catch {
      editor(row, false);
    }
  };
  A["db-new"] = () => editor(null, true);
  A["db-bulk"] = () => {
    const keys = [...S.sel].map((k) => JSON.parse(k));
    const phrase = `DELETE ${keys.length} ROWS`;
    formModal({
      title: `Delete ${keys.length} rows`,
      okLabel: "Delete",
      fields: [
        { k: "confirm", l: `Type ${phrase} to confirm`, req: true, full: true },
      ],
      onSubmit: async (v) => {
        try {
          const r = await api.post(
            `/admin/mysql/tables/${encodeURIComponent(S.table)}/rows/bulk-delete`,
            { keys, confirm: v.confirm },
          );
          toast(`${r.deleted} deleted`);
          S.sel.clear();
          loadRows();
        } catch (e) {
          return e.message;
        }
      },
    });
  };

  /* ------------------------------------------------------------- maintenance */
  async function maintenance() {
    const [ops, st] = await Promise.all([
      api.get("/admin/maintenance/operations"),
      api.get("/admin/maintenance/status"),
    ]);
    const groups = {};
    ops
      .filter(
        (o) =>
          !o.id.startsWith("backup.") &&
          !o.id.startsWith("seed.") &&
          o.id !== "reset.content",
      )
      .forEach((o) => (groups[o.group] ||= []).push(o));
    return `${st.maintenance_mode ? `<p class="note warn">A maintenance operation is running: ${esc(st.active_operation?.owner || "")}</p>` : ""}
      <p class="hint">Every action shows exactly what will be affected, needs a typed phrase and a one-time code emailed to you, and is written to the audit log. Registered devices, administrators, roles, content and audit logs are never touched by cleanup.</p>
      ${Object.entries(groups)
        .map(
          ([g, list]) =>
            `<h4 class="sub-h">${esc(g)}</h4><div class="ops">${list.map(opCard).join("")}</div>`,
        )
        .join("")}`;
  }
  const opCard = (
    o,
  ) => `<div class="op ${o.destructive ? "d" : ""}"><div><b>${esc(o.label)}</b><small>${esc(o.description)}</small>
    ${o.enabled ? "" : `<small class="bad">${esc(o.disabled_reason)}</small>`}</div>
    <button type="button" class="${o.destructive ? "btn danger" : "b2"}" data-act="db-op" data-op="${esc(o.id)}" ${o.enabled ? "" : "disabled"}>Review…</button></div>`;
  A["db-op"] = (el) =>
    NEA_UI.destructive({ operation: el.dataset.op, onDone: () => render() });

  /* -------------------------------------------------------------------- seed */
  async function seed() {
    const [ds, content] = await Promise.all([
      api.get("/admin/seed/datasets").catch(() => []),
      api.get("/admin/maintenance/operations"),
    ]);
    const reset = content.find((o) => o.id === "reset.content"),
      full = content.find((o) => o.id === "reset.full_dev"),
      re = content.find((o) => o.id === "seed.reset_and_reseed");
    return `<p class="hint">Seeding only adds <b>missing</b> rows — it never overwrites content you edited in the panel.</p>
      <div class="tw"><table><thead><tr><th></th><th>Dataset</th><th>Description</th><th>In database</th></tr></thead><tbody>${ds
        .map(
          (d) =>
            `<tr><td><input type="checkbox" class="sd" value="${esc(d.key)}" ${d.default ? "checked" : ""} aria-label="${esc(d.key)}"></td><td><b>${esc(d.label || d.key)}</b></td><td class="wrap">${esc(d.description || "")}</td><td>${d.present ?? "—"}${d.expected ? " / " + d.expected : ""}</td></tr>`,
        )
        .join("")}</tbody></table></div>
      <div class="fbar"><button type="button" class="b3" data-act="seed-validate">Validate datasets</button><button type="button" class="b2" data-act="seed-run" data-dry="1">Dry run</button>
        ${can("mysql:seed") ? `<button type="button" class="btn" data-act="seed-run">Seed missing rows</button>` : ""}</div><div id="seed-out"></div>
      ${
        can("mysql:reset") || can("mysql:seed")
          ? `<h4 class="sub-h">Reset</h4><div class="ops">
        ${re ? opCard(re) : ""}${reset ? `<div class="op d"><div><b>${esc(reset.label)}</b><small>${esc(reset.description)}</small></div><button type="button" class="btn danger" data-act="db-reset-content">Choose tables…</button></div>` : ""}
        ${full ? opCard(full) : ""}</div>`
          : ""
      }`;
  }
  const picked = () => $$(".sd:checked").map((x) => x.value);
  const showReport = (r) => {
    $("#seed-out").innerHTML =
      `<div class="tw"><table><thead><tr><th>Dataset</th><th>Created</th><th>Updated</th><th>Skipped</th><th>Failed</th></tr></thead><tbody>${(
        r.datasets || []
      )
        .map(
          (d) =>
            `<tr><td>${esc(d.key)}${(d.errors || []).length ? `<br><small class="bad">${esc(d.errors[0])}</small>` : ""}</td><td>${d.created ?? 0}</td><td>${d.updated ?? 0}</td><td>${d.skipped ?? 0}</td><td>${d.failed ? X.pill(d.failed, "bad") : 0}</td></tr>`,
        )
        .join("")}</tbody></table></div>`;
  };
  A["seed-validate"] = async (el) =>
    X.busy(el, async () => {
      const r = await api.get("/admin/seed/validate");
      $("#seed-out").innerHTML = r.ok
        ? '<p class="note ok">All datasets are valid.</p>'
        : `<p class="note bad">${esc((r.problems || []).join("; ") || "Validation failed")}</p>`;
    });
  A["seed-run"] = (el) =>
    X.busy(el, async () => {
      const only = picked();
      if (!only.length) return toast("Select at least one dataset", true);
      const r = await api.post("/admin/seed/run", {
        only,
        dry_run: el.dataset.dry === "1",
      });
      showReport(r);
      toast(
        el.dataset.dry === "1"
          ? "Dry run complete — nothing written"
          : "Seed complete",
        !r.ok,
      );
    });
  A["db-reset-content"] = async () => {
    const o = (await api.get("/admin/maintenance/operations")).find(
      (x) => x.id === "reset.content",
    );
    formModal({
      title: "Reset content tables",
      okLabel: "Continue",
      fields: [
        {
          k: "tables",
          l: "Tables (comma separated)",
          req: true,
          full: true,
          h: `Available: ${(o.scope_schema?.tables || []).join(", ")}`,
        },
      ],
      onSubmit: async (v) => {
        const tables = v.tables
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
        setTimeout(
          () =>
            NEA_UI.destructive({
              operation: "reset.content",
              scope: { tables },
              onDone: () => render(),
            }),
          80,
        );
      },
    });
  };
})();
