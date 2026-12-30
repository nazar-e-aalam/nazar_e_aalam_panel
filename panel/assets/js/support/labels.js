/* Nazar-e-Aalam — Support Labels Manager */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});

  const PRESET_SWATCHES = [
    "d73a4a",
    "b60205",
    "d93f0b",
    "fbca04",
    "0e8a16",
    "3ddc84",
    "006b75",
    "0a84ff",
    "0052cc",
    "5319e7",
    "8250df",
    "6e7781",
  ];

  function openLabelModal(existing, onSaved) {
    const esc = NS.esc;
    const isEdit = !!existing;
    const initColor = NS.ui.normalizeHex(existing?.color || PRESET_SWATCHES[0]);
    const initName = existing?.name || "";
    const initDesc = existing?.description || "";

    NS.openModal(
      `${NS.modalHeader(isEdit ? `Edit label "${initName}"` : "Create label")}` +
        `<div class="sr-modal">` +
        `<label>Label name` +
        `<input id="sr-lbl-name" type="text" class="sr-input" maxlength="50" value="${esc(initName)}" placeholder="e.g. regression">` +
        `</label>` +
        `<label>Description (optional)` +
        `<input id="sr-lbl-desc" type="text" class="sr-input" maxlength="100" value="${esc(initDesc)}" placeholder="Short description shown in label pickers">` +
        `</label>` +
        `<div>` +
        `<div style="font-size:12.5px;font-weight:700;margin-bottom:6px">Color</div>` +
        `<div class="sr-color-grid">` +
        `<input id="sr-lbl-picker" type="color" value="#${esc(initColor)}" aria-label="Color picker">` +
        `<input id="sr-lbl-hex" type="text" class="sr-input sr-mono" maxlength="7" value="#${esc(initColor)}" aria-label="Hex color">` +
        `<button type="button" class="sr-btn sr-btn-sm" id="sr-lbl-rand">Random</button>` +
        `</div>` +
        `<div class="sr-swatches" style="margin-top:10px">` +
        PRESET_SWATCHES.map(
          (hex) =>
            `<button type="button" class="sr-swatch ${hex === initColor ? "is-selected" : ""}" data-swatch="${hex}" style="background:#${hex}" aria-label="#${hex}"></button>`,
        ).join("") +
        `</div>` +
        `</div>` +
        `<div style="display:grid;gap:8px;padding:12px;border:1px solid var(--sr-border,rgba(0,0,0,.15));border-radius:10px">` +
        `<div style="font-size:11.5px;font-weight:700;opacity:0.75">Theme Contrast Preview</div>` +
        `<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">` +
        `<div style="padding:10px;border-radius:8px;background:#ffffff;border:1px solid #e1e4e8;display:flex;justify-content:center" id="sr-prev-light"></div>` +
        `<div style="padding:10px;border-radius:8px;background:#0d1117;border:1px solid #30363d;display:flex;justify-content:center" id="sr-prev-dark"></div>` +
        `</div>` +
        `</div>` +
        `<div id="sr-lbl-err"></div>` +
        `</div>` +
        `<div class="mfoot">` +
        `<button type="button" class="b3" data-act="close">Cancel</button>` +
        `<button type="button" class="btn" id="sr-lbl-save">${isEdit ? "Save changes" : "Create label"}</button>` +
        `</div>`,
    );

    const nameEl = document.getElementById("sr-lbl-name");
    const descEl = document.getElementById("sr-lbl-desc");
    const pickEl = document.getElementById("sr-lbl-picker");
    const hexEl = document.getElementById("sr-lbl-hex");
    const errEl = document.getElementById("sr-lbl-err");
    const lightEl = document.getElementById("sr-prev-light");
    const darkEl = document.getElementById("sr-prev-dark");
    const saveBtn = document.getElementById("sr-lbl-save");

    function updatePreview() {
      const hex = NS.ui.normalizeHex(hexEl.value);
      const lbl = { name: nameEl.value.trim() || "label preview", color: hex };
      lightEl.innerHTML = NS.ui.labelChip(lbl, "light");
      darkEl.innerHTML = NS.ui.labelChip(lbl, "dark");
      document.querySelectorAll(".sr-swatch").forEach((sw) => {
        sw.classList.toggle("is-selected", sw.dataset.swatch === hex);
      });
    }
    updatePreview();

    nameEl.addEventListener("input", updatePreview);
    pickEl.addEventListener("input", () => {
      hexEl.value = pickEl.value.toLowerCase();
      updatePreview();
    });
    hexEl.addEventListener("input", () => {
      const clean = hexEl.value.replace(/^#/, "").trim();
      if (/^[0-9a-fA-F]{6}$/.test(clean))
        pickEl.value = `#${clean.toLowerCase()}`;
      updatePreview();
    });
    document.querySelectorAll(".sr-swatch").forEach((sw) => {
      sw.addEventListener("click", () => {
        const hex = sw.dataset.swatch;
        hexEl.value = `#${hex}`;
        pickEl.value = `#${hex}`;
        updatePreview();
      });
    });
    document.getElementById("sr-lbl-rand").addEventListener("click", () => {
      const rnd = Math.floor(Math.random() * 0xffffff)
        .toString(16)
        .padStart(6, "0");
      hexEl.value = `#${rnd}`;
      pickEl.value = `#${rnd}`;
      updatePreview();
    });

    saveBtn.addEventListener("click", async () => {
      errEl.innerHTML = "";
      const name = nameEl.value.trim();
      const color = hexEl.value.replace(/^#/, "").trim();
      const description = descEl.value.trim();
      if (!name) {
        errEl.innerHTML = NS.ui.errorBanner("Label name is required.");
        return;
      }
      if (!/^[0-9a-fA-F]{6}$/.test(color)) {
        errEl.innerHTML = NS.ui.errorBanner("Enter a valid 6-digit hex color.");
        return;
      }
      saveBtn.disabled = true;
      try {
        if (isEdit) {
          await NS.api.editLabel(existing.name, { name, color, description });
          NS.toast(`Updated label "${name}"`);
        } else {
          await NS.api.createLabel({ name, color, description });
          NS.toast(`Created label "${name}"`);
        }
        NS.closeModal();
        if (onSaved) onSaved();
      } catch (err) {
        saveBtn.disabled = false;
        errEl.innerHTML = NS.ui.errorBanner(
          err.message || "Failed to save label",
        );
      }
    });
  }

  async function render(host, gen) {
    const ic = NS.ui.ic;
    const esc = NS.esc;
    const canLabels = NS.perm("support:labels");

    host.innerHTML =
      `<div class="sr-toolbar">` +
      `<div class="sr-search-wrap">` +
      `${ic("search", "sr-ic-sm")}` +
      `<input type="search" id="sr-lbl-search" class="sr-input" placeholder="Search repository labels…">` +
      `</div>` +
      `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">` +
      (canLabels
        ? `<button type="button" class="sr-btn" id="sr-lbl-init">Initialize defaults</button>` +
          `<button type="button" class="sr-btn sr-btn-primary" id="sr-lbl-new">${ic("plus", "sr-ic-sm")} New label</button>`
        : "") +
      `</div>` +
      `</div>` +
      `<div class="sr-list-box">` +
      `<div class="sr-list-head"><span><strong>Labels</strong> <span class="sr-counter" id="sr-lbl-count">—</span></span></div>` +
      `<div id="sr-lbl-list">${NS.ui.issueRowsSkeleton(6)}</div>` +
      `</div>`;

    const listEl = host.querySelector("#sr-lbl-list");
    const countEl = host.querySelector("#sr-lbl-count");
    let allLabels = [];
    let filterText = "";

    function draw() {
      const q = filterText.trim().toLowerCase();
      const filtered = allLabels.filter(
        (l) =>
          !q ||
          (l.name || "").toLowerCase().includes(q) ||
          (l.description || "").toLowerCase().includes(q),
      );
      countEl.textContent = filtered.length;
      if (!filtered.length) {
        listEl.innerHTML = NS.ui.emptyState(
          allLabels.length
            ? "No labels match search"
            : "No labels in repository",
          "Initialize recommended labels or create a custom label.",
          "",
          "tag",
        );
        return;
      }
      listEl.innerHTML = filtered
        .map(
          (l) =>
            `<div class="sr-label-table-row">` +
            `<div>${NS.ui.labelChip(l)}</div>` +
            `<div class="sr-muted">${esc(l.description || "No description")}</div>` +
            `<div style="display:flex;align-items:center;gap:6px">` +
            `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-lbl-filter="${esc(l.name)}">View issues</button>` +
            (canLabels
              ? `<button type="button" class="sr-btn sr-btn-sm" data-lbl-edit="${esc(l.name)}">Edit</button>` +
                `<button type="button" class="sr-btn sr-btn-danger sr-btn-sm" data-lbl-del="${esc(l.name)}">Delete</button>`
              : "") +
            `</div>` +
            `</div>`,
        )
        .join("");
    }

    async function load(force = false) {
      listEl.innerHTML = NS.ui.issueRowsSkeleton(6);
      try {
        allLabels = await NS.api.getAllLabels(force);
        if (!NS.isCurrent(gen)) return;
        draw();
      } catch (err) {
        if (!NS.isCurrent(gen)) return;
        listEl.innerHTML = `<div style="padding:16px">${NS.ui.errorBanner(err.message || "Failed to load labels", "retry-labels")}</div>`;
      }
    }

    host.querySelector("#sr-lbl-search").addEventListener("input", (e) => {
      filterText = e.target.value;
      draw();
    });

    host.querySelector("#sr-lbl-new")?.addEventListener("click", () => {
      openLabelModal(null, () => load(true));
    });

    host.querySelector("#sr-lbl-init")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Initializing…";
      try {
        const res = await NS.api.initDefaultLabels();
        NS.toast(
          `Labels initialized (${(res.created || []).length} created, ${(res.existing || []).length} existing)`,
        );
        await load(true);
      } catch (err) {
        NS.toast(err.message || "Initialization failed", true);
      } finally {
        btn.disabled = false;
        btn.textContent = "Initialize defaults";
      }
    });

    listEl.addEventListener("click", (e) => {
      if (e.target.closest("[data-sr-act='retry-labels']")) {
        load(true);
        return;
      }
      const fBtn = e.target.closest("[data-lbl-filter]");
      if (fBtn) {
        NS.resetFilters();
        NS.state.source = "github";
        NS.state.filters.labels = [fBtn.dataset.lblFilter];
        NS.switchTab("issues");
        return;
      }
      const eBtn = e.target.closest("[data-lbl-edit]");
      if (eBtn) {
        const found = allLabels.find((l) => l.name === eBtn.dataset.lblEdit);
        if (found) openLabelModal(found, () => load(true));
        return;
      }
      const dBtn = e.target.closest("[data-lbl-del]");
      if (dBtn) {
        const name = dBtn.dataset.lblDel;
        NS.confirmBox({
          title: `Delete label "${name}"?`,
          msg: "This removes the label from the repository and detaches it from all issues.",
          ok: "Delete",
          async onOk() {
            try {
              await NS.api.deleteLabel(name);
              NS.toast(`Deleted label "${name}"`);
              load(true);
            } catch (err) {
              NS.toast(err.message || "Delete failed", true);
            }
          },
        });
      }
    });

    await load();
  }

  NS.labels = { render, openLabelModal };
})(typeof window !== "undefined" ? window : globalThis);
