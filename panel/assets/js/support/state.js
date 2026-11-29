/* Nazar-e-Aalam — Support & Reliability state management */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});
  const THEME_KEY = "nea:sr_theme_v1";

  function readStoredTheme() {
    try {
      const v = localStorage.getItem(THEME_KEY);
      if (v === "light" || v === "dark" || v === "auto") return v;
    } catch (_) {}
    return "light";
  }

  function defaultFilters() {
    return {
      state: "open",
      q: "",
      labels: [],
      assignee: "",
      author: "",
      milestone: "",
      platform: "",
      channel: "",
      issue_type: "",
      sort: "created",
      direction: "desc",
    };
  }

  function defaultTicketFilters() {
    return {
      status: "",
      category: "",
      q: "",
      page: 1,
      per_page: 25,
    };
  }

  const state = {
    theme: readStoredTheme(),
    tab: "overview", // overview | issues | labels | notifications | settings
    view: "list", // list | detail | compose | ticket
    source: "github", // github | tickets | crashes
    detail: null, // { type: 'issue'|'ticket', id }
    scrollY: 0,
    filters: defaultFilters(),
    page: 1,
    per_page: 30,
    ticketFilters: defaultTicketFilters(),
    selected: new Set(),
    counts: { open: null, closed: null },
    drafts: {},
    notifFilter: "all", // all | unread
    unreadCount: 0,
    generation: 0,
    abortController: null,
    metaCache: {
      labels: null,
      assignees: null,
      milestones: null,
      fetchedAt: 0,
    },
  };

  NS.state = state;

  NS.setTheme = function setTheme(mode) {
    if (mode !== "auto" && mode !== "light" && mode !== "dark") return;
    state.theme = mode;
    try {
      localStorage.setItem(THEME_KEY, mode);
    } catch (_) {}
    const shell = document.querySelector(".sr-shell");
    if (shell) shell.setAttribute("data-sr-theme", mode);
    document
      .querySelectorAll(".sr-popover, .sr-lightbox")
      .forEach((el) => el.setAttribute("data-sr-theme", mode));
  };

  NS.effectiveTheme = function effectiveTheme() {
    if (state.theme === "light" || state.theme === "dark") return state.theme;
    if (
      typeof window !== "undefined" &&
      window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: dark)").matches
    ) {
      return "dark";
    }
    return "light";
  };

  NS.perm = function perm(code) {
    if (typeof can === "function") return can(code);
    if (typeof root.can === "function") return root.can(code);
    return true;
  };

  NS.esc = function esc(v) {
    return String(v ?? "").replace(
      /[&<>"']/g,
      (ch) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[ch],
    );
  };

  NS.toast = function showToast(msg, bad = false) {
    if (root.api && typeof root.api.toast === "function") {
      return root.api.toast(msg, bad);
    }
    if (typeof toast === "function") return toast(msg, bad);
    if (typeof root.toast === "function") return root.toast(msg, bad);
  };

  NS.openModal = function showModal(html, size = "") {
    if (typeof openModal === "function") return openModal(html, size);
    if (typeof root.openModal === "function") return root.openModal(html, size);
  };

  NS.closeModal = function hideModal() {
    if (typeof closeModal === "function") return closeModal();
    if (typeof root.closeModal === "function") return root.closeModal();
  };

  NS.modalHeader = function renderModalHeader(title) {
    if (typeof modalHeader === "function") return modalHeader(title);
    if (typeof root.modalHeader === "function") return root.modalHeader(title);
    return (
      `<div class="mh"><h3 id="mt">${NS.esc(title)}</h3>` +
      `<button type="button" class="x" data-act="close" aria-label="Close">×</button></div>`
    );
  };

  NS.confirmBox = function showConfirmBox(opts) {
    if (typeof confirmBox === "function") return confirmBox(opts);
    if (typeof root.confirmBox === "function") return root.confirmBox(opts);
  };

  NS.resetFilters = function resetFilters() {
    const keepState = state.filters.state || "open";
    state.filters = defaultFilters();
    state.filters.state = keepState;
    state.page = 1;
    state.selected.clear();
  };

  NS.activeFilterCount = function activeFilterCount() {
    const f = state.filters;
    let n = 0;
    if (f.q) n++;
    if (f.labels.length) n += f.labels.length;
    if (f.assignee) n++;
    if (f.author) n++;
    if (f.milestone) n++;
    if (f.platform) n++;
    if (f.channel) n++;
    if (f.issue_type) n++;
    return n;
  };

  NS.getDraft = function getDraft(key) {
    return state.drafts[key] || "";
  };

  NS.setDraft = function setDraft(key, val) {
    if (!key) return;
    if (!val) delete state.drafts[key];
    else state.drafts[key] = String(val);
  };

  NS.clearDraft = function clearDraft(key) {
    if (key) delete state.drafts[key];
  };

  NS.nextGen = function nextGen() {
    if (state.abortController) {
      try {
        state.abortController.abort();
      } catch (_) {}
    }
    state.abortController =
      typeof AbortController !== "undefined" ? new AbortController() : null;
    state.generation += 1;
    return state.generation;
  };

  NS.isCurrent = function isCurrent(gen) {
    return gen === state.generation && !!document.getElementById("sr-content");
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS;
  }
})(typeof window !== "undefined" ? window : globalThis);
