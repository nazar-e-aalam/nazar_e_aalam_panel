/* Nazar-e-Aalam — Reusable Support UI components (Icons, Labels, Popover, Lightbox, Skeletons) */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});
  const esc = (v) => NS.esc(v);

  const SVG_PATHS = {
    "issue-open":
      '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2.2" fill="currentColor"/>',
    "issue-closed":
      '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.3 2.3 4.7-5"/>',
    "issue-skip": '<circle cx="12" cy="12" r="9"/><path d="M8.5 15.5l7-7"/>',
    pin: '<path d="M12 17v5M9 3h6l-1 6 3 3v2H7v-2l3-3z"/>',
    lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 018 0v4"/>',
    unlock:
      '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 017.5-1.8"/>',
    comment:
      '<path d="M21 12a8.5 8.5 0 01-8.5 8.5A8.4 8.4 0 018 19.3L3 20.5l1.2-4.6A8.5 8.5 0 1121 12z"/>',
    tag: '<path d="M12 3H5a2 2 0 00-2 2v7l8.5 8.5a2 2 0 002.8 0l5.2-5.2a2 2 0 000-2.8z"/><circle cx="7.5" cy="7.5" r="1.2" fill="currentColor"/>',
    milestone: '<path d="M4 4v16M4 6h12l-2 3.5L16 13H4"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 20c0-4 3.6-6 8-6s8 2 8 6"/>',
    users:
      '<circle cx="9" cy="8" r="3.2"/><path d="M2.5 20c0-3.5 3-5.2 6.5-5.2s6.5 1.7 6.5 5.2"/><circle cx="17" cy="9.5" r="2.5"/><path d="M15.5 15c2.7.3 5 1.8 5 5"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4.2-4.2"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    check: '<path d="M5 12.5l4.5 4.5 9.5-10"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    "chevron-down": '<path d="M6 9l6 6 6-6"/>',
    "chevron-left": '<path d="M15 6l-6 6 6 6"/>',
    "chevron-right": '<path d="M9 6l6 6-6 6"/>',
    edit: '<path d="M4 20h4l11-11-4-4L4 16z"/>',
    trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/>',
    external:
      '<path d="M14 4h6v6M20 4L10 14M18 13v5a2 2 0 01-2 2H6a2 2 0 01-2-2V8a2 2 0 012-2h5"/>',
    quote: '<path d="M10 7H5v6h4v4H6M19 7h-5v6h4v4h-3"/>',
    refresh:
      '<path d="M4 4v6h6M20 20v-6h-6"/><path d="M20 10a8 8 0 10-8 8 8 8 0 006-3"/>',
    shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>',
    alert: '<path d="M12 3L2 20h20z"/><path d="M12 9v5M12 17.2v.3"/>',
    flame:
      '<path d="M12 3c2 3.5 6 5.8 6 10a6 6 0 11-12 0c0-2.5 1.3-4.6 3-6 .3 2 1.7 3 3 3-1-2.5 0-5 0-7z"/>',
    bell: '<path d="M18 8a6 6 0 10-12 0c0 7-3 8.5-3 8.5h18S18 15 18 8z"/><path d="M10.3 20.5a2 2 0 003.4 0"/>',
    settings:
      '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 11-2.83 2.83l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 11-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 11-2.83-2.83l.06-.06a1.65 1.65 0 00.33-1.82 1.65 1.65 0 00-1.51-1H3a2 2 0 110-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 112.83-2.83l.06.06a1.65 1.65 0 001.82.33H9a1.65 1.65 0 001-1.51V3a2 2 0 114 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 112.83 2.83l-.06.06a1.65 1.65 0 00-.33 1.82V9a1.65 1.65 0 001.51 1H21a2 2 0 110 4h-.09a1.65 1.65 0 00-1.51 1z"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    moon: '<path d="M21 12.8A9 9 0 1111.2 3 7 7 0 0021 12.8z"/>',
    monitor:
      '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    bold: '<path d="M7 5h6a3.5 3.5 0 010 7H7zM7 12h7a3.5 3.5 0 010 7H7z"/>',
    italic: '<path d="M19 4h-9M14 20H5M15 4L9 20"/>',
    strike: '<path d="M16 4H9a3 3 0 000 6h6a3 3 0 010 6H7M4 12h16"/>',
    code: '<path d="M16 18l6-6-6-6M8 6l-6 6 6 6"/>',
    "code-block":
      '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 10l-2 2 2 2M15 10l2 2-2 2M13 9l-2 6"/>',
    link: '<path d="M10 13a5 5 0 007.54.54l3-3a5 5 0 00-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 00-7.54-.54l-3 3a5 5 0 007.07 7.07l1.71-1.71"/>',
    "list-ul":
      '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="4" cy="6" r="1" fill="currentColor"/><circle cx="4" cy="12" r="1" fill="currentColor"/><circle cx="4" cy="18" r="1" fill="currentColor"/>',
    "list-ol":
      '<path d="M10 6h11M10 12h11M10 18h11M4 6h1v4M3 10h3M3 14h2.5l-2.5 3h3"/>',
    task: '<rect x="3" y="5" width="6" height="6" rx="1"/><path d="M4.5 8l1.2 1.2 2-2.2M12 8h9M3 16h6M12 16h9"/>',
    heading: '<path d="M6 4v16M18 4v16M6 12h12"/>',
    undo: '<path d="M3 8h10a5 5 0 010 10H9M7 4L3 8l4 4"/>',
    redo: '<path d="M21 8H11a5 5 0 000 10h4M17 4l4 4-4 4"/>',
    expand: '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
    compress: '<path d="M4 14h6v6M20 10h-6V4M14 10l7-7M10 14l-7 7"/>',
    image:
      '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5" fill="currentColor"/><path d="M21 16l-5-5-9 9"/>',
    dots: '<circle cx="5" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="19" cy="12" r="1.4" fill="currentColor"/>',
    inbox: '<path d="M4 4h16l2 9v7H2v-7z"/><path d="M2 13h6l2 3h4l2-3h6"/>',
    bug: '<rect x="7" y="7" width="10" height="12" rx="5"/><path d="M9 7V5M15 7V5M3 13h4M17 13h4M4 8l3 2M20 8l-3 2M4 18l3-2M20 18l-3-2M12 7v12"/>',
    chart: '<path d="M3 3v18h18"/><path d="M7 15l4-4 4 3 5-7"/>',
  };

  function srIc(name, extraClass = "") {
    const path = SVG_PATHS[name];
    if (!path) return "";
    return `<svg class="sr-ic ${extraClass}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
  }

  function normalizeHex(hex) {
    const clean = String(hex || "6e7781")
      .replace(/^#/, "")
      .trim();
    return /^[0-9a-fA-F]{6}$/.test(clean) ? clean.toLowerCase() : "6e7781";
  }

  function hexToRgb(hex) {
    const h = normalizeHex(hex);
    return {
      r: parseInt(h.slice(0, 2), 16),
      g: parseInt(h.slice(2, 4), 16),
      b: parseInt(h.slice(4, 6), 16),
    };
  }

  function hexToHsl(r, g, b) {
    r /= 255;
    g /= 255;
    b /= 255;
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    let h = 0;
    let s = 0;
    const l = (max + min) / 2;
    if (max !== min) {
      const d = max - min;
      s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
      switch (max) {
        case r:
          h = (g - b) / d + (g < b ? 6 : 0);
          break;
        case g:
          h = (b - r) / d + 2;
          break;
        default:
          h = (r - g) / d + 4;
      }
      h /= 6;
    }
    return {
      h: Math.round(h * 360),
      s: Math.round(s * 100),
      l: Math.round(l * 100),
    };
  }

  function labelColors(hex, themeMode) {
    const h = normalizeHex(hex);
    const { r, g, b } = hexToRgb(h);
    const dark = (themeMode || NS.effectiveTheme()) === "dark";
    if (dark) {
      const hsl = hexToHsl(r, g, b);
      return {
        bg: `rgba(${r}, ${g}, ${b}, 0.18)`,
        border: `rgba(${r}, ${g}, ${b}, 0.48)`,
        fg: `hsl(${hsl.h}, ${Math.max(45, hsl.s)}%, ${Math.max(74, hsl.l)}%)`,
        dot: `#${h}`,
      };
    }
    const luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
    const fg =
      luminance > 0.62
        ? `rgb(${Math.round(r * 0.45)}, ${Math.round(g * 0.45)}, ${Math.round(b * 0.45)})`
        : `#${h}`;
    return {
      bg: `rgba(${r}, ${g}, ${b}, 0.13)`,
      border: `rgba(${r}, ${g}, ${b}, 0.35)`,
      fg,
      dot: `#${h}`,
    };
  }

  function labelChip(label, themeMode) {
    const name = typeof label === "string" ? label : label?.name || "";
    const color = typeof label === "object" ? label?.color : null;
    const c = labelColors(color || "6e7781", themeMode);
    const desc =
      typeof label === "object" && label?.description
        ? ` title="${esc(label.description)}"`
        : "";
    return (
      `<span class="sr-label"${desc} style="--lbl-bg:${c.bg};--lbl-border:${c.border};--lbl-fg:${c.fg}">` +
      `<span class="sr-label-dot" style="background:${c.dot}"></span>` +
      `<span>${esc(name)}</span></span>`
    );
  }

  function badge(text, variant = "neutral", iconName = "") {
    return `<span class="sr-badge sr-badge-${esc(variant)}">${iconName ? srIc(iconName, "sr-ic-sm") : ""}${esc(text)}</span>`;
  }

  function parseDate(iso) {
    if (!iso) return null;
    const s = String(iso);
    // Treat naive SQL datetimes as UTC cleanly
    const norm =
      /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s) &&
      !/[Z+-]\d/.test(s.slice(-6))
        ? s.replace(" ", "T") + "Z"
        : s;
    const d = new Date(norm);
    return Number.isNaN(d.getTime()) ? null : d;
  }

  function relTime(iso) {
    const d = parseDate(iso);
    if (!d) return "—";
    const diff = Math.round((Date.now() - d.getTime()) / 1000);
    if (diff < 60) return "just now";
    const m = Math.round(diff / 60);
    if (m < 60) return `${m}m ago`;
    const h = Math.round(m / 60);
    if (h < 24) return `${h}h ago`;
    const days = Math.round(h / 24);
    if (days < 30) return `${days}d ago`;
    return d.toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  }

  function fullTime(iso) {
    const d = parseDate(iso);
    if (!d) return "";
    return d.toLocaleString("en-US", {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function avatar(user, large = false) {
    const login =
      typeof user === "string" ? user : user?.login || user?.name || "?";
    const url = typeof user === "object" ? user?.avatar_url : null;
    const cls = large ? "sr-avatar sr-avatar-lg" : "sr-avatar";
    if (url && /^https:\/\//i.test(url)) {
      return `<span class="${cls}" title="${esc(login)}"><img src="${esc(url)}" alt="${esc(login)}" loading="lazy"></span>`;
    }
    const ch = String(login).trim().charAt(0).toUpperCase() || "?";
    return `<span class="${cls}" title="${esc(login)}">${esc(ch)}</span>`;
  }

  function errorBanner(msg, retryAct, retryData = "") {
    return (
      `<div class="sr-error-banner" role="alert">` +
      `<span>${srIc("alert", "sr-ic-sm")} ${esc(msg || "Request failed")}</span>` +
      (retryAct
        ? `<button type="button" class="sr-btn sr-btn-sm" data-sr-act="${esc(retryAct)}" ${retryData}>${srIc("refresh", "sr-ic-sm")} Retry</button>`
        : "") +
      `</div>`
    );
  }

  function emptyState(title, sub, btnHtml = "", iconName = "inbox") {
    return (
      `<div class="sr-empty">` +
      `<div style="color:var(--sr-text-subtle)">${srIc(iconName, "sr-ic-lg")}</div>` +
      `<strong>${esc(title)}</strong>` +
      (sub ? `<div class="sr-muted">${esc(sub)}</div>` : "") +
      (btnHtml ? `<div style="margin-top:6px">${btnHtml}</div>` : "") +
      `</div>`
    );
  }

  function issueRowsSkeleton(count = 6) {
    return Array.from({ length: count })
      .map(
        () =>
          `<div class="sr-issue-row no-check" aria-hidden="true">` +
          `<div class="sr-skel" style="width:16px;height:16px;border-radius:50%"></div>` +
          `<div style="display:grid;gap:7px">` +
          `<div class="sr-skel sr-skel-line" style="width:${48 + ((count * 7) % 30)}%"></div>` +
          `<div class="sr-skel sr-skel-line" style="width:28%;height:10px"></div>` +
          `</div>` +
          `<div class="sr-skel" style="width:52px;height:18px"></div>` +
          `</div>`,
      )
      .join("");
  }

  // ---- Searchable Popover (GitHub style dropdown) ------------------------
  let activePopover = null;

  function closePopover() {
    if (!activePopover) return;
    const { el, onDocDown, onKeyDown, onClose } = activePopover;
    document.removeEventListener("mousedown", onDocDown, true);
    document.removeEventListener("keydown", onKeyDown, true);
    el.remove();
    activePopover = null;
    if (onClose) onClose();
  }

  function openPopover({
    anchor,
    title = "Filter",
    subtitle = "",
    items = [],
    selected = [],
    multi = false,
    searchable = true,
    clearLabel = "Clear",
    emptyText = "No matches found",
    onChange,
    onApply,
    onClose,
  }) {
    const prevAnchor = activePopover?.anchor;
    closePopover();
    if (prevAnchor && prevAnchor === anchor) return;

    const selectedSet = new Set(
      Array.isArray(selected)
        ? selected.map(String)
        : selected
          ? [String(selected)]
          : [],
    );

    const pop = document.createElement("div");
    pop.className = "sr-popover";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", title);
    pop.setAttribute("data-sr-theme", NS.state.theme);

    pop.innerHTML =
      `<div class="sr-pop-head">` +
      `<div><strong>${esc(title)}</strong>${subtitle ? `<div class="sr-muted" style="font-size:11px">${esc(subtitle)}</div>` : ""}</div>` +
      `<button type="button" class="sr-btn sr-btn-ghost sr-btn-icon" data-pop-close aria-label="Close">${srIc("x", "sr-ic-sm")}</button>` +
      `</div>` +
      (searchable
        ? `<div class="sr-pop-search"><input type="search" class="sr-input" placeholder="Filter ${esc(title.toLowerCase())}..." aria-label="Filter ${esc(title)}"></div>`
        : "") +
      `<div class="sr-pop-list" role="listbox"></div>` +
      (multi || selectedSet.size
        ? `<div class="sr-pop-foot">` +
          `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-pop-clear>${esc(clearLabel)}</button>` +
          (onApply
            ? `<button type="button" class="sr-btn sr-btn-primary sr-btn-sm" data-pop-apply>Apply</button>`
            : `<button type="button" class="sr-btn sr-btn-sm" data-pop-close>Done</button>`) +
          `</div>`
        : "");

    document.body.appendChild(pop);

    const listEl = pop.querySelector(".sr-pop-list");
    const searchEl = pop.querySelector(".sr-pop-search input");
    let query = "";

    function renderItems() {
      const q = query.trim().toLowerCase();
      const filtered = items.filter((it) => {
        if (!q) return true;
        return (
          String(it.label || "")
            .toLowerCase()
            .includes(q) ||
          String(it.desc || "")
            .toLowerCase()
            .includes(q) ||
          String(it.value || "")
            .toLowerCase()
            .includes(q)
        );
      });
      if (!filtered.length) {
        listEl.innerHTML = `<div class="sr-muted" style="padding:16px;text-align:center">${esc(emptyText)}</div>`;
        return;
      }
      listEl.innerHTML = filtered
        .map((it) => {
          const val = String(it.value);
          const isSel = selectedSet.has(val);
          const dot = it.color
            ? `<span class="sr-label-dot" style="background:#${esc(normalizeHex(it.color))}"></span>`
            : it.avatar
              ? avatar(it.avatar)
              : "";
          const checkHtml = multi
            ? `<span class="sr-pop-item-box">${isSel ? srIc("check", "sr-ic-sm") : ""}</span>`
            : isSel
              ? srIc("check", "sr-ic-sm")
              : "";
          return (
            `<button type="button" class="sr-pop-item ${isSel ? "is-selected" : ""}" data-val="${esc(val)}" role="option" aria-selected="${isSel}">` +
            `<span class="sr-pop-item-check">${checkHtml}</span>` +
            `<span class="sr-pop-item-content">` +
            `<span class="sr-pop-item-title">${dot}<span>${esc(it.label)}</span></span>` +
            (it.desc
              ? `<span class="sr-pop-item-desc">${esc(it.desc)}</span>`
              : "") +
            `</span>` +
            `</button>`
          );
        })
        .join("");
    }

    function position() {
      const rect = anchor.getBoundingClientRect();
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const popRect = pop.getBoundingClientRect();
      const width = Math.min(310, vw - 24);
      let left = rect.left;
      if (left + width > vw - 12) left = Math.max(12, rect.right - width);
      let top = rect.bottom + 6;
      if (top + popRect.height > vh - 12 && rect.top > popRect.height + 16) {
        top = Math.max(12, rect.top - popRect.height - 6);
      }
      pop.style.top = `${Math.round(top)}px`;
      pop.style.left = `${Math.round(left)}px`;
    }

    renderItems();
    position();
    if (searchEl) setTimeout(() => searchEl.focus(), 10);

    pop.addEventListener("input", (e) => {
      if (e.target === searchEl) {
        query = e.target.value;
        renderItems();
      }
    });

    pop.addEventListener("click", (e) => {
      if (e.target.closest("[data-pop-close]")) {
        closePopover();
        return;
      }
      if (e.target.closest("[data-pop-clear]")) {
        selectedSet.clear();
        if (onApply) {
          renderItems();
        } else {
          if (onChange) onChange(multi ? [] : "");
          if (!multi) closePopover();
          else renderItems();
        }
        return;
      }
      if (e.target.closest("[data-pop-apply]")) {
        const vals = Array.from(selectedSet);
        closePopover();
        if (onApply) onApply(vals);
        return;
      }
      const btn = e.target.closest(".sr-pop-item");
      if (!btn) return;
      const val = btn.dataset.val;
      if (multi) {
        if (selectedSet.has(val)) selectedSet.delete(val);
        else selectedSet.add(val);
        renderItems();
        if (onChange) onChange(Array.from(selectedSet));
      } else {
        const nextVal = selectedSet.has(val) ? "" : val;
        closePopover();
        if (onChange) onChange(nextVal);
      }
    });

    const onDocDown = (e) => {
      if (pop.contains(e.target) || anchor.contains(e.target)) return;
      closePopover();
    };
    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        closePopover();
        anchor.focus();
      }
    };
    setTimeout(() => {
      document.addEventListener("mousedown", onDocDown, true);
      document.addEventListener("keydown", onKeyDown, true);
    }, 0);

    activePopover = { el: pop, anchor, onDocDown, onKeyDown, onClose };
  }

  // ---- Interactive Image Lightbox ----------------------------------------
  let activeLightbox = null;

  function closeLightbox() {
    if (!activeLightbox) return;
    const { el, onKeyDown, createdUrls } = activeLightbox;
    document.removeEventListener("keydown", onKeyDown, true);
    createdUrls.forEach((u) => {
      try {
        URL.revokeObjectURL(u);
      } catch (_) {}
    });
    el.remove();
    activeLightbox = null;
  }

  function openLightbox(images, startIndex = 0) {
    if (!Array.isArray(images) || !images.length) return;
    closeLightbox();

    let idx = Math.max(0, Math.min(startIndex, images.length - 1));
    let zoomed = false;
    const resolved = new Map();
    const createdUrls = [];

    const lb = document.createElement("div");
    lb.className = "sr-lightbox";
    lb.setAttribute("role", "dialog");
    lb.setAttribute("aria-modal", "true");
    lb.setAttribute("aria-label", "Image preview");
    lb.setAttribute("data-sr-theme", NS.state.theme);

    lb.innerHTML =
      `<div class="sr-lb-top">` +
      `<div style="display:flex;align-items:center;gap:10px">` +
      `<strong data-lb-title>Attachment preview</strong>` +
      `<span class="sr-badge sr-badge-neutral sr-num" data-lb-count>1 / 1</span>` +
      `</div>` +
      `<div style="display:flex;align-items:center;gap:8px">` +
      `<button type="button" class="sr-btn sr-btn-sm" data-lb-zoom>Actual size</button>` +
      `<a class="sr-btn sr-btn-sm" data-lb-open target="_blank" rel="noopener noreferrer" hidden>${srIc("external", "sr-ic-sm")} Open original</a>` +
      `<button type="button" class="sr-btn sr-btn-sm" data-lb-close aria-label="Close preview">${srIc("x", "sr-ic-sm")} Close</button>` +
      `</div>` +
      `</div>` +
      `<div class="sr-lb-stage">` +
      `<button type="button" class="sr-lb-nav sr-lb-prev" data-lb-prev aria-label="Previous image">${srIc("chevron-left")}</button>` +
      `<div data-lb-body></div>` +
      `<button type="button" class="sr-lb-nav sr-lb-next" data-lb-next aria-label="Next image">${srIc("chevron-right")}</button>` +
      `</div>` +
      `<div class="sr-lb-foot">` +
      `<span data-lb-alt></span>` +
      `<span class="sr-muted">Esc to close · Arrows to navigate</span>` +
      `</div>`;

    document.body.appendChild(lb);

    const countEl = lb.querySelector("[data-lb-count]");
    const altEl = lb.querySelector("[data-lb-alt]");
    const bodyEl = lb.querySelector("[data-lb-body]");
    const zoomBtn = lb.querySelector("[data-lb-zoom]");
    const openLink = lb.querySelector("[data-lb-open]");
    const prevBtn = lb.querySelector("[data-lb-prev]");
    const nextBtn = lb.querySelector("[data-lb-next]");

    async function renderSlide() {
      const item = images[idx];
      countEl.textContent = `${idx + 1} / ${images.length}`;
      altEl.textContent = item.alt || "Screenshot";
      prevBtn.hidden = images.length <= 1;
      nextBtn.hidden = images.length <= 1;
      zoomBtn.textContent = zoomed ? "Fit to screen" : "Actual size";

      let src = resolved.get(idx);
      if (!src) {
        if (item.privatePath && NS.api) {
          bodyEl.innerHTML = `<div class="sr-muted">Loading image…</div>`;
          try {
            src = await NS.api.fetchPrivateBlobUrl(item.privatePath);
            resolved.set(idx, src);
            createdUrls.push(src);
          } catch (e) {
            bodyEl.innerHTML = `<div class="sr-error-banner">${esc(e.message || "Failed to load image")}</div>`;
            openLink.hidden = true;
            return;
          }
        } else {
          src = item.src;
          resolved.set(idx, src);
        }
      }

      if (src && /^https:\/\//i.test(src)) {
        openLink.href = src;
        openLink.hidden = false;
      } else {
        openLink.hidden = true;
      }

      bodyEl.innerHTML = `<img src="${esc(src)}" alt="${esc(item.alt || "Screenshot")}" class="${zoomed ? "is-zoomed" : ""}">`;
      const img = bodyEl.querySelector("img");
      if (img) {
        img.onclick = () => {
          zoomed = !zoomed;
          img.classList.toggle("is-zoomed", zoomed);
          zoomBtn.textContent = zoomed ? "Fit to screen" : "Actual size";
        };
      }
    }

    lb.addEventListener("click", (e) => {
      if (
        e.target.closest("[data-lb-close]") ||
        e.target === lb.querySelector(".sr-lb-stage")
      ) {
        closeLightbox();
        return;
      }
      if (e.target.closest("[data-lb-zoom]")) {
        zoomed = !zoomed;
        const img = bodyEl.querySelector("img");
        if (img) img.classList.toggle("is-zoomed", zoomed);
        zoomBtn.textContent = zoomed ? "Fit to screen" : "Actual size";
        return;
      }
      if (e.target.closest("[data-lb-prev]")) {
        zoomed = false;
        idx = (idx - 1 + images.length) % images.length;
        renderSlide();
        return;
      }
      if (e.target.closest("[data-lb-next]")) {
        zoomed = false;
        idx = (idx + 1) % images.length;
        renderSlide();
      }
    });

    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        closeLightbox();
      } else if (e.key === "ArrowLeft" && images.length > 1) {
        zoomed = false;
        idx = (idx - 1 + images.length) % images.length;
        renderSlide();
      } else if (e.key === "ArrowRight" && images.length > 1) {
        zoomed = false;
        idx = (idx + 1) % images.length;
        renderSlide();
      }
    };
    document.addEventListener("keydown", onKeyDown, true);
    activeLightbox = { el: lb, onKeyDown, createdUrls };
    renderSlide();
  }

  function wireMarkdownContainer(container, images) {
    if (!container) return;
    container.querySelectorAll("[data-sr-lightbox-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = parseInt(btn.dataset.srLightboxIdx, 10) || 0;
        openLightbox(images, idx);
      });
    });
    container.querySelectorAll("[data-sr-copy-code]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const text = decodeURIComponent(btn.dataset.srCopyCode || "");
          await navigator.clipboard.writeText(text);
          const orig = btn.textContent;
          btn.textContent = "Copied";
          setTimeout(() => {
            btn.textContent = orig;
          }, 1400);
        } catch (_) {
          NS.toast("Clipboard unavailable", true);
        }
      });
    });
  }

  NS.ui = {
    ic: srIc,
    normalizeHex,
    labelColors,
    labelChip,
    badge,
    relTime,
    fullTime,
    avatar,
    errorBanner,
    emptyState,
    issueRowsSkeleton,
    openPopover,
    closePopover,
    openLightbox,
    closeLightbox,
    wireMarkdownContainer,
  };
})(typeof window !== "undefined" ? window : globalThis);
