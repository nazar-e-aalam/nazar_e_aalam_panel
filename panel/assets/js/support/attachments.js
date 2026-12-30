/* Nazar-e-Aalam — Multi-image attachment upload & validation manager */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});

  const MAX_BYTES = 6 * 1024 * 1024;
  const MAX_FILES = 10;
  const ALLOWED_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

  function fmtBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 1024) return `${bytes || 0} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  const RING_RADIUS = 16;
  const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

  function createAttachmentManager({ onChange } = {}) {
    let seq = 0;
    const items = [];
    const rejectErrors = [];
    let mountedContainer = null;

    function notify() {
      if (typeof onChange === "function") onChange(getSnapshot());
    }

    function getSnapshot() {
      return {
        items: items.slice(),
        errors: rejectErrors.slice(),
        urls: items
          .filter((x) => x.status === "uploaded" && x.url)
          .map((x) => x.url),
        uploading: items.some((x) => x.status === "uploading"),
        hasFailed: items.some((x) => x.status === "failed"),
        pendingCount: items.filter(
          (x) => x.status === "ready" || x.status === "failed",
        ).length,
      };
    }

    function addFiles(fileList) {
      rejectErrors.length = 0;
      const incoming = Array.from(fileList || []);
      for (const file of incoming) {
        if (!file) continue;
        if (items.length >= MAX_FILES) {
          rejectErrors.push(
            `Maximum ${MAX_FILES} images allowed per submission.`,
          );
          break;
        }
        if (!ALLOWED_TYPES.has(file.type)) {
          rejectErrors.push(
            `${file.name || "File"}: only PNG, JPEG, or WebP images are supported.`,
          );
          continue;
        }
        if (file.size <= 0) {
          rejectErrors.push(`${file.name || "File"}: file is empty.`);
          continue;
        }
        if (file.size > MAX_BYTES) {
          rejectErrors.push(
            `${file.name || "File"}: exceeds 6 MiB limit (${fmtBytes(file.size)}).`,
          );
          continue;
        }
        const sig = `${file.name}:${file.size}:${file.lastModified}`;
        if (items.some((x) => x.sig === sig)) {
          rejectErrors.push(`${file.name || "Image"}: already attached.`);
          continue;
        }
        const previewUrl =
          typeof URL !== "undefined" && URL.createObjectURL
            ? URL.createObjectURL(file)
            : "";
        items.push({
          id: `att_${++seq}`,
          sig,
          file,
          name: file.name || `screenshot-${seq}.png`,
          size: file.size,
          previewUrl,
          status: "ready", // ready | uploading | uploaded | failed
          progress: 0,
          phase: "ready", // ready | uploading | processing | done
          url: null,
          error: "",
        });
      }
      notify();
      return getSnapshot();
    }

    function remove(id) {
      const idx = items.findIndex((x) => x.id === id);
      if (idx === -1) return;
      const [removed] = items.splice(idx, 1);
      if (
        removed.previewUrl &&
        typeof URL !== "undefined" &&
        URL.revokeObjectURL
      ) {
        try {
          URL.revokeObjectURL(removed.previewUrl);
        } catch (_) {}
      }
      notify();
    }

    function patchProgressDom(item) {
      if (!mountedContainer) return;
      const card = mountedContainer.querySelector(`[data-att-id="${item.id}"]`);
      if (!card) return;
      const pct = Math.max(0, Math.min(100, Math.round(item.progress || 0)));
      const pctEl = card.querySelector("[data-att-prog-pct]");
      const labelEl = card.querySelector("[data-att-prog-label]");
      const barEl = card.querySelector("[data-att-prog-bar]");
      const ringEl = card.querySelector("[data-att-prog-ring]");
      const badgeEl = card.querySelector("[data-att-status-badge]");
      if (pctEl) pctEl.textContent = `${pct}%`;
      if (labelEl) {
        labelEl.textContent =
          item.phase === "processing" ? "Finalizing…" : "Uploading…";
      }
      if (barEl) barEl.style.width = `${pct}%`;
      if (ringEl) {
        const offset = RING_CIRCUMFERENCE * (1 - pct / 100);
        ringEl.style.strokeDashoffset = offset.toFixed(2);
      }
      if (badgeEl) {
        badgeEl.textContent =
          item.phase === "processing" ? `Finalizing ${pct}%` : `${pct}%`;
      }
    }

    async function uploadOne(item) {
      if (!item || item.status === "uploaded") return item?.url || null;
      item.status = "uploading";
      item.progress = 0;
      item.phase = "uploading";
      item.error = "";
      notify();
      try {
        const res = await NS.api.uploadIssueAttachment(item.file, (info) => {
          item.progress = info?.percent ?? item.progress;
          item.phase = info?.phase || "uploading";
          patchProgressDom(item);
        });
        item.status = "uploaded";
        item.progress = 100;
        item.phase = "done";
        item.url = res.url;
        item.error = "";
        notify();
        return item.url;
      } catch (err) {
        item.status = "failed";
        item.progress = 0;
        item.phase = "failed";
        item.error = err?.message || "Upload failed";
        notify();
        throw err;
      }
    }

    async function retry(id) {
      const item = items.find((x) => x.id === id);
      if (!item) return null;
      return uploadOne(item);
    }

    async function uploadAll() {
      const failures = [];
      for (const item of items) {
        if (item.status === "uploaded") continue;
        try {
          await uploadOne(item);
        } catch (err) {
          failures.push({
            id: item.id,
            name: item.name,
            error: err?.message || "Upload failed",
          });
        }
      }
      if (failures.length) {
        const msg = failures.map((f) => `${f.name}: ${f.error}`).join("; ");
        throw new Error(`Some image uploads failed — ${msg}`);
      }
      return items.filter((x) => x.url).map((x) => x.url);
    }

    function clear() {
      while (items.length) {
        const it = items.pop();
        if (
          it.previewUrl &&
          typeof URL !== "undefined" &&
          URL.revokeObjectURL
        ) {
          try {
            URL.revokeObjectURL(it.previewUrl);
          } catch (_) {}
        }
      }
      rejectErrors.length = 0;
      notify();
    }

    function renderGrid(container) {
      if (!container) return;
      mountedContainer = container;
      const snap = getSnapshot();
      const esc = NS.esc;
      const errHtml = snap.errors.length
        ? `<div class="sr-error-banner" style="margin:8px 12px 0">` +
          `<span>${NS.ui.ic("alert", "sr-ic-sm")} ${esc(snap.errors.join(" "))}</span>` +
          `<button type="button" class="sr-btn sr-btn-ghost sr-btn-icon" data-att-err-dismiss aria-label="Dismiss message">${NS.ui.ic("x", "sr-ic-sm")}</button>` +
          `</div>`
        : "";
      if (!snap.items.length) {
        container.innerHTML = errHtml;
        container
          .querySelector("[data-att-err-dismiss]")
          ?.addEventListener("click", () => {
            rejectErrors.length = 0;
            renderGrid(container);
          });
        return;
      }

      container.innerHTML =
        errHtml +
        `<div class="sr-attach-grid">` +
        snap.items
          .map((it) => {
            const pct = Math.max(
              0,
              Math.min(100, Math.round(it.progress || 0)),
            );
            const dashOffset = (RING_CIRCUMFERENCE * (1 - pct / 100)).toFixed(
              2,
            );
            let statusBadge = `<span class="sr-badge sr-badge-neutral">Ready</span>`;
            if (it.status === "uploading") {
              const lbl =
                it.phase === "processing" ? `Finalizing ${pct}%` : `${pct}%`;
              statusBadge = `<span class="sr-badge sr-badge-warn sr-num" data-att-status-badge>${lbl}</span>`;
            } else if (it.status === "uploaded") {
              statusBadge = `<span class="sr-badge sr-badge-open">${NS.ui.ic("check", "sr-ic-sm")} Uploaded</span>`;
            } else if (it.status === "failed") {
              statusBadge = `<span class="sr-badge sr-badge-danger" title="${esc(it.error)}">Failed</span>`;
            }

            const overlayHtml =
              it.status === "uploading"
                ? `<div class="sr-attach-overlay" aria-live="polite">` +
                  `<div class="sr-attach-ring-wrap">` +
                  `<svg class="sr-attach-ring" viewBox="0 0 40 40" aria-hidden="true">` +
                  `<circle class="sr-attach-ring-bg" cx="20" cy="20" r="${RING_RADIUS}"/>` +
                  `<circle class="sr-attach-ring-fg" data-att-prog-ring cx="20" cy="20" r="${RING_RADIUS}" stroke-dasharray="${RING_CIRCUMFERENCE.toFixed(2)}" stroke-dashoffset="${dashOffset}"/>` +
                  `</svg>` +
                  `<span class="sr-attach-pct sr-num" data-att-prog-pct>${pct}%</span>` +
                  `</div>` +
                  `<span class="sr-attach-prog-label" data-att-prog-label>${it.phase === "processing" ? "Finalizing…" : "Uploading…"}</span>` +
                  `<div class="sr-attach-bar"><div class="sr-attach-bar-fill" data-att-prog-bar style="width:${pct}%"></div></div>` +
                  `</div>`
                : it.status === "failed"
                  ? `<div class="sr-attach-overlay is-failed">` +
                    `<span class="sr-attach-prog-label">Upload failed</span>` +
                    `</div>`
                  : "";

            return (
              `<div class="sr-attach-card" data-att-id="${esc(it.id)}">` +
              `<div class="sr-attach-thumb" data-att-preview="${esc(it.id)}" title="${it.status === "uploading" ? "Uploading…" : "Click to preview"}">` +
              `<img src="${esc(it.url || it.previewUrl)}" alt="${esc(it.name)}" loading="lazy">` +
              overlayHtml +
              `</div>` +
              `<div class="sr-attach-meta">` +
              `<span class="sr-attach-name" title="${esc(it.name)}">${esc(it.name)}</span>` +
              `<span class="sr-muted sr-num sr-attach-size">${esc(fmtBytes(it.size))}</span>` +
              `</div>` +
              `<div class="sr-attach-meta">` +
              `${statusBadge}` +
              `<div class="sr-attach-actions">` +
              (it.status === "failed"
                ? `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-att-retry="${esc(it.id)}" title="Retry upload">Retry</button>`
                : "") +
              `<button type="button" class="sr-btn sr-btn-ghost sr-btn-icon" data-att-remove="${esc(it.id)}" aria-label="Remove ${esc(it.name)}" ${it.status === "uploading" ? "disabled" : ""}>${NS.ui.ic("x", "sr-ic-sm")}</button>` +
              `</div>` +
              `</div>` +
              (it.error
                ? `<div class="sr-attach-err" title="${esc(it.error)}">${esc(it.error)}</div>`
                : "") +
              `</div>`
            );
          })
          .join("") +
        `</div>`;

      container
        .querySelector("[data-att-err-dismiss]")
        ?.addEventListener("click", () => {
          rejectErrors.length = 0;
          renderGrid(container);
        });
      container.querySelectorAll("[data-att-remove]").forEach((btn) => {
        btn.addEventListener("click", () => remove(btn.dataset.attRemove));
      });
      container.querySelectorAll("[data-att-retry]").forEach((btn) => {
        btn.addEventListener("click", () =>
          retry(btn.dataset.attRetry).catch(() => {}),
        );
      });
      container.querySelectorAll("[data-att-preview]").forEach((el) => {
        el.addEventListener("click", () => {
          const id = el.dataset.attPreview;
          const idx = snap.items.findIndex((x) => x.id === id);
          if (idx === -1 || snap.items[idx].status === "uploading") return;
          if (NS.ui && typeof NS.ui.openLightbox === "function") {
            NS.ui.openLightbox(
              snap.items.map((x) => ({
                src: x.url || x.previewUrl,
                alt: x.name,
              })),
              idx,
            );
          }
        });
      });
    }

    return {
      addFiles,
      remove,
      retry,
      uploadAll,
      clear,
      destroy: clear,
      getSnapshot,
      renderGrid,
    };
  }

  NS.attachments = {
    createManager: createAttachmentManager,
    fmtBytes,
    MAX_BYTES,
    MAX_FILES,
  };
})(typeof window !== "undefined" ? window : globalThis);
