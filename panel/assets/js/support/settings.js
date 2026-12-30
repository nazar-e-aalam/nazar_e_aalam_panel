/* Nazar-e-Aalam — Support Integration Settings & Diagnostics */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});

  async function render(host, gen) {
    const ic = NS.ui.ic;
    const esc = NS.esc;
    const canManage = NS.perm("support:integration");
    const canLabels = NS.perm("support:labels");

    if (!canManage && !canLabels) {
      host.innerHTML = NS.ui.emptyState(
        "Integration access restricted",
        "You need the support:integration permission to view or test repository integration settings.",
        "",
        "lock",
      );
      return;
    }

    host.innerHTML = `<div class="sr-card"><div class="sr-skel" style="height:180px"></div></div>`;

    let cfg = null;
    try {
      cfg = canManage ? await NS.api.getGithubConfig() : null;
      if (!NS.isCurrent(gen)) return;
    } catch (err) {
      if (!NS.isCurrent(gen)) return;
      host.innerHTML = NS.ui.errorBanner(
        err.message || "Failed to load settings",
        "retry-settings",
      );
      host
        .querySelector("[data-sr-act='retry-settings']")
        ?.addEventListener("click", () => render(host, gen));
      return;
    }

    const rl = cfg?.rate_limit || {};
    const isConfigured = !!(cfg?.enabled && cfg?.key_configured);
    host.innerHTML =
      `<div class="sr-ov-equal">` +
      `<div class="sr-card" style="display:grid;gap:12px">` +
      `<div class="sr-card-head"><h3>${ic("shield")} GitHub App Integration</h3>` +
      (isConfigured
        ? NS.ui.badge("Configured", "open")
        : NS.ui.badge("Incomplete", "danger")) +
      `</div>` +
      (cfg
        ? `<div class="sr-kv-row"><span class="sr-muted">Repository</span><strong class="sr-mono">${esc(cfg.owner)}/${esc(cfg.repo)}</strong></div>` +
          `<div class="sr-kv-row"><span class="sr-muted">Reporter enabled</span><span>${cfg.enabled ? NS.ui.badge("Enabled", "open") : NS.ui.badge("Disabled", "neutral")}</span></div>` +
          `<div class="sr-kv-row"><span class="sr-muted">App ID</span><strong class="sr-mono">${esc(cfg.app_id || "—")}</strong></div>` +
          `<div class="sr-kv-row"><span class="sr-muted">Installation ID</span><strong class="sr-mono">${esc(cfg.installation_id || "—")}</strong></div>` +
          `<div class="sr-kv-row"><span class="sr-muted">Private key</span><span>${cfg.key_configured ? NS.ui.badge("Loaded (server-side only)", "open") : NS.ui.badge("Missing", "danger")}</span></div>` +
          `<div class="sr-kv-row"><span class="sr-muted">Webhook secret</span><span>${cfg.webhook_configured ? NS.ui.badge("Configured", "open") : NS.ui.badge("Not set", "warn")}</span></div>` +
          `<div class="sr-kv-row"><span class="sr-muted">Attachment uploads</span><span>${cfg.attachment_enabled && cfg.attachment_configured ? NS.ui.badge("Enabled", "open") : NS.ui.badge("Disabled / Missing token", "neutral")}</span></div>` +
          `<div class="sr-kv-row"><span class="sr-muted">Rate limit</span><span class="sr-num">${rl.limit != null ? `${rl.remaining} / ${rl.limit} remaining` : "Measured on next API call"}</span></div>`
        : `<div class="sr-muted">You have label initialization access only.</div>`) +
      `<div style="display:flex;gap:8px;flex-wrap:wrap;padding-top:6px">` +
      (canManage
        ? `<button type="button" class="sr-btn sr-btn-primary" id="sr-set-test">${ic("refresh", "sr-ic-sm")} Test connection</button>` +
          `<button type="button" class="sr-btn" id="sr-set-diag">Run diagnostics</button>`
        : "") +
      (canLabels
        ? `<button type="button" class="sr-btn" id="sr-set-labels">${ic("tag", "sr-ic-sm")} Initialize default labels</button>`
        : "") +
      `</div>` +
      `<div id="sr-set-out"></div>` +
      `</div>` +
      `<div class="sr-card" style="display:grid;gap:12px;align-content:start">` +
      `<div class="sr-card-head"><h3>${ic("image")} Attachments & Security Policy</h3></div>` +
      `<div class="sr-kv-row"><span class="sr-muted">Accepted formats</span><strong>PNG, JPEG, WebP (non-animated)</strong></div>` +
      `<div class="sr-kv-row"><span class="sr-muted">Max file size</span><strong>6 MiB per image</strong></div>` +
      `<div class="sr-kv-row"><span class="sr-muted">Max attachments</span><strong>10 images per issue / ticket</strong></div>` +
      `<div class="sr-kv-row"><span class="sr-muted">EXIF metadata</span><strong>Stripped & re-encoded server-side</strong></div>` +
      `<div class="sr-kv-row"><span class="sr-muted">Private tickets</span><strong>Never auto-posted to GitHub</strong></div>` +
      (canManage
        ? `<div style="padding-top:6px"><button type="button" class="sr-btn" id="sr-set-upload-test">${ic("image", "sr-ic-sm")} Test GitHub image upload</button></div>`
        : "") +
      `<div id="sr-set-upload-out"></div>` +
      `</div>` +
      `</div>`;

    const outEl = host.querySelector("#sr-set-out");
    const upOutEl = host.querySelector("#sr-set-upload-out");

    host.querySelector("#sr-set-test")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await NS.api.testGithub();
        outEl.innerHTML =
          `<div class="sr-code-block"><div class="sr-code-head"><span>Connection OK</span></div>` +
          `<pre><code>${esc(JSON.stringify(res, null, 2))}</code></pre></div>`;
        NS.toast("GitHub connection verified");
      } catch (err) {
        outEl.innerHTML = NS.ui.errorBanner(
          err.message || "Connection test failed",
        );
      } finally {
        btn.disabled = false;
      }
    });

    host.querySelector("#sr-set-diag")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await NS.api.runDiagnostics();
        outEl.innerHTML =
          `<div class="sr-code-block"><div class="sr-code-head"><span>Diagnostics</span></div>` +
          `<pre><code>${esc(JSON.stringify(res, null, 2))}</code></pre></div>`;
      } catch (err) {
        outEl.innerHTML = NS.ui.errorBanner(
          err.message || "Diagnostics failed",
        );
      } finally {
        btn.disabled = false;
      }
    });

    host
      .querySelector("#sr-set-labels")
      ?.addEventListener("click", async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true;
        try {
          const res = await NS.api.initDefaultLabels();
          outEl.innerHTML =
            `<div class="sr-code-block"><div class="sr-code-head"><span>Labels Initialized</span></div>` +
            `<pre><code>${esc(JSON.stringify(res, null, 2))}</code></pre></div>`;
          NS.toast("Repository labels verified");
        } catch (err) {
          outEl.innerHTML = NS.ui.errorBanner(
            err.message || "Label initialization failed",
          );
        } finally {
          btn.disabled = false;
        }
      });

    host.querySelector("#sr-set-upload-test")?.addEventListener("click", () => {
      NS.confirmBox({
        title: "Upload synthetic test image?",
        msg: "This uploads a 64x64 solid orange JPEG to GitHub user-attachments to verify the media pipeline.",
        ok: "Upload test image",
        async onOk() {
          try {
            const res = await NS.api.testImageUpload();
            upOutEl.innerHTML =
              `<div class="sr-badge sr-badge-open">Upload succeeded</div>` +
              `<div style="margin-top:6px"><a href="${esc(res.url)}" target="_blank" rel="noopener noreferrer" class="sr-mono" style="font-size:12px;word-break:break-all">${esc(res.url)}</a></div>`;
            NS.toast("Image upload pipeline verified");
          } catch (err) {
            upOutEl.innerHTML = NS.ui.errorBanner(
              err.message || "Upload test failed",
            );
          }
        },
      });
    });
  }

  NS.settings = { render };
})(typeof window !== "undefined" ? window : globalThis);
