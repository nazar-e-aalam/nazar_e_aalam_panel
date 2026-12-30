/* Nazar-e-Aalam — GitHub Issue Detail & Private User Report Detail */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});

  function extractDerivedMeta(body) {
    const text = String(body || "");
    const get = (label) => {
      const m = text.match(
        new RegExp(`\\*\\*${label}:\\*\\*\\s*([^\\n]+)`, "i"),
      );
      return m ? m[1].trim() : "";
    };
    return {
      platform: get("Platform"),
      channel: get("Release channel"),
      version: get("App version"),
      severity: get("Severity"),
    };
  }

  function timelineIconName(ev) {
    switch (ev) {
      case "labeled":
      case "unlabeled":
        return "tag";
      case "assigned":
      case "unassigned":
        return "user";
      case "closed":
        return "issue-closed";
      case "reopened":
        return "issue-open";
      case "milestoned":
      case "demilestoned":
        return "milestone";
      case "locked":
        return "lock";
      case "unlocked":
        return "unlock";
      case "pinned":
      case "unpinned":
        return "pin";
      default:
        return "dots";
    }
  }

  function renderTimelineEventHtml(ev) {
    const esc = NS.esc;
    const actor = ev.actor?.login ? `@${ev.actor.login}` : "System";
    let text = `${esc(ev.event || "updated")}`;
    if (ev.event === "labeled" && ev.label) {
      text = `added ${NS.ui.labelChip(ev.label)}`;
    } else if (ev.event === "unlabeled" && ev.label) {
      text = `removed ${NS.ui.labelChip(ev.label)}`;
    } else if (ev.event === "assigned") {
      text = `assigned <strong>@${esc(ev.assignee?.login || "")}</strong>`;
    } else if (ev.event === "unassigned") {
      text = `unassigned <strong>@${esc(ev.assignee?.login || "")}</strong>`;
    } else if (ev.event === "closed") {
      text =
        ev.state_reason === "not_planned"
          ? `closed this as <strong>not planned</strong>`
          : `closed this as <strong>completed</strong>`;
    } else if (ev.event === "reopened") {
      text = `reopened this issue`;
    } else if (ev.event === "milestoned" && ev.milestone) {
      text = `added milestone <strong>${esc(ev.milestone.title || "")}</strong>`;
    } else if (ev.event === "demilestoned" && ev.milestone) {
      text = `removed milestone <strong>${esc(ev.milestone.title || "")}</strong>`;
    } else if (ev.event === "locked") {
      text = `locked this conversation${ev.lock_reason ? ` (${esc(ev.lock_reason)})` : ""}`;
    } else if (ev.event === "unlocked") {
      text = `unlocked this conversation`;
    } else if (ev.event === "pinned") {
      text = `pinned this issue`;
    } else if (ev.event === "unpinned") {
      text = `unpinned this issue`;
    } else if (ev.event === "renamed" && ev.rename) {
      text = `changed the title from <s>${esc(ev.rename.from || "")}</s> to <strong>${esc(ev.rename.to || "")}</strong>`;
    }

    return (
      `<div class="sr-timeline-ev">` +
      `<span class="sr-timeline-ic">${NS.ui.ic(timelineIconName(ev.event), "sr-ic-sm")}</span>` +
      `<span><strong>${esc(actor)}</strong> ${text} · <span title="${esc(NS.ui.fullTime(ev.created_at))}">${esc(NS.ui.relTime(ev.created_at))}</span></span>` +
      `</div>`
    );
  }

  async function renderIssueDetail(host, number, gen) {
    const ic = NS.ui.ic;
    const esc = NS.esc;
    const canWrite = NS.perm("support:write");
    const canClose = NS.perm("support:close");
    const canModerate = NS.perm("support:moderate");

    host.innerHTML =
      `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px">` +
      `<button type="button" class="sr-btn sr-btn-sm" id="sr-det-back">${ic("chevron-left", "sr-ic-sm")} Back to issues</button>` +
      `<div class="sr-skel" style="width:120px;height:28px"></div>` +
      `</div>` +
      `<div class="sr-card"><div class="sr-skel" style="height:240px"></div></div>`;

    host.querySelector("#sr-det-back").addEventListener("click", () => {
      NS.state.view = "list";
      NS.state.detail = null;
      NS.renderWorkspace();
    });

    let issue;
    let timeline = [];
    try {
      const [issRes, tlRes] = await Promise.all([
        NS.api.getIssue(number),
        NS.api.getTimeline(number).catch(() => []),
      ]);
      if (!NS.isCurrent(gen)) return;
      issue = issRes;
      timeline = Array.isArray(tlRes) ? tlRes : [];
    } catch (err) {
      if (!NS.isCurrent(gen) || err.name === "AbortError") return;
      host.innerHTML =
        `<button type="button" class="sr-btn sr-btn-sm" id="sr-det-back2">${ic("chevron-left", "sr-ic-sm")} Back to issues</button>` +
        NS.ui.errorBanner(
          err.message || "Failed to load issue",
          "retry-issue-det",
        );
      host.querySelector("#sr-det-back2")?.addEventListener("click", () => {
        NS.state.view = "list";
        NS.state.detail = null;
        NS.renderWorkspace();
      });
      host
        .querySelector("[data-sr-act='retry-issue-det']")
        ?.addEventListener("click", () => {
          renderIssueDetail(host, number, gen);
        });
      return;
    }

    const bodyMd = NS.markdown.render(
      issue.body || "_No description provided._",
      {
        linkIssueNumbers: true,
      },
    );
    const derived = extractDerivedMeta(issue.body);

    const stateBadge =
      issue.state === "open"
        ? NS.ui.badge("Open", "open", "issue-open")
        : issue.state_reason === "not_planned"
          ? NS.ui.badge("Closed as not planned", "neutral", "issue-skip")
          : NS.ui.badge("Closed", "closed", "issue-closed");

    const sidebarAssignees = (issue.assignees || []).length
      ? (issue.assignees || [])
          .map(
            (u) =>
              `<span class="sr-badge sr-badge-neutral">${NS.ui.avatar(u)} @${esc(u.login)}</span>`,
          )
          .join("")
      : `<span class="sr-muted">No one assigned</span>`;

    const sidebarLabels = (issue.labels || []).length
      ? (issue.labels || []).map((l) => NS.ui.labelChip(l)).join("")
      : `<span class="sr-muted">None yet</span>`;

    const timelineHtml = timeline
      .map((ev) => {
        if (ev.event === "commented" || (!ev.event && ev.body != null)) {
          const cMd = NS.markdown.render(ev.body || "", {
            linkIssueNumbers: true,
          });
          const cid = ev.id;
          return (
            `<div class="sr-comment" data-comment-id="${esc(cid)}">` +
            `<div class="sr-comment-head">` +
            `<span class="sr-comment-author">` +
            `${NS.ui.avatar(ev.user, true)}` +
            `<strong>@${esc(ev.user?.login || "unknown")}</strong>` +
            `<span class="sr-muted">commented <span title="${esc(NS.ui.fullTime(ev.created_at))}">${esc(NS.ui.relTime(ev.created_at))}</span></span>` +
            (ev.author_association && ev.author_association !== "NONE"
              ? NS.ui.badge(ev.author_association.toLowerCase(), "neutral")
              : "") +
            `</span>` +
            `<div style="display:flex;align-items:center;gap:4px">` +
            (canWrite
              ? `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-quote-comment="${esc(cid)}" title="Quote reply">${ic("quote", "sr-ic-sm")} Quote</button>`
              : "") +
            (canModerate
              ? `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-edit-comment="${esc(cid)}" title="Edit comment">${ic("edit", "sr-ic-sm")}</button>` +
                `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-del-comment="${esc(cid)}" title="Delete comment">${ic("trash", "sr-ic-sm")}</button>`
              : "") +
            `</div>` +
            `</div>` +
            `<div class="sr-comment-body sr-md" data-comment-body="${esc(cid)}">${cMd.html || '<span class="sr-muted">Empty comment</span>'}</div>` +
            `<div class="sr-comment-body" data-comment-edit-host="${esc(cid)}" hidden></div>` +
            `</div>`
          );
        }
        return renderTimelineEventHtml(ev);
      })
      .join("");

    host.innerHTML =
      `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap">` +
      `<button type="button" class="sr-btn sr-btn-sm" id="sr-det-back">${ic("chevron-left", "sr-ic-sm")} Back to issues</button>` +
      `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">` +
      `<button type="button" class="sr-btn sr-btn-sm" id="sr-det-copy">${ic("copy", "sr-ic-sm")} Copy #${issue.number}</button>` +
      (issue.html_url
        ? `<a class="sr-btn sr-btn-sm" href="${esc(issue.html_url)}" target="_blank" rel="noopener noreferrer">${ic("external", "sr-ic-sm")} Open on GitHub</a>`
        : "") +
      (canWrite
        ? `<button type="button" class="sr-btn sr-btn-primary sr-btn-sm" id="sr-det-new">${ic("plus", "sr-ic-sm")} New issue</button>`
        : "") +
      `</div>` +
      `</div>` +
      `<div class="sr-detail-head">` +
      `<div class="sr-detail-title-row" id="sr-title-view">` +
      `<h2>${esc(issue.title)} <span class="sr-detail-num">#${issue.number}</span></h2>` +
      (canWrite
        ? `<button type="button" class="sr-btn sr-btn-sm" id="sr-title-edit-btn">${ic("edit", "sr-ic-sm")} Edit</button>`
        : "") +
      `</div>` +
      `<div id="sr-title-edit-row" hidden style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">` +
      `<input type="text" class="sr-input" id="sr-title-input" style="flex:1;min-width:220px" value="${esc(issue.title)}" maxlength="160">` +
      `<button type="button" class="sr-btn sr-btn-primary sr-btn-sm" id="sr-title-save">Save</button>` +
      `<button type="button" class="sr-btn sr-btn-sm" id="sr-title-cancel">Cancel</button>` +
      `</div>` +
      `<div class="sr-detail-meta">` +
      `${stateBadge}` +
      (issue.pinned ? NS.ui.badge("Pinned", "warn", "pin") : "") +
      (issue.locked
        ? NS.ui.badge(
            `Locked${issue.active_lock_reason ? ` (${issue.active_lock_reason})` : ""}`,
            "warn",
            "lock",
          )
        : "") +
      `<span><strong>@${esc(issue.user?.login || "unknown")}</strong> opened this issue <span title="${esc(NS.ui.fullTime(issue.created_at))}">${esc(NS.ui.relTime(issue.created_at))}</span> · <span class="sr-num">${issue.comments || 0}</span> comments</span>` +
      `</div>` +
      `</div>` +
      `<div class="sr-detail-grid">` +
      `<div class="sr-thread">` +
      `<div class="sr-comment is-author">` +
      `<div class="sr-comment-head">` +
      `<span class="sr-comment-author">` +
      `${NS.ui.avatar(issue.user, true)}` +
      `<strong>@${esc(issue.user?.login || "unknown")}</strong>` +
      `<span class="sr-badge sr-badge-accent">Author</span>` +
      `<span class="sr-muted">opened <span title="${esc(NS.ui.fullTime(issue.created_at))}">${esc(NS.ui.relTime(issue.created_at))}</span></span>` +
      `</span>` +
      `<div style="display:flex;align-items:center;gap:4px">` +
      (canWrite
        ? `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" id="sr-quote-op">${ic("quote", "sr-ic-sm")} Quote</button>` +
          `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" id="sr-edit-op">${ic("edit", "sr-ic-sm")} Edit</button>`
        : "") +
      `</div>` +
      `</div>` +
      `<div class="sr-comment-body sr-md" id="sr-op-body">${bodyMd.html}</div>` +
      `<div class="sr-comment-body" id="sr-op-edit-host" hidden></div>` +
      `</div>` +
      timelineHtml +
      (issue.locked
        ? `<div class="sr-error-banner" style="background:var(--sr-warn-bg);color:var(--sr-warn);border-color:rgba(154,103,0,0.3)">` +
          `<span>${ic("lock", "sr-ic-sm")} Conversation locked${issue.active_lock_reason ? ` (${esc(issue.active_lock_reason)})` : ""}.</span></div>`
        : "") +
      (canWrite
        ? `<div class="sr-comment-composer">` +
          `<div class="sr-comment-composer-head">` +
          `<span>${ic("comment", "sr-ic-sm")} <strong>Add a comment</strong></span>` +
          `<span class="sr-muted">Supports Markdown, \`inline code\`, code blocks &amp; screenshots</span>` +
          `</div>` +
          `<div id="sr-new-comment-host"></div>` +
          `</div>`
        : "") +
      `</div>` +
      `<div class="sr-sidebar" role="complementary" aria-label="Issue details">` +
      `<div class="sr-side-block">` +
      `<div class="sr-side-head"><span>Assignees</span>${canWrite ? `<button type="button" class="sr-side-gear" id="sr-side-assign" aria-label="Edit assignees">${ic("settings", "sr-ic-sm")}</button>` : ""}</div>` +
      `<div class="sr-side-list">${sidebarAssignees}</div>` +
      `</div>` +
      `<div class="sr-side-block">` +
      `<div class="sr-side-head"><span>Labels</span>${canWrite ? `<button type="button" class="sr-side-gear" id="sr-side-labels" aria-label="Edit labels">${ic("settings", "sr-ic-sm")}</button>` : ""}</div>` +
      `<div class="sr-side-list">${sidebarLabels}</div>` +
      `</div>` +
      `<div class="sr-side-block">` +
      `<div class="sr-side-head"><span>Milestone</span>${canWrite ? `<button type="button" class="sr-side-gear" id="sr-side-ms" aria-label="Edit milestone">${ic("settings", "sr-ic-sm")}</button>` : ""}</div>` +
      `<div>${issue.milestone ? `<span class="sr-badge sr-badge-neutral">${ic("milestone", "sr-ic-sm")} ${esc(issue.milestone.title)}</span>` : `<span class="sr-muted">No milestone</span>`}</div>` +
      `</div>` +
      `<div class="sr-side-block">` +
      `<div class="sr-side-head"><span>Metadata</span></div>` +
      (derived.platform
        ? `<div class="sr-kv-row"><span class="sr-muted">Platform</span><strong>${esc(derived.platform)}</strong></div>`
        : "") +
      (derived.channel
        ? `<div class="sr-kv-row"><span class="sr-muted">Channel</span><strong>${esc(derived.channel)}</strong></div>`
        : "") +
      (derived.version
        ? `<div class="sr-kv-row"><span class="sr-muted">Version</span><strong class="sr-mono">${esc(derived.version)}</strong></div>`
        : "") +
      (derived.severity
        ? `<div class="sr-kv-row"><span class="sr-muted">Severity</span><strong>${esc(derived.severity)}</strong></div>`
        : "") +
      `<div class="sr-kv-row"><span class="sr-muted">Updated</span><span>${esc(NS.ui.relTime(issue.updated_at))}</span></div>` +
      `</div>` +
      (canClose
        ? `<div class="sr-side-block">` +
          `<div class="sr-side-head"><span>Issue Controls</span></div>` +
          `<button type="button" class="sr-btn sr-btn-sm" id="sr-pin-btn">${ic("pin", "sr-ic-sm")} ${issue.pinned ? "Unpin issue" : "Pin issue"}</button>` +
          `<button type="button" class="sr-btn sr-btn-sm" id="sr-lock-btn">${ic(issue.locked ? "unlock" : "lock", "sr-ic-sm")} ${issue.locked ? "Unlock conversation" : "Lock conversation"}</button>` +
          (issue.state === "open"
            ? `<button type="button" class="sr-btn sr-btn-sm" id="sr-close-np-btn">${ic("issue-skip", "sr-ic-sm")} Close as not planned</button>`
            : "") +
          `</div>`
        : "") +
      `</div>` +
      `</div>`;

    // Wire lightbox & code copy on body & comments
    NS.ui.wireMarkdownContainer(
      host.querySelector("#sr-op-body"),
      bodyMd.images,
    );
    timeline.forEach((ev) => {
      if (ev.event === "commented" || (!ev.event && ev.body != null)) {
        const el = host.querySelector(`[data-comment-body="${ev.id}"]`);
        const md = NS.markdown.render(ev.body || "");
        NS.ui.wireMarkdownContainer(el, md.images);
      }
    });

    // Cross-ref issue links in markdown
    host.querySelectorAll("[data-sr-act='open-issue']").forEach((b) => {
      b.addEventListener("click", () =>
        NS.openIssueDetail(Number(b.dataset.num)),
      );
    });

    host.querySelector("#sr-det-back").addEventListener("click", () => {
      NS.state.view = "list";
      NS.state.detail = null;
      NS.renderWorkspace();
    });
    host.querySelector("#sr-det-new")?.addEventListener("click", () => {
      NS.state.view = "compose";
      NS.state.detail = null;
      NS.renderWorkspace();
    });
    host.querySelector("#sr-det-copy").addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(`#${issue.number} ${issue.title}`);
        NS.toast(`Copied #${issue.number}`);
      } catch (_) {}
    });

    // Inline Title Edit
    const titleView = host.querySelector("#sr-title-view");
    const titleEditRow = host.querySelector("#sr-title-edit-row");
    host.querySelector("#sr-title-edit-btn")?.addEventListener("click", () => {
      titleView.hidden = true;
      titleEditRow.hidden = false;
      host.querySelector("#sr-title-input").focus();
    });
    host.querySelector("#sr-title-cancel")?.addEventListener("click", () => {
      titleEditRow.hidden = true;
      titleView.hidden = false;
    });
    host
      .querySelector("#sr-title-save")
      ?.addEventListener("click", async () => {
        const nextTitle = host.querySelector("#sr-title-input").value.trim();
        if (nextTitle.length < 3)
          return NS.toast("Title must be at least 3 characters", true);
        try {
          await NS.api.editIssue(number, { title: nextTitle });
          NS.toast("Title updated");
          renderIssueDetail(host, number, gen);
        } catch (err) {
          NS.toast(err.message || "Update failed", true);
        }
      });

    // Inline OP Body Edit
    host.querySelector("#sr-edit-op")?.addEventListener("click", () => {
      const opBodyEl = host.querySelector("#sr-op-body");
      const opHost = host.querySelector("#sr-op-edit-host");
      opBodyEl.hidden = true;
      opHost.hidden = false;
      const opEd = NS.editor.create({
        mountEl: opHost,
        id: `sr-op-ed-${number}`,
        value: issue.body || "",
        submitLabel: "Save changes",
        extraFooterHtml: `<button type="button" class="sr-btn sr-btn-sm" id="sr-op-cancel">Cancel</button>`,
        async onSubmit({ value }) {
          opEd.setSubmitting(true);
          try {
            await NS.api.editIssue(number, { body: value });
            NS.toast("Description updated");
            renderIssueDetail(host, number, gen);
          } catch (err) {
            opEd.setSubmitting(false);
            NS.toast(err.message || "Update failed", true);
          }
        },
      });
      opHost.querySelector("#sr-op-cancel")?.addEventListener("click", () => {
        opEd.destroy();
        opHost.hidden = true;
        opBodyEl.hidden = false;
      });
    });

    // Bottom comment editor + Close/Reopen controls
    let mainCommentEditor = null;
    if (canWrite) {
      const stateBtnHtml = canClose
        ? issue.state === "open"
          ? `<button type="button" class="sr-btn" id="sr-btn-close-issue">${ic("issue-closed", "sr-ic-sm")} Close issue</button>`
          : `<button type="button" class="sr-btn" id="sr-btn-reopen-issue">${ic("issue-open", "sr-ic-sm")} Reopen issue</button>`
        : "";

      mainCommentEditor = NS.editor.create({
        mountEl: host.querySelector("#sr-new-comment-host"),
        id: `sr-comment-ed-${number}`,
        draftKey: `issue:${number}:comment`,
        placeholder: "Leave a comment…",
        submitLabel: "Comment",
        withAttachments: true,
        extraFooterHtml: stateBtnHtml,
        async onSubmit({ value, attMgr, editor }) {
          let body = value.trim();
          const hasAtts = attMgr && attMgr.getSnapshot().items.length > 0;
          if (!body && !hasAtts) {
            NS.toast("Write a comment or attach an image first", true);
            return;
          }
          editor.setSubmitting(true);
          try {
            if (hasAtts) {
              const urls = await attMgr.uploadAll();
              if (urls.length) {
                body +=
                  (body ? "\n\n" : "") +
                  urls
                    .map((u) => `<img src="${u}" width="180" alt="Screenshot">`)
                    .join("\n");
              }
            }
            await NS.api.addComment(number, body);
            editor.clearDraft();
            editor.destroy();
            NS.toast("Comment posted");
            renderIssueDetail(host, number, gen);
          } catch (err) {
            editor.setSubmitting(false);
            NS.toast(err.message || "Failed to post comment", true);
          }
        },
      });

      host
        .querySelector("#sr-btn-close-issue")
        ?.addEventListener("click", async () => {
          const comment = mainCommentEditor.getValue().trim() || null;
          try {
            await NS.api.changeIssueState(number, "close", {
              reason: "completed",
              comment,
            });
            if (comment) mainCommentEditor.clearDraft();
            NS.toast(`Closed #${number}`);
            renderIssueDetail(host, number, gen);
          } catch (err) {
            NS.toast(err.message || "Close failed", true);
          }
        });

      host
        .querySelector("#sr-btn-reopen-issue")
        ?.addEventListener("click", async () => {
          const comment = mainCommentEditor.getValue().trim() || null;
          try {
            await NS.api.changeIssueState(number, "reopen", { comment });
            if (comment) mainCommentEditor.clearDraft();
            NS.toast(`Reopened #${number}`);
            renderIssueDetail(host, number, gen);
          } catch (err) {
            NS.toast(err.message || "Reopen failed", true);
          }
        });
    }

    // Quote OP & Comments
    host.querySelector("#sr-quote-op")?.addEventListener("click", () => {
      if (mainCommentEditor) mainCommentEditor.insertQuote(issue.body || "");
    });
    host.querySelectorAll("[data-quote-comment]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cid = btn.dataset.quoteComment;
        const c = timeline.find((x) => String(x.id) === String(cid));
        if (c && mainCommentEditor) mainCommentEditor.insertQuote(c.body || "");
      });
    });

    // Moderate Edit / Delete comments
    host.querySelectorAll("[data-edit-comment]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cid = btn.dataset.editComment;
        const c = timeline.find((x) => String(x.id) === String(cid));
        const bodyDiv = host.querySelector(`[data-comment-body="${cid}"]`);
        const editHost = host.querySelector(
          `[data-comment-edit-host="${cid}"]`,
        );
        if (!c || !bodyDiv || !editHost) return;
        bodyDiv.hidden = true;
        editHost.hidden = false;
        const cEd = NS.editor.create({
          mountEl: editHost,
          id: `sr-edit-c-${cid}`,
          value: c.body || "",
          submitLabel: "Update comment",
          extraFooterHtml: `<button type="button" class="sr-btn sr-btn-sm" data-cancel-c>Cancel</button>`,
          async onSubmit({ value }) {
            if (!value.trim()) return NS.toast("Comment cannot be empty", true);
            cEd.setSubmitting(true);
            try {
              await NS.api.editComment(number, cid, value.trim());
              NS.toast("Comment updated");
              renderIssueDetail(host, number, gen);
            } catch (err) {
              cEd.setSubmitting(false);
              NS.toast(err.message || "Update failed", true);
            }
          },
        });
        editHost
          .querySelector("[data-cancel-c]")
          ?.addEventListener("click", () => {
            cEd.destroy();
            editHost.hidden = true;
            bodyDiv.hidden = false;
          });
      });
    });

    host.querySelectorAll("[data-del-comment]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cid = btn.dataset.delComment;
        NS.confirmBox({
          title: "Delete comment?",
          msg: "This comment will be permanently removed from GitHub.",
          ok: "Delete",
          async onOk() {
            try {
              await NS.api.deleteComment(number, cid);
              NS.toast("Comment deleted");
              renderIssueDetail(host, number, gen);
            } catch (err) {
              NS.toast(err.message || "Delete failed", true);
            }
          },
        });
      });
    });

    // Sidebar Pickers
    host
      .querySelector("#sr-side-labels")
      ?.addEventListener("click", async (e) => {
        const anchor = e.currentTarget;
        try {
          const allLabels = await NS.api.getAllLabels();
          let nextLabels = (issue.labels || []).map((l) => l.name);
          NS.ui.openPopover({
            anchor,
            title: "Select labels",
            items: allLabels.map((l) => ({
              value: l.name,
              label: l.name,
              desc: l.description,
              color: l.color,
            })),
            selected: nextLabels,
            multi: true,
            onChange(vals) {
              nextLabels = vals;
            },
            async onApply(vals) {
              try {
                await NS.api.editIssue(number, { labels: vals });
                NS.toast("Labels updated");
                renderIssueDetail(host, number, gen);
              } catch (err) {
                NS.toast(err.message || "Failed to update labels", true);
              }
            },
          });
        } catch (err) {
          NS.toast(err.message || "Failed to load labels", true);
        }
      });

    host
      .querySelector("#sr-side-assign")
      ?.addEventListener("click", async (e) => {
        const anchor = e.currentTarget;
        try {
          const users = await NS.api.getAllAssignees();
          NS.ui.openPopover({
            anchor,
            title: "Assignees",
            items: users.map((u) => ({
              value: u.login,
              label: u.login,
              avatar: u,
            })),
            selected: (issue.assignees || []).map((u) => u.login),
            multi: true,
            async onApply(vals) {
              try {
                await NS.api.editIssue(number, {
                  assignees: vals.slice(0, 10),
                });
                NS.toast("Assignees updated");
                renderIssueDetail(host, number, gen);
              } catch (err) {
                NS.toast(err.message || "Failed to update assignees", true);
              }
            },
          });
        } catch (err) {
          NS.toast(err.message || "Failed to load assignees", true);
        }
      });

    host.querySelector("#sr-side-ms")?.addEventListener("click", async (e) => {
      const anchor = e.currentTarget;
      try {
        const miles = await NS.api.getAllMilestones();
        NS.ui.openPopover({
          anchor,
          title: "Milestone",
          items: miles.map((m) => ({
            value: String(m.number),
            label: m.title,
          })),
          selected: issue.milestone ? [String(issue.milestone.number)] : [],
          async onChange(val) {
            try {
              await NS.api.editIssue(number, {
                milestone: val ? Number(val) : null,
              });
              NS.toast("Milestone updated");
              renderIssueDetail(host, number, gen);
            } catch (err) {
              NS.toast(err.message || "Failed to update milestone", true);
            }
          },
        });
      } catch (err) {
        NS.toast(err.message || "Failed to load milestones", true);
      }
    });

    // Pin / Lock / Close not planned
    host.querySelector("#sr-pin-btn")?.addEventListener("click", async () => {
      const action = issue.pinned ? "unpin" : "pin";
      try {
        await NS.api.changeIssueState(number, action);
        NS.toast(issue.pinned ? "Issue unpinned" : "Issue pinned");
        renderIssueDetail(host, number, gen);
      } catch (err) {
        NS.toast(err.message || "Pin action failed", true);
      }
    });

    host.querySelector("#sr-lock-btn")?.addEventListener("click", async (e) => {
      if (issue.locked) {
        try {
          await NS.api.changeIssueState(number, "unlock");
          NS.toast("Conversation unlocked");
          renderIssueDetail(host, number, gen);
        } catch (err) {
          NS.toast(err.message || "Unlock failed", true);
        }
        return;
      }
      NS.ui.openPopover({
        anchor: e.currentTarget,
        title: "Lock conversation",
        subtitle: "Choose optional lock reason",
        searchable: false,
        items: [
          { value: "resolved", label: "Resolved" },
          { value: "off-topic", label: "Off-topic" },
          { value: "too heated", label: "Too heated" },
          { value: "spam", label: "Spam" },
        ],
        async onChange(reason) {
          try {
            await NS.api.changeIssueState(
              number,
              "lock",
              reason ? { lock_reason: reason } : {},
            );
            NS.toast("Conversation locked");
            renderIssueDetail(host, number, gen);
          } catch (err) {
            NS.toast(err.message || "Lock failed", true);
          }
        },
      });
    });

    host
      .querySelector("#sr-close-np-btn")
      ?.addEventListener("click", async () => {
        try {
          await NS.api.changeIssueState(number, "close", {
            reason: "not_planned",
          });
          NS.toast(`Closed #${number} as not planned`);
          renderIssueDetail(host, number, gen);
        } catch (err) {
          NS.toast(err.message || "Close failed", true);
        }
      });
  }

  async function renderTicketDetail(host, ticketId, gen) {
    const ic = NS.ui.ic;
    const esc = NS.esc;
    const canWrite = NS.perm("support:write");
    const canClose = NS.perm("support:close");
    const canManage = NS.perm("support:integration");

    host.innerHTML =
      `<button type="button" class="sr-btn sr-btn-sm" id="sr-tkt-back">${ic("chevron-left", "sr-ic-sm")} Back to user reports</button>` +
      `<div class="sr-card"><div class="sr-skel" style="height:220px"></div></div>`;

    host.querySelector("#sr-tkt-back").addEventListener("click", () => {
      NS.state.view = "list";
      NS.state.source = "tickets";
      NS.state.detail = null;
      NS.renderWorkspace();
    });

    let ticket;
    try {
      ticket = await NS.api.getTicket(ticketId);
      if (!NS.isCurrent(gen)) return;
    } catch (err) {
      if (!NS.isCurrent(gen)) return;
      host.innerHTML = NS.ui.errorBanner(
        err.message || "Failed to load ticket",
      );
      return;
    }

    const isClosed = ticket.status === "closed" || ticket.status === "resolved";
    const createdBlobUrls = [];

    host.innerHTML =
      `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap">` +
      `<button type="button" class="sr-btn sr-btn-sm" id="sr-tkt-back">${ic("chevron-left", "sr-ic-sm")} Back to user reports</button>` +
      `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">` +
      (ticket.github_number
        ? `<button type="button" class="sr-btn sr-btn-sm" id="sr-tkt-gh-link">${ic("external", "sr-ic-sm")} Linked GitHub #${ticket.github_number}</button>`
        : canManage
          ? `<button type="button" class="sr-btn sr-btn-sm" id="sr-tkt-publish">Publish safe GitHub ref</button>`
          : "") +
      `</div>` +
      `</div>` +
      `<div class="sr-detail-head">` +
      `<div class="sr-detail-title-row">` +
      `<h2>${esc(ticket.title)}</h2>` +
      (canClose
        ? `<select id="sr-tkt-status-sel" class="sr-select" style="width:auto;min-width:155px" aria-label="Ticket status">` +
          ["open", "in_review", "awaiting_user", "resolved", "closed"]
            .map(
              (st) =>
                `<option value="${st}" ${ticket.status === st ? "selected" : ""}>${esc(st.replace("_", " "))}</option>`,
            )
            .join("") +
          `</select>`
        : "") +
      `</div>` +
      `<div class="sr-detail-meta">` +
      NS.ui.badge(
        ticket.status.replace("_", " "),
        ticket.status === "open" ? "open" : isClosed ? "closed" : "warn",
      ) +
      NS.ui.badge(ticket.category, "neutral") +
      `<span class="sr-mono">${esc(ticket.id)}</span>` +
      `<span>· submitted ${esc(NS.ui.relTime(ticket.created_at))}</span>` +
      `</div>` +
      `</div>` +
      `<div class="sr-thread">` +
      `<div class="sr-comment is-author">` +
      `<div class="sr-comment-head"><strong>Private User Report</strong><span class="sr-muted">${esc(NS.ui.fullTime(ticket.created_at))}</span></div>` +
      `<div class="sr-comment-body" style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(ticket.description)}</div>` +
      `<div id="sr-ticket-diagnostics" class="sr-crash-detail" style="padding:16px">Loading private diagnostics…</div>` +
      `<div id="sr-tkt-atts" style="padding:0 16px 14px"></div>` +
      `</div>` +
      (ticket.messages || [])
        .map(
          (m) =>
            `<div class="sr-comment">` +
            `<div class="sr-comment-head">` +
            `<span class="sr-comment-author">` +
            `${NS.ui.avatar(m.author === "admin" ? "Admin" : "User", true)}` +
            `<strong>${m.author === "admin" ? "Support Team" : "App User"}</strong>` +
            `<span class="sr-muted">${esc(NS.ui.relTime(m.created_at))}</span>` +
            `</span>` +
            `</div>` +
            `<div class="sr-comment-body" style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(m.body)}</div>` +
            `</div>`,
        )
        .join("") +
      (canWrite && !isClosed
        ? `<div class="sr-card" style="display:grid;gap:10px">` +
          `<label class="sr-field-label" for="sr-tkt-reply-ta">Private Reply to User</label>` +
          `<textarea id="sr-tkt-reply-ta" class="sr-textarea" rows="4" placeholder="Write a private reply visible only inside the user's app…"></textarea>` +
          `<div style="display:flex;justify-content:flex-end">` +
          `<button type="button" class="sr-btn sr-btn-primary" id="sr-tkt-reply-btn">Send private reply</button>` +
          `</div>` +
          `</div>`
        : isClosed
          ? `<div class="sr-muted">This ticket is ${esc(ticket.status)}. Reopen it to send replies.</div>`
          : "") +
      `</div>`;

    const diagHost = host.querySelector("#sr-ticket-diagnostics");
    NS.api
      .ticketDiagnostics(ticketId)
      .then((result) => {
        if (!diagHost.isConnected || !NS.isCurrent(gen)) return;
        const fields = Object.entries(result.diagnostics || {});
        diagHost.innerHTML = fields.length
          ? `<details><summary>Private app diagnostics</summary><div class="sr-crash-fields">${fields.map(([k, v]) => `<div><small>${esc(k.replaceAll("_", " "))}</small><strong>${esc(String(v))}</strong></div>`).join("")}</div></details>`
          : '<span class="sr-muted">No app diagnostics submitted.</span>';
      })
      .catch((err) => {
        if (diagHost.isConnected)
          diagHost.textContent = "Diagnostics unavailable: " + err.message;
      });

    host.querySelector("#sr-tkt-back").addEventListener("click", () => {
      createdBlobUrls.forEach((u) => {
        try {
          URL.revokeObjectURL(u);
        } catch (_) {}
      });
      NS.state.view = "list";
      NS.state.source = "tickets";
      NS.state.detail = null;
      NS.renderWorkspace();
    });

    host.querySelector("#sr-tkt-gh-link")?.addEventListener("click", () => {
      NS.openIssueDetail(ticket.github_number);
    });

    host.querySelector("#sr-tkt-publish")?.addEventListener("click", () => {
      NS.confirmBox({
        title: "Create safe GitHub reference?",
        msg: "Only an anonymized reference marker with category labels is published to GitHub. The user's title, description, messages, and private screenshots remain strictly private.",
        ok: "Publish marker",
        async onOk() {
          try {
            const updated = await NS.api.publishTicket(ticket.id);
            NS.toast(`Linked GitHub #${updated.github_number}`);
            renderTicketDetail(host, ticket.id, gen);
          } catch (err) {
            NS.toast(err.message || "Publish failed", true);
          }
        },
      });
    });

    host
      .querySelector("#sr-tkt-status-sel")
      ?.addEventListener("change", async (e) => {
        try {
          await NS.api.changeTicketStatus(ticket.id, e.target.value);
          NS.toast(`Status updated to ${e.target.value.replace("_", " ")}`);
          renderTicketDetail(host, ticket.id, gen);
        } catch (err) {
          NS.toast(err.message || "Status update failed", true);
        }
      });

    host
      .querySelector("#sr-tkt-reply-btn")
      ?.addEventListener("click", async (e) => {
        const ta = host.querySelector("#sr-tkt-reply-ta");
        const msg = ta.value.trim();
        if (!msg) return NS.toast("Reply cannot be empty", true);
        e.currentTarget.disabled = true;
        try {
          await NS.api.replyTicket(ticket.id, msg);
          NS.toast("Private reply sent");
          renderTicketDetail(host, ticket.id, gen);
        } catch (err) {
          e.currentTarget.disabled = false;
          NS.toast(err.message || "Reply failed", true);
        }
      });

    // Private attachments via authenticated fetch
    const atts = ticket.attachments || [];
    const attsEl = host.querySelector("#sr-tkt-atts");
    if (atts.length) {
      attsEl.innerHTML = `<div class="sr-muted" style="margin-bottom:6px">Private screenshots (${atts.length})</div><div class="sr-img-strip" id="sr-tkt-strip">Loading screenshots…</div>`;
      const strip = attsEl.querySelector("#sr-tkt-strip");
      const lbImages = atts.map((a, idx) => ({
        privatePath: NS.api.ticketAttachmentUrl(ticket.id, a.id),
        alt: `Screenshot ${idx + 1} (${NS.attachments.fmtBytes(a.size)})`,
      }));
      Promise.all(
        atts.map((a, i) =>
          NS.api
            .fetchPrivateBlobUrl(NS.api.ticketAttachmentUrl(ticket.id, a.id))
            .then((url) => ({ idx: i, url }))
            .catch(() => ({ idx: i, url: null })),
        ),
      ).then((results) => {
        if (!NS.isCurrent(gen)) {
          results.forEach((r) => r.url && URL.revokeObjectURL(r.url));
          return;
        }
        strip.innerHTML = results
          .map((r) => {
            if (!r.url) {
              return `<div class="sr-badge sr-badge-danger">Failed to load image #${r.idx + 1}</div>`;
            }
            createdBlobUrls.push(r.url);
            return (
              `<button type="button" class="sr-thumb-btn" data-tkt-img="${r.idx}">` +
              `<img src="${esc(r.url)}" alt="Private attachment ${r.idx + 1}">` +
              `<span class="sr-thumb-zoom">Zoom</span>` +
              `</button>`
            );
          })
          .join("");
        strip.querySelectorAll("[data-tkt-img]").forEach((btn) => {
          btn.addEventListener("click", () => {
            NS.ui.openLightbox(lbImages, Number(btn.dataset.tktImg));
          });
        });
      });
    }
  }

  NS.detail = {
    renderIssueDetail,
    renderTicketDetail,
  };
})(typeof window !== "undefined" ? window : globalThis);
