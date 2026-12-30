/* Support workspace: live API only, scoped to host panel. */
let srTab = "overview",
  srSource = "github",
  srState = "open",
  srPage = 1,
  srDetail = null,
  srSearch = "",
  srLabel = "",
  srDraft = "";
const srBase = "/admin/support",
  srTemplates = {
    bug: [
      "Description",
      "Steps to reproduce",
      "Expected behavior",
      "Actual behavior",
    ],
    feature: ["Proposed feature", "Use case", "Expected benefit"],
    content: ["Module", "Existing content", "Suggested correction", "Source"],
    other: ["Description"],
    crash: ["Exception", "Application frame", "Version"],
  };
const srBtn = (a, t, extra = "", cls = "b3") =>
  `<button type="button" class="${cls}" data-sr="${a}" ${extra}>${esc(t)}</button>`;
const srDate = (v) => (v ? new Date(v).toLocaleString() : "—");
const srTag = (t, c = "") => `<span class="sr-tag ${c}">${esc(t)}</span>`;
const srLabels = (ls) =>
  (ls || [])
    .map(
      (l) =>
        `<span class="sr-tag" style="--tag:#${/^[a-f0-9]{6}$/i.test(l.color) ? l.color : "999999"}">${esc(l.name)}</span>`,
    )
    .join(" ");
const srIcon = (name) =>
  `<svg class="sr-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${{ overview: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>', issues: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="1"/>', labels: '<path d="M3 3h8l10 10-8 8L3 11z"/><circle cx="7.5" cy="7.5" r="1"/>', notifications: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/>', settings: '<circle cx="12" cy="12" r="3"/><path d="M12 2v4m0 12v4M2 12h4m12 0h4M5 5l3 3m8 8 3 3M5 19l3-3m8-8 3-3"/>', review: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>', closed: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>', crash: '<path d="M2 12h5l3-8 4 16 3-8h5"/>', empty: '<path d="M4 5h16v14H4zM4 13h5l2 3h2l2-3h5"/>' }[name] || ""}</svg>`;
const srEmpty = (t) =>
  `<div class="sr-empty"><span class="sr-empty-icon">${srIcon("empty")}</span><b>${esc(t)}</b><small>New activity will appear here.</small></div>`;
// Escape first; only explicit HTTPS GitHub attachment images and HTTPS links are rendered.
function srMarkdown(raw) {
  const inline = (t) => {
    const image = t.match(
      /^<img src="(https:\/\/github\.com\/user-attachments\/assets\/[a-f0-9-]{36})" width="180" alt="Screenshot">$/i,
    );
    if (image)
      return `<a href="${esc(image[1])}" target="_blank" rel="noopener noreferrer"><img src="${esc(image[1])}" alt="Screenshot"></a>`;
    const pattern =
      /(!?\[([^\]\n]*)\]\((https:\/\/[^\s)]+)\)|\*\*([^*\n]+)\*\*|`([^`\n]+)`)/g;
    let out = "",
      last = 0;
    for (const m of t.matchAll(pattern)) {
      out += esc(t.slice(last, m.index));
      if (m[3]) {
        let url;
        try {
          url = new URL(m[3]);
        } catch {}
        if (url?.protocol === "https:" && !url.username && !url.password) {
          const href = esc(url.href);
          out +=
            m[0].startsWith("!") &&
            /^https:\/\/github\.com\/user-attachments\/assets\/[a-f0-9-]{36}$/i.test(
              url.href,
            )
              ? `<a href="${href}" target="_blank" rel="noopener noreferrer"><img src="${href}" alt="${esc(m[2])}" referrerpolicy="no-referrer"></a>`
              : `<a href="${href}" target="_blank" rel="noopener noreferrer">${esc(m[2])}</a>`;
        } else out += esc(m[0]);
      } else if (m[4]) out += `<strong>${esc(m[4])}</strong>`;
      else out += `<code>${esc(m[5])}</code>`;
      last = m.index + m[0].length;
    }
    return out + esc(t.slice(last));
  };
  return String(raw || "")
    .split(/(```[\s\S]*?```)/g)
    .map((part, i) =>
      i % 2
        ? `<pre><code>${esc(part.slice(3, -3).replace(/^\w+\n/, ""))}</code></pre>`
        : part
            .split("\n")
            .map((line) => {
              const h = line.match(/^(#{1,4}) (.*)$/);
              if (h)
                return `<h${h[1].length + 2}>${inline(h[2])}</h${h[1].length + 2}>`;
              if (line.startsWith("> "))
                return `<blockquote>${inline(line.slice(2))}</blockquote>`;
              return `<div>${inline(line) || "&nbsp;"}</div>`;
            })
            .join(""),
    )
    .join("");
}

function srAttachmentPicker() {
  return `<div class="sr-attachments"><label class="sr-upload" tabindex="0">＋ Add screenshots · drop or paste images<input id="sr-files" type="file" accept="image/png,image/jpeg,image/webp" multiple></label><small>Up to 10 images · 6 MiB each</small><div id="sr-file-list" class="sr-file-grid"></div></div>`;
}
function srEditor(value = "", id = "sr-body") {
  return `<div class="sr-editor"><div class="sr-tools">${srBtn("format", "Bold", 'data-format="bold"')}${srBtn("format", "Code", 'data-format="code"')}${srBtn("format", "List", 'data-format="list"')}${srBtn("write", "Write")}${srBtn("preview", "Preview")}</div><textarea class="in" id="${id}" rows="6" placeholder="Write Markdown…">${esc(value)}</textarea><div class="sr-md" id="sr-preview" hidden></div>${srAttachmentPicker()}<small>Public GitHub content · review before submitting</small></div>`;
}
async function supportPage() {
  return `<section class="s12 sr-shell"><div class="sr-head"><div><small>SUPPORT / NAZAR REPORTER</small><h2>Support &amp; Reliability</h2><p>Issues, conversations and integration health</p></div><div class="sr-actions">${srBtn("refresh", "Refresh")}${can("support:write") ? srBtn("new", "+ New issue", "", "b2") : ""}</div></div><div class="sr-tabs" aria-label="Support navigation">${["overview", "issues", "labels", "notifications", ...(can("support:integration") ? ["settings"] : [])].map((t) => `<button type="button" data-sr="tab" data-tab="${t}" aria-current="${srTab === t ? "page" : "false"}" class="${srTab === t ? "sr-active" : ""}">${srIcon(t)}<span>${esc(t)}</span></button>`).join("")}</div><div id="sr-content" aria-live="polite">Loading…</div></section>`;
}
async function srRender(root) {
  const generation = (root.srGeneration || 0) + 1;
  root.srGeneration = generation;
  const target = root.querySelector("#sr-content");
  target.innerHTML = '<div class="sr-empty">Loading workspace…</div>';
  try {
    let html = "";
    if (srTab === "overview") {
      const results = await Promise.allSettled([
        api.get(srBase + "/stats"),
        api.get(srBase + "/crashes"),
        api.get(srBase + "/notifications"),
      ]);
      const [stats, crashes, notes] = results.map((r, i) =>
        r.status === "fulfilled" ? r.value : i === 0 ? {} : [],
      );
      const failed = results
        .map((r, i) =>
          r.status === "rejected"
            ? ["Report statistics", "Crash groups", "Activity"][i]
            : null,
        )
        .filter(Boolean);
      html = `${failed.length ? `<div class="sr-error">Unavailable: ${failed.join(", ")} ${srBtn("refresh", "Retry")}</div>` : ""}<div class="sr-metrics">${[
        [
          "Open reports",
          results[0].status === "rejected" ? "—" : stats.open || 0,
        ],
        [
          "In review",
          results[0].status === "rejected" ? "—" : stats.in_review || 0,
        ],
        [
          "Resolved / closed",
          results[0].status === "rejected"
            ? "—"
            : (stats.resolved || 0) + (stats.closed || 0),
        ],
        [
          "Crash groups",
          results[1].status === "rejected" ? "—" : crashes.length,
        ],
      ]
        .map(
          ([k, v], i) =>
            `<div class="sr-panel sr-metric"><div class="sr-metric-top"><small>${k}</small><span class="sr-metric-icon sr-tone-${i}">${srIcon(["issues", "review", "closed", "crash"][i])}</span></div><strong>${v}</strong></div>`,
        )
        .join(
          "",
        )}</div><div class="sr-columns"><section class="sr-panel"><div class="sr-section-title"><h3>${srIcon("crash")} Critical crashes</h3></div>${
        crashes
          .slice(0, 5)
          .map(
            (c) =>
              `<div class="sr-row"><b>${esc(c.exception)}</b><small>${c.count} occurrences</small></div>`,
          )
          .join("") || srEmpty("No crash groups")
      }</section><section class="sr-panel"><div class="sr-section-title"><h3>${srIcon("notifications")} Recent report activity</h3></div>${
        notes
          .slice(0, 6)
          .map(
            (n) =>
              `<div class="sr-row">${esc(n.text)}<small>${esc(srDate(n.created_at))}</small></div>`,
          )
          .join("") || srEmpty("No notifications")
      }</section></div>`;
    } else if (srTab === "issues") {
      if (srDetail?.kind === "new") {
        html = `<div class="sr-compose"><div class="sr-compose-heading">${srBtn("back", "← Issues")}<div><h2>Create issue</h2><small>Create a repository issue</small></div></div><div class="sr-compose-grid"><section class="sr-panel sr-compose-main"><label for="sr-title">Issue title</label><input class="in" id="sr-title" maxlength="160" placeholder="A short, descriptive title">${srEditor("")}</section><section class="sr-panel sr-compose-side"><h3>Issue settings</h3><label for="sr-category">Category</label><select id="sr-category" class="in">${Object.entries(
          {
            bug: "Bug report",
            feature: "Feature suggestion",
            content: "Content correction",
            other: "Other report",
            crash: "Critical crash",
          },
        )
          .map(([k, v]) => `<option value="${k}">${v}</option>`)
          .join(
            "",
          )}</select><div id="sr-create-labels"></div><div class="sr-public-note"><b>Public repository</b><small>Review text and screenshots for personal information before publishing.</small><label class="sr-check"><input type="checkbox" id="sr-consent"><span>I confirm this content is suitable for public GitHub publication.</span></label></div><div id="sr-create-error" role="alert" class="sr-error"></div>${srBtn("create", "Create issue", "", "b2")}${srBtn("back", "Cancel")}</section></div></div>`;
      } else if (srDetail?.kind === "github") {
        const n = srDetail.id,
          [i, cs] = await Promise.all([
            api.get(srBase + "/issues/" + n),
            api.get(srBase + "/issues/" + n + "/comments"),
          ]);
        html = `${srBtn("back", "← Issues")}<div class="sr-title"><h2>${esc(i.title)} <small>#${n}</small></h2>${srTag(i.state, i.state === "open" ? "open" : "closed")}</div><div class="sr-detail"><div class="sr-thread"><article class="sr-panel sr-comment"><div class="sr-comment-head"><span class="sr-avatar">${esc((i.user?.login || "?")[0].toUpperCase())}</span>${esc(i.user?.login)} <small>${esc(srDate(i.created_at))}</small></div><div class="sr-md">${srMarkdown(i.body)}</div></article>${cs.map((c) => `<article class="sr-panel sr-comment"><div class="sr-comment-head"><span class="sr-avatar">${esc((c.user?.login || "?")[0].toUpperCase())}</span>${esc(c.user?.login)} <small>${esc(srDate(c.created_at))}</small>${can("support:moderate") ? srBtn("edit-comment", "Edit", `data-id="${c.id}"`) + srBtn("delete-comment", "Delete", `data-id="${c.id}"`) : ""}</div><div class="sr-md">${srMarkdown(c.body)}</div></article>`).join("")}${can("support:write") ? `<section class="sr-panel"><h3>Add a comment</h3>${srEditor(srDraft)}${srBtn("comment", "Publish comment", "", "b2")}</section>` : ""}</div><div class="sr-panel sr-sidebar"><h3>Issue details</h3><small>Labels</small><div>${srLabels(i.labels)}</div><small>Assignees</small><p>${esc((i.assignees || []).map((a) => a.login).join(", ") || "Unassigned")}</p>${can("support:write") ? srBtn("edit-issue", "Edit issue") : ""}${can("support:close") ? (i.state === "open" ? srBtn("close", "Close as completed") + srBtn("not-planned", "Close as not planned") : srBtn("reopen", "Reopen issue")) + srBtn(i.locked ? "unlock" : "lock", i.locked ? "Unlock conversation" : "Lock conversation") : ""}</div></div>`;
        root.srIssue = i;
        root.srComments = cs;
      } else if (srDetail?.kind === "ticket") {
        const t = await api.get(srBase + "/tickets/" + srDetail.id);
        html = `${srBtn("back", "← Issues")}<h2>${esc(t.title)}</h2><div class="sr-detail"><div class="sr-thread"><article class="sr-panel"><div class="sr-md">${srMarkdown(t.description)}</div><div>${t.attachments.map((a) => srBtn("private-image", "View private screenshot", `data-id="${a.id}"`)).join("")}</div></article>${t.messages.map((m) => `<article class="sr-panel sr-comment"><div class="sr-comment-head">${esc(m.author)} <small>${esc(srDate(m.created_at))}</small></div><div class="sr-md">${srMarkdown(m.body)}</div></article>`).join("")}${can("support:write") ? `<section class="sr-panel"><h3>Private reply</h3><textarea id="sr-body" class="in" rows="5"></textarea>${srBtn("private-reply", "Send reply", "", "b2")}</section>` : ""}</div><div class="sr-panel sr-sidebar"><h3>Private report</h3>${srTag(t.status)}<p>GitHub issue: ${t.github_number || "Not published"}</p>${can("support:close") ? `<select id="sr-status" class="in">${["open", "in_review", "awaiting_user", "resolved", "closed"].map((x) => `<option ${x === t.status ? "selected" : ""}>${x}</option>`).join("")}</select>${srBtn("private-status", "Update status")}` : ""}${can("support:integration") && !t.github_number ? srBtn("publish", "Publish safe reference") : ""}</div></div>`;
      } else {
        let rows = [],
          more = false;
        if (srSource === "github") {
          const r = await api.get(
            srBase +
              "/issues?state=" +
              srState +
              "&page=" +
              srPage +
              (srLabel ? "&labels=" + encodeURIComponent(srLabel) : ""),
          );
          rows = r.items;
          more = r.has_more;
        } else if (srSource === "ticket") {
          const r = await api.get(
            srBase + "/tickets?skip=" + (srPage - 1) * 50 + "&limit=50",
          );
          rows = r.items;
          more = r.total > srPage * 50;
        } else rows = await api.get(srBase + "/crashes");
        html = `<div class="sr-toolbar"><div class="sr-segment">${[
          ["github", "Repository"],
          ["ticket", "User reports"],
          ["crash", "Crash groups"],
        ]
          .map(([k, v]) =>
            srBtn(
              "source",
              v,
              `data-source="${k}"`,
              srSource === k ? "sr-active" : "",
            ),
          )
          .join(
            "",
          )}</div><input class="in" id="sr-search" placeholder="Filter this page" value="${esc(srSearch)}">${srSource === "github" ? `<select class="in" id="sr-state">${["open", "closed", "all"].map((s) => `<option ${s === srState ? "selected" : ""}>${s}</option>`).join("")}</select><input class="in" id="sr-label-filter" placeholder="GitHub label" value="${esc(srLabel)}">` : ""}</div><div class="sr-panel sr-list">${rows.map((r) => `<div class="sr-issue" data-search="${esc((r.title || r.exception || "").toLowerCase())}"><span class="sr-dot ${r.state === "closed" || r.status === "closed" ? "closed" : ""}"></span><div>${srSource === "crash" ? `<b>${esc(r.exception)}</b><small>${esc(r.frame)} · ${r.count} occurrences · ${esc(r.version)}</small>` : srBtn("detail", r.title, `data-id="${esc(r.number || r.id)}"`, "sr-link") + `<small>${r.number ? "#" + r.number + " · " : ""}${esc(r.user?.login || r.category || "")} · ${esc(srDate(r.updated_at || r.created_at))}</small><div>${srLabels(r.labels)}</div>`}</div><div class="sr-meta">${srSource === "crash" ? (r.github_number ? srBtn("linked", "#" + r.github_number, `data-id="${r.github_number}"`) : can("support:write") ? srBtn("publish-crash", "Publish", `data-id="${esc(r.id)}"`) : "") : srTag(r.state || r.status) + (r.comments != null ? `<small>${r.comments} comments</small>` : "")}</div></div>`).join("") || srEmpty("No issues found")}</div>${srSource !== "crash" ? `<div class="sr-actions">${srBtn("prev", "Previous", srPage === 1 ? "disabled" : "")}<small>Page ${srPage}</small>${srBtn("next", "Next", more ? "" : "disabled")}</div>` : ""}`;
      }
    } else if (srTab === "labels") {
      const ls = await api.get(srBase + "/labels");
      root.srLabels = ls;
      html = `<div class="sr-toolbar"><h3>Repository labels</h3>${can("support:labels") ? srBtn("new-label", "+ New label", "", "b2") : ""}${can("support:labels") ? srBtn("seed", "Initialize defaults") : ""}</div><div class="sr-panel">${ls.map((l, i) => `<div class="sr-row sr-label-row"><div>${srLabels([l])}<small>${esc(l.description || "No description")}</small></div>${can("support:labels") ? srBtn("edit-label", "Edit", `data-id="${i}"`) + srBtn("delete-label", "Delete", `data-id="${i}"`) : ""}</div>`).join("") || srEmpty("No labels")}</div>`;
    } else if (srTab === "notifications") {
      const ns = await api.get(srBase + "/notifications");
      html = `<section class="sr-panel"><h3>Report activity</h3>${ns.map((n) => `<div class="sr-row"><div>${esc(n.text)}<small>${esc(srDate(n.created_at))}</small></div>${srBtn("notification", "View report", `data-id="${esc(n.ticket_id)}"`)}</div>`).join("") || srEmpty("No report activity")}</section>`;
    } else {
      const c = await api.get(srBase + "/github");
      html = `<div class="sr-columns"><section class="sr-panel"><h3>GitHub App</h3><p class="sr-repo">${esc(c.owner)}/${esc(c.repo)}</p>${Object.entries(
        {
          "App ID": c.app_id,
          "Installation ID": c.installation_id,
          "Private key": c.key_configured ? "Configured" : "Missing",
          "Automatic reporting": c.enabled ? "Enabled" : "Disabled",
        },
      )
        .map(
          ([k, v]) =>
            `<div class="sr-row"><small>${k}</small><b>${esc(v || "Missing")}</b></div>`,
        )
        .join(
          "",
        )}${srBtn("test", "Test connection", "", "b2")}</section><section class="sr-panel"><h3>Attachments &amp; webhook</h3>${Object.entries(
        {
          "Upload token": c.attachment_configured ? "Configured" : "Missing",
          "Upload service": c.attachment_enabled ? "Enabled" : "Disabled",
          "Webhook secret": c.webhook_configured ? "Configured" : "Missing",
        },
      )
        .map(
          ([k, v]) =>
            `<div class="sr-row"><small>${k}</small><b>${v}</b></div>`,
        )
        .join(
          "",
        )}${srBtn("test-upload", "Test actual image upload")}<small>Creates a real GitHub attachment.</small></section></div><section class="sr-panel"><div class="sr-toolbar"><h3>Integration diagnostics</h3>${srBtn("diagnostics", "Run diagnostics", "", "b2")}</div><p>Read-only checks; upload testing is separate.</p><div id="sr-result"></div></section>`;
    }
    if (!root.isConnected || root.srGeneration !== generation) return;
    target.innerHTML = html;
    if (root.querySelector("#sr-create-labels"))
      srAll("/labels")
        .then((ls) => {
          const el = root.querySelector("#sr-create-labels");
          if (el) el.innerHTML = srPicker(ls, [], "labels");
        })
        .catch((e) => toast(e.message, true));
    srFilter(root);
  } catch (e) {
    if (!root.isConnected || root.srGeneration !== generation) return;
    target.innerHTML = `<div class="sr-empty">${esc(e.message || "Unable to load")}${srBtn("refresh", "Retry")}</div>`;
  }
}
function srFields(root) {
  root.querySelector("#sr-fields").innerHTML = srTemplates[
    root.querySelector("#sr-category").value
  ]
    .map(
      (k) =>
        `<label>${esc(k)}<textarea class="in" rows="4" placeholder="Enter details…" maxlength="8000" data-field="${esc(k)}"></textarea></label>`,
    )
    .join("");
}
function srFilter(root) {
  root
    .querySelectorAll("[data-search]")
    .forEach(
      (x) => (x.hidden = !x.dataset.search.includes(srSearch.toLowerCase())),
    );
}
function initSupportPage() {
  const root = document.querySelector(".sr-shell");
  if (!root) return;
  const q = (id) => root.querySelector("#" + id),
    render = () => srRender(root),
    nav = () => go("Support & Reliability");
  const ask = (title, msg, fn) =>
    confirmBox({
      title,
      msg,
      ok: "Continue",
      onOk: async () => {
        try {
          await fn();
          closeModal();
          await render();
        } catch (e) {
          toast(e.message, true);
        }
      },
    });
  let attachments = [],
    busy = false;
  function clearFiles() {
    attachments.forEach((x) => URL.revokeObjectURL(x.preview));
    attachments = [];
  }
  function drawFiles() {
    const list = q("sr-file-list");
    if (!list) return;
    list.innerHTML = attachments
      .map(
        (x, i) =>
          `<div class="sr-file-card"><img src="${x.preview}" alt="${esc(x.file.name)}"><div><b>${esc(x.file.name)}</b><small>${x.url ? "Uploaded" : Math.ceil(x.file.size / 1024) + " KB"}</small></div>${srBtn("remove-file", "Remove", `data-id="${i}"`)}</div>`,
      )
      .join("");
  }
  function addFiles(files) {
    if (busy) return;
    for (const f of files) {
      if (
        !["image/png", "image/jpeg", "image/webp"].includes(f.type) ||
        f.size > 6 * 1024 * 1024 ||
        !f.size
      ) {
        toast("Choose PNG, JPEG or WebP up to 6 MiB", true);
        continue;
      }
      if (
        attachments.some(
          (x) =>
            x.file.name === f.name &&
            x.file.size === f.size &&
            x.file.lastModified === f.lastModified,
        )
      )
        continue;
      if (attachments.length >= 10) {
        toast("Maximum 10 images", true);
        break;
      }
      attachments.push({ file: f, preview: URL.createObjectURL(f) });
    }
    drawFiles();
  }
  root.addEventListener("dragover", (e) => {
    if (e.target.closest(".sr-attachments")) e.preventDefault();
  });
  root.addEventListener("drop", (e) => {
    if (e.target.closest(".sr-attachments")) {
      e.preventDefault();
      addFiles(e.dataTransfer.files);
    }
  });
  root.addEventListener("paste", (e) => {
    if (q("sr-files") && e.clipboardData?.files.length) {
      e.preventDefault();
      addFiles(e.clipboardData.files);
    }
  });
  async function images() {
    const fs = attachments.map((x) => x.file);
    if (fs.length > 10 || fs.some((f) => f.size > 6 * 1024 * 1024))
      throw Error("Maximum 10 images, 6 MiB each");
    const urls = [];
    for (const x of attachments) {
      if (!x.url) {
        const fd = new FormData();
        fd.append("file", x.file);
        x.url = (await api.post(srBase + "/attachments", fd)).url;
        drawFiles();
      }
      urls.push(x.url);
    }
    return urls;
  }
  function editModal(title, html, fn) {
    openModal(
      modalHeader(title) +
        `<div class="mbody sr-modal">${html}<div class="sr-error" id="sr-modal-error" role="alert"></div></div><div class="mfoot"><button class="b3" data-act="close">Cancel</button><button class="b2" id="sr-save">Save</button></div>`,
    );
    document.querySelector("#sr-save").onclick = async (e) => {
      e.target.disabled = true;
      try {
        await fn();
        closeModal();
        await render();
      } catch (err) {
        const error = document.querySelector("#sr-modal-error");
        if (error) error.textContent = err.message || "Unable to save";
        e.target.disabled = false;
      }
    };
  }
  root.addEventListener("input", (e) => {
    if (e.target.id === "sr-search") {
      srSearch = e.target.value;
      srFilter(root);
    }
    if (e.target.id === "sr-body" && srDetail?.kind === "github")
      srDraft = e.target.value;
  });
  root.addEventListener("change", (e) => {
    if (e.target.id === "sr-files") {
      addFiles(e.target.files);
      e.target.value = "";
    }
    if (e.target.id === "sr-state") {
      srState = e.target.value;
      srPage = 1;
      render();
    }
    if (e.target.id === "sr-label-filter") {
      srLabel = e.target.value;
      srPage = 1;
      render();
    }
  });
  root.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-sr]");
    if (!b || b.disabled || busy) return;
    b.disabled = true;
    try {
      const a = b.dataset.sr,
        id = b.dataset.id,
        p = srBase + "/issues/" + srDetail?.id,
        t = srBase + "/tickets/" + srDetail?.id;
      let reload = true;
      if (a === "remove-file") {
        const x = attachments.splice(Number(id), 1)[0];
        if (x) URL.revokeObjectURL(x.preview);
        drawFiles();
        return;
      }
      if (
        [
          "tab",
          "new",
          "back",
          "detail",
          "linked",
          "source",
          "refresh",
        ].includes(a)
      )
        clearFiles();
      if (a === "create" || a === "comment") busy = true;
      if (a === "tab") {
        srTab = b.dataset.tab;
        srDetail = null;
        srPage = 1;
        return nav();
      }
      if (a === "new") {
        srTab = "issues";
        srDetail = { kind: "new" };
        return nav();
      }
      if (a === "source") {
        srSource = b.dataset.source;
        srPage = 1;
        srSearch = "";
      } else if (a === "back") {
        srDetail = null;
        srDraft = "";
      } else if (a === "detail") {
        srDetail = { kind: srSource, id };
        srDraft = "";
      } else if (a === "linked") {
        srDetail = { kind: "github", id };
      } else if (a === "notification") {
        srTab = "issues";
        srDetail = { kind: "ticket", id };
        return nav();
      } else if (a === "prev") srPage = Math.max(1, srPage - 1);
      else if (a === "next") srPage++;
      else if (a === "create") {
        if (!q("sr-body").value.trim()) throw Error("Enter a description");
        if (!q("sr-consent").checked) throw Error("Confirm public publication");
        const title = q("sr-title").value.trim();
        if (title.length < 3) throw Error("Enter a title");
        const i = await api.post(srBase + "/issues", {
          category: q("sr-category").value,
          title,
          description: q("sr-body").value.trim(),
          labels: [
            ...root.querySelectorAll("#sr-create-labels input:checked"),
          ].map((x) => x.value),
          images: await images(),
          consent: true,
        });
        clearFiles();
        srDetail = { kind: "github", id: i.number };
      } else if (a === "comment") {
        const text = q("sr-body").value;
        if (!text.trim() && !attachments.length)
          throw Error("Enter a comment or attach an image");
        const urls = await images();
        await api.post(p + "/comments", {
          body:
            text +
            "\n" +
            (urls.length
              ? "\n### Images\n" +
                urls
                  .map((u) => `<img src="${u}" width="180" alt="Screenshot">`)
                  .join("\n")
              : ""),
        });
        clearFiles();
        srDraft = "";
      } else if (a === "private-reply") {
        await api.post(t + "/messages", { body: q("sr-body").value });
      } else if (a === "private-status") {
        await api.patch(t, { status: q("sr-status").value });
      } else if (a === "publish") {
        ask("Publish report", "Only a safe reference will be published.", () =>
          api.post(t + "/publish", {}),
        );
        reload = false;
      } else if (a === "publish-crash") {
        ask("Publish crash", "Publish a safe crash reference to GitHub?", () =>
          api.post(srBase + "/crashes/" + id + "/publish", {}),
        );
        reload = false;
      } else if (a === "private-image") {
        const res = await api.request(t + "/attachments/" + id);
        if (!res.ok) throw Error("Image unavailable");
        const url = URL.createObjectURL(await res.blob());
        openModal(
          modalHeader("Private screenshot") +
            `<img style="max-width:100%" src="${url}" alt="Screenshot">`,
        );
        setTimeout(() => URL.revokeObjectURL(url), 60000);
        reload = false;
      } else if (
        ["close", "not-planned", "reopen", "lock", "unlock"].includes(a)
      ) {
        const action = a === "not-planned" ? "close" : a;
        ask(b.textContent, "Update the real GitHub issue?", () =>
          api.post(p + "/" + action, {
            reason: a === "not-planned" ? "not_planned" : "completed",
          }),
        );
        reload = false;
      } else if (a === "format") {
        const el = q("sr-body"),
          v = el.value.slice(el.selectionStart, el.selectionEnd);
        el.setRangeText(
          b.dataset.format === "bold"
            ? "**" + v + "**"
            : b.dataset.format === "code"
              ? "`" + v + "`"
              : "- " + v,
          el.selectionStart,
          el.selectionEnd,
          "end",
        );
        srDraft = el.value;
        el.focus();
        reload = false;
      } else if (a === "preview" || a === "write") {
        const preview = a === "preview";
        q("sr-preview").hidden = !preview;
        q("sr-body").hidden = preview;
        q("sr-preview").innerHTML = srMarkdown(
          q("sr-body").value || "Nothing to preview",
        );
        if (preview)
          q("sr-preview").insertAdjacentHTML(
            "beforeend",
            attachments
              .map((x) => `<img src="${x.preview}" alt="${esc(x.file.name)}">`)
              .join(""),
          );
        reload = false;
      } else if (a === "edit-issue") {
        const i = root.srIssue;
        const [ls, as] = await Promise.all([
          srAll("/labels"),
          srAll("/assignees"),
        ]);
        editModal(
          "Edit issue",
          `<label>Title<input id="sr-m-title" class="in" value="${esc(i.title)}"></label><label>Description<textarea id="sr-m-body" class="in" rows="8">${esc(i.body || "")}</textarea></label>${srPicker(
            ls,
            i.labels.map((l) => l.name),
            "labels",
          )}${srPicker(
            as,
            i.assignees.map((l) => l.login),
            "assignees",
          )}`,
          () =>
            api.patch(p, {
              title: document.querySelector("#sr-m-title").value,
              body: document.querySelector("#sr-m-body").value,
              labels: srSelected("labels"),
              assignees: srSelected("assignees"),
            }),
        );
        reload = false;
      } else if (a === "edit-comment") {
        const c = root.srComments.find((x) => String(x.id) === id);
        editModal(
          "Edit comment",
          `<textarea id="sr-m-body" class="in" rows="8">${esc(c.body)}</textarea>`,
          () =>
            api.patch(p + "/comments/" + id, {
              body: document.querySelector("#sr-m-body").value,
            }),
        );
        reload = false;
      } else if (a === "delete-comment") {
        ask("Delete comment", "Permanently delete this GitHub comment?", () =>
          api.del(p + "/comments/" + id),
        );
        reload = false;
      } else if (a === "new-label" || a === "edit-label") {
        const l =
          a === "edit-label"
            ? root.srLabels[Number(id)]
            : { name: "", color: "e0520a", description: "" };
        editModal(
          a === "edit-label" ? "Edit label" : "New label",
          `<div class="sr-label-preview"><span id="sr-label-sample" class="sr-tag">${esc(l.name || "New label")}</span><small>Live preview</small></div><label>Name<input id="sr-m-name" maxlength="50" placeholder="e.g. needs-review" class="in" value="${esc(l.name)}"></label><label>Color<div class="sr-color-row"><input id="sr-m-color" type="color" value="#${/^[0-9a-f]{6}$/i.test(l.color) ? l.color : "e0520a"}"><input id="sr-m-hex" class="in" maxlength="7" value="#${/^[0-9a-f]{6}$/i.test(l.color) ? l.color : "e0520a"}" aria-label="Hex color"></div></label><label>Description<input id="sr-m-desc" maxlength="100" placeholder="What is this label for?" class="in" value="${esc(l.description || "")}"></label>`,
          () => {
            const body = {
              name: document.querySelector("#sr-m-name").value.trim(),
              color: document
                .querySelector("#sr-m-hex")
                .value.replace(/^#/, ""),
              description: document.querySelector("#sr-m-desc").value,
            };
            if (!body.name || !/^[a-f0-9]{6}$/i.test(body.color))
              throw Error("Enter a label name and valid six-digit hex color");
            return a === "edit-label"
              ? api.patch(
                  srBase + "/labels/" + encodeURIComponent(l.name),
                  body,
                )
              : api.post(srBase + "/labels", body);
          },
        );
        const name = document.querySelector("#sr-m-name"),
          color = document.querySelector("#sr-m-color"),
          hex = document.querySelector("#sr-m-hex"),
          sample = document.querySelector("#sr-label-sample");
        const update = () => {
          sample.textContent = name.value.trim() || "New label";
          sample.style.setProperty("--tag", color.value);
        };
        name.oninput = update;
        color.oninput = () => {
          hex.value = color.value;
          update();
        };
        hex.oninput = () => {
          if (/^#[a-f0-9]{6}$/i.test(hex.value)) {
            color.value = hex.value;
            update();
          }
        };
        update();
        reload = false;
      } else if (a === "delete-label") {
        ask("Delete label", "Remove this label from GitHub?", () =>
          api.del(
            srBase +
              "/labels/" +
              encodeURIComponent(root.srLabels[Number(id)].name),
          ),
        );
        reload = false;
      } else if (a === "seed") {
        ask("Initialize labels", "Create missing default labels?", () =>
          api.post(srBase + "/github/labels", {}),
        );
        reload = false;
      } else if (a === "test" || a === "diagnostics" || a === "test-upload") {
        const run = async () => {
          const result = await api.post(
            srBase +
              "/github/" +
              (a === "test"
                ? "test"
                : a === "diagnostics"
                  ? "diagnostics"
                  : "test-upload"),
            {},
          );
          q("sr-result").innerHTML = Array.isArray(result)
            ? result
                .map(
                  (x) =>
                    `<div class="sr-row"><div><b>${esc(x.name)}</b><small>${esc(typeof x.detail === "string" ? x.detail : JSON.stringify(x.detail))}</small></div>${srTag(x.ok ? "Passed" : "Failed", x.ok ? "open" : "closed")}<small>${x.ms} ms</small></div>`,
                )
                .join("")
            : `<pre>${esc(JSON.stringify(result, null, 2))}</pre>`;
        };
        if (a === "test-upload") {
          confirmBox({
            title: "Real upload test",
            msg: "Upload a generated non-sensitive test image to GitHub?",
            ok: "Upload",
            onOk: async () => {
              try {
                await run();
                closeModal();
              } catch (err) {
                toast(err.message, true);
              }
            },
          });
        } else await run();
        reload = false;
      }
      if (reload) await render();
    } catch (err) {
      const error = q("sr-create-error");
      if (error) error.textContent = err.message || "Request failed";
      toast(err.message || "Request failed", true);
    } finally {
      busy = false;
      b.disabled = false;
    }
  });
  render();
}

async function srAll(path) {
  const rows = [];
  for (let page = 1; page <= 20; page++) {
    const batch = await api.get(srBase + path + "?page=" + page);
    rows.push(...batch);
    if (batch.length < 100) return rows;
  }
  throw Error("Too many results to load safely");
}
function srPicker(rows, selected, kind) {
  const names = new Set(rows.map((x) => x.name || x.login));
  for (const name of selected) if (!names.has(name)) rows.push({ name });
  return `<details class="sr-picker" open><summary>${kind === "labels" ? "Labels" : "Assignees"}</summary><input class="in" placeholder="Search ${kind}" aria-label="Search ${kind}" oninput="this.nextElementSibling.querySelectorAll('label').forEach(x=>x.hidden=!x.textContent.toLowerCase().includes(this.value.toLowerCase()))"><div class="sr-picker-list">${rows
    .map((x) => {
      const name = x.name || x.login;
      return `<label><input type="checkbox" name="sr-${kind}" value="${esc(name)}" ${selected.includes(name) ? "checked" : ""}>${kind === "labels" ? srLabels([x]) : esc(name)}</label>`;
    })
    .join("")}</div></details>`;
}
function srSelected(kind) {
  return [
    ...document.querySelectorAll(
      '.sr-modal input[name="sr-' + kind + '"]:checked',
    ),
  ].map((x) => x.value);
}
