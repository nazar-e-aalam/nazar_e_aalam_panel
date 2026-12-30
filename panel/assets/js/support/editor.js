/* Nazar-e-Aalam — GitHub-style Write / Preview Markdown Editor */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});

  function createEditor({
    mountEl,
    id = "sr-ed",
    value = "",
    placeholder = "Write a description or comment in Markdown…",
    submitLabel = "",
    submitVariant = "primary",
    extraFooterHtml = "",
    draftKey = "",
    withAttachments = false,
    allowExpand = true,
    fillHeight = false,
    minRows = 6,
    onSubmit = null,
    onDraftChange = null,
  }) {
    if (!mountEl) return null;

    const initialVal = draftKey ? NS.getDraft(draftKey) || value : value;
    let mode = "write"; // write | preview
    let expanded = false;
    let submitting = false;
    const undoStack = [initialVal];
    const redoStack = [];
    let attMgr = null;

    const esc = NS.esc;
    const ic = NS.ui.ic;

    const buttons = [
      { act: "heading", ic: "heading", title: "Heading" },
      { act: "bold", ic: "bold", title: "Bold (Ctrl+B)" },
      { act: "italic", ic: "italic", title: "Italic (Ctrl+I)" },
      { act: "strike", ic: "strike", title: "Strikethrough" },
      { sep: true },
      { act: "quote", ic: "quote", title: "Quote" },
      { act: "code", ic: "code", title: "Inline code (Ctrl+E)" },
      { act: "codeblock", ic: "code-block", title: "Code block" },
      { act: "link", ic: "link", title: "Insert link (Ctrl+K)" },
      { sep: true },
      { act: "ul", ic: "list-ul", title: "Bulleted list" },
      { act: "ol", ic: "list-ol", title: "Numbered list" },
      { act: "task", ic: "task", title: "Task list" },
      { sep: true },
      { act: "undo", ic: "undo", title: "Undo (Ctrl+Z)" },
      { act: "redo", ic: "redo", title: "Redo (Ctrl+Y)" },
    ];
    if (allowExpand) {
      buttons.push(
        { sep: true },
        { act: "expand", ic: "expand", title: "Toggle fullscreen" },
      );
    }

    const toolbarHtml = buttons
      .map((b) =>
        b.sep
          ? `<span class="sr-tool-sep" aria-hidden="true"></span>`
          : `<button type="button" class="sr-tool-btn" data-ed-tool="${b.act}" title="${esc(b.title)}" aria-label="${esc(b.title)}">${ic(b.ic, "sr-ic-sm")}</button>`,
      )
      .join("");

    mountEl.innerHTML =
      `<div class="sr-editor" id="${esc(id)}">` +
      `<div class="sr-editor-bar">` +
      `<div class="sr-editor-tabs" role="tablist">` +
      `<button type="button" class="sr-editor-tab is-active" data-ed-mode="write" role="tab" aria-selected="true">Write</button>` +
      `<button type="button" class="sr-editor-tab" data-ed-mode="preview" role="tab" aria-selected="false">Preview</button>` +
      `</div>` +
      `<div class="sr-editor-tools" data-ed-tools>${toolbarHtml}</div>` +
      `</div>` +
      `<textarea class="sr-editor-area" id="${esc(id)}-ta" rows="${minRows}" placeholder="${esc(placeholder)}">${esc(initialVal)}</textarea>` +
      `<div class="sr-editor-preview sr-md" id="${esc(id)}-prev" hidden></div>` +
      (withAttachments
        ? `<div data-ed-att-grid></div>` +
          `<div class="sr-editor-drop" data-ed-drop>` +
          `<label class="sr-attach-btn">` +
          `${ic("image", "sr-ic-sm")} <span>Attach screenshots</span>` +
          `<input type="file" accept="image/png,image/jpeg,image/webp" multiple data-ed-file>` +
          `</label>` +
          `<span>Drag & drop or paste images (PNG, JPEG, WebP · max 6 MiB · up to 10)</span>` +
          `</div>`
        : "") +
      (submitLabel || extraFooterHtml
        ? `<div class="sr-editor-drop" style="border-top:1px solid var(--sr-border);background:var(--sr-surface)">` +
          `<span class="sr-muted">Markdown supported · Ctrl+Enter to submit</span>` +
          `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-left:auto">` +
          extraFooterHtml +
          (submitLabel
            ? `<button type="button" class="sr-btn sr-btn-${esc(submitVariant)}" data-ed-submit>${esc(submitLabel)}</button>`
            : "") +
          `</div>` +
          `</div>`
        : "") +
      `</div>`;

    const rootEl = mountEl.querySelector(`#${id}`);
    const ta = rootEl.querySelector(`#${id}-ta`);
    const prev = rootEl.querySelector(`#${id}-prev`);
    const toolsEl = rootEl.querySelector("[data-ed-tools]");
    const submitBtn = rootEl.querySelector("[data-ed-submit]");
    const attGridEl = rootEl.querySelector("[data-ed-att-grid]");
    const dropEl = rootEl.querySelector("[data-ed-drop]");
    const fileInput = rootEl.querySelector("[data-ed-file]");

    if (withAttachments && NS.attachments) {
      attMgr = NS.attachments.createManager({
        onChange() {
          attMgr.renderGrid(attGridEl);
        },
      });
    }

    function autoSize() {
      if (expanded) {
        ta.style.height = "";
        return;
      }
      if (fillHeight) {
        ta.style.height = "";
        if (ta.scrollHeight > ta.clientHeight + 2) {
          ta.style.height = `${Math.min(720, ta.scrollHeight)}px`;
        }
        return;
      }
      ta.style.height = "auto";
      ta.style.height = `${Math.min(440, Math.max(155, ta.scrollHeight))}px`;
    }

    function pushUndo(val) {
      if (undoStack[undoStack.length - 1] !== val) {
        undoStack.push(val);
        if (undoStack.length > 60) undoStack.shift();
        redoStack.length = 0;
      }
    }

    function syncDraft() {
      if (draftKey) NS.setDraft(draftKey, ta.value);
      if (typeof onDraftChange === "function") onDraftChange(ta.value);
    }

    let previewJob = 0;

    function paintPreview() {
      const text = ta.value;
      const snap = attMgr ? attMgr.getSnapshot() : { items: [] };
      if (!text.trim() && !snap.items.length) {
        prev.innerHTML = `<div class="sr-muted">Nothing to preview.</div>`;
        return;
      }
      let rendered;
      try {
        rendered = NS.markdown.render(text);
      } catch (err) {
        console.error("[markdown preview]", err);
        prev.innerHTML = `<div class="sr-error-banner">Preview failed. Your text is unchanged.</div><pre style="white-space:pre-wrap">${esc(text)}</pre>`;
        return;
      }
      let extraImgsHtml = "";
      const allImgs = rendered.images.slice();
      if (snap.items.length) {
        const queuedThumbs = snap.items
          .map((it) => {
            const idx = allImgs.length;
            allImgs.push({ src: it.url || it.previewUrl, alt: it.name });
            return (
              `<button type="button" class="sr-thumb-btn" data-sr-lightbox-idx="${idx}">` +
              `<img src="${esc(it.url || it.previewUrl)}" alt="${esc(it.name)}">` +
              `<span class="sr-thumb-zoom">Queued</span>` +
              `</button>`
            );
          })
          .join("");
        extraImgsHtml = `<div style="margin-top:12px"><div class="sr-muted" style="margin-bottom:4px">Queued attachments (${snap.items.length})</div><div class="sr-img-strip">${queuedThumbs}</div></div>`;
      }
      prev.innerHTML = (rendered.html || "") + extraImgsHtml;
      NS.ui.wireMarkdownContainer(prev, allImgs);
    }

    // Render after the tab switch has painted, so the click never blocks on parsing,
    // and drop the result if the user already switched back to Write.
    function renderPreview() {
      const job = ++previewJob;
      prev.innerHTML = `<div class="sr-muted">Rendering preview…</div>`;
      const run = () => {
        if (job !== previewJob || mode !== "preview") return;
        paintPreview();
      };
      if (typeof requestAnimationFrame === "function")
        requestAnimationFrame(() => setTimeout(run, 0));
      else setTimeout(run, 0);
    }

    function setMode(next) {
      mode = next;
      rootEl.querySelectorAll("[data-ed-mode]").forEach((btn) => {
        const active = btn.dataset.edMode === mode;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-selected", String(active));
      });
      if (mode === "preview") {
        ta.hidden = true;
        prev.hidden = false;
        toolsEl.hidden = true;
        renderPreview();
      } else {
        ta.hidden = false;
        prev.hidden = true;
        toolsEl.hidden = false;
        autoSize();
        ta.focus();
      }
    }

    function wrapSelection(before, after, fallbackText) {
      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      const val = ta.value;
      const selected = val.slice(start, end) || fallbackText || "";
      const next =
        val.slice(0, start) + before + selected + after + val.slice(end);
      pushUndo(val);
      ta.value = next;
      const selStart = start + before.length;
      const selEnd = selStart + selected.length;
      ta.focus();
      ta.setSelectionRange(selStart, selEnd);
      autoSize();
      syncDraft();
    }

    function prefixLines(prefixFn) {
      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      const val = ta.value;
      const lineStart = val.lastIndexOf("\n", start - 1) + 1;
      const afterEnd = val.indexOf("\n", end);
      const lineEnd = afterEnd === -1 ? val.length : afterEnd;
      const block = val.slice(lineStart, lineEnd);
      const lines = block.split("\n");
      const replaced = lines.map((line, idx) => prefixFn(line, idx)).join("\n");
      pushUndo(val);
      ta.value = val.slice(0, lineStart) + replaced + val.slice(lineEnd);
      ta.focus();
      ta.setSelectionRange(lineStart, lineStart + replaced.length);
      autoSize();
      syncDraft();
    }

    function applyTool(act) {
      if (mode !== "write" && act !== "expand") return;
      switch (act) {
        case "heading":
          prefixLines((line) =>
            line.startsWith("### ") ? line : `### ${line}`,
          );
          break;
        case "bold":
          wrapSelection("**", "**", "bold text");
          break;
        case "italic":
          wrapSelection("_", "_", "italic text");
          break;
        case "strike":
          wrapSelection("~~", "~~", "strikethrough");
          break;
        case "code":
          wrapSelection("`", "`", "code");
          break;
        case "codeblock":
          wrapSelection("\n```\n", "\n```\n", "code here");
          break;
        case "quote":
          prefixLines((line) => `> ${line}`);
          break;
        case "ul":
          prefixLines((line) => `- ${line}`);
          break;
        case "ol":
          prefixLines((line, idx) => `${idx + 1}. ${line}`);
          break;
        case "task":
          prefixLines((line) => `- [ ] ${line}`);
          break;
        case "link": {
          const start = ta.selectionStart;
          const end = ta.selectionEnd;
          const sel = ta.value.slice(start, end) || "link text";
          const url = "https://";
          const snippet = `[${sel}](${url})`;
          pushUndo(ta.value);
          ta.value = ta.value.slice(0, start) + snippet + ta.value.slice(end);
          const urlStart = start + sel.length + 3;
          ta.focus();
          ta.setSelectionRange(urlStart, urlStart + url.length);
          autoSize();
          syncDraft();
          break;
        }
        case "undo":
          if (undoStack.length > 1) {
            redoStack.push(ta.value);
            const prevVal = undoStack.pop();
            ta.value = prevVal;
            autoSize();
            syncDraft();
          }
          break;
        case "redo":
          if (redoStack.length) {
            undoStack.push(ta.value);
            ta.value = redoStack.pop();
            autoSize();
            syncDraft();
          }
          break;
        case "expand": {
          expanded = !expanded;
          rootEl.classList.toggle("is-expanded", expanded);
          const btn = rootEl.querySelector('[data-ed-tool="expand"]');
          if (btn)
            btn.innerHTML = ic(expanded ? "compress" : "expand", "sr-ic-sm");
          autoSize();
          break;
        }
      }
    }

    function triggerSubmit() {
      if (submitting || typeof onSubmit !== "function") return;
      onSubmit({
        value: ta.value,
        attMgr,
        editor: apiObj,
      });
    }

    rootEl.addEventListener("click", (e) => {
      const modeBtn = e.target.closest("[data-ed-mode]");
      if (modeBtn) {
        setMode(modeBtn.dataset.edMode);
        return;
      }
      const toolBtn = e.target.closest("[data-ed-tool]");
      if (toolBtn) {
        applyTool(toolBtn.dataset.edTool);
        return;
      }
      if (e.target.closest("[data-ed-submit]")) {
        triggerSubmit();
      }
    });

    let undoTimer = null;
    ta.addEventListener("input", () => {
      autoSize();
      syncDraft();
      clearTimeout(undoTimer);
      undoTimer = setTimeout(() => pushUndo(ta.value), 350);
    });

    ta.addEventListener("keydown", (e) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key === "Enter") {
        e.preventDefault();
        triggerSubmit();
        return;
      }
      if (!mod) return;
      const k = e.key.toLowerCase();
      if (k === "b") {
        e.preventDefault();
        applyTool("bold");
      } else if (k === "i") {
        e.preventDefault();
        applyTool("italic");
      } else if (k === "k") {
        e.preventDefault();
        applyTool("link");
      } else if (k === "e") {
        e.preventDefault();
        applyTool("code");
      }
    });

    if (withAttachments && attMgr) {
      if (fileInput) {
        fileInput.addEventListener("change", () => {
          if (fileInput.files?.length) attMgr.addFiles(fileInput.files);
          fileInput.value = "";
        });
      }
      if (dropEl) {
        dropEl.addEventListener("dragover", (e) => {
          e.preventDefault();
          dropEl.classList.add("is-dragover");
        });
        dropEl.addEventListener("dragleave", () =>
          dropEl.classList.remove("is-dragover"),
        );
        dropEl.addEventListener("drop", (e) => {
          e.preventDefault();
          dropEl.classList.remove("is-dragover");
          if (e.dataTransfer?.files?.length)
            attMgr.addFiles(e.dataTransfer.files);
        });
      }
      ta.addEventListener("paste", (e) => {
        const files = e.clipboardData?.files;
        if (files && files.length) {
          const imgs = Array.from(files).filter((f) =>
            f.type.startsWith("image/"),
          );
          if (imgs.length) {
            e.preventDefault();
            attMgr.addFiles(imgs);
          }
        }
      });
    }

    autoSize();

    const apiObj = {
      getValue: () => ta.value,
      setValue(next) {
        pushUndo(ta.value);
        ta.value = String(next ?? "");
        autoSize();
        syncDraft();
        if (mode === "preview") renderPreview();
      },
      insertQuote(quoteText) {
        const quoted = String(quoteText || "")
          .trim()
          .split("\n")
          .map((l) => `> ${l}`)
          .join("\n");
        if (!quoted) return;
        const prefix = ta.value.trim() ? `${ta.value.trimEnd()}\n\n` : "";
        this.setValue(`${prefix}${quoted}\n\n`);
        setMode("write");
        ta.focus();
      },
      focus() {
        setMode("write");
        ta.focus();
      },
      setSubmitting(flag) {
        submitting = !!flag;
        if (submitBtn) submitBtn.disabled = submitting;
        ta.disabled = submitting;
      },
      getAttachmentsManager: () => attMgr,
      clearDraft() {
        if (draftKey) NS.clearDraft(draftKey);
      },
      destroy() {
        clearTimeout(undoTimer);
        if (attMgr) attMgr.destroy();
      },
    };

    return apiObj;
  }

  NS.editor = { create: createEditor };
})(typeof window !== "undefined" ? window : globalThis);
