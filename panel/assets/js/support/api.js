/* Nazar-e-Aalam — Support & Reliability API adapter */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});
  const BASE = "/admin/support";

  function qs(params) {
    const sp = new URLSearchParams();
    Object.entries(params || {}).forEach(([k, v]) => {
      if (v === undefined || v === null || v === "") return;
      if (Array.isArray(v)) {
        if (v.length) sp.set(k, v.join(","));
      } else {
        sp.set(k, String(v));
      }
    });
    const str = sp.toString();
    return str ? `?${str}` : "";
  }

  function reqOpts(opts) {
    const signal =
      opts && opts.signal
        ? opts.signal
        : NS.state && NS.state.abortController
          ? NS.state.abortController.signal
          : undefined;
    return signal ? { signal } : {};
  }

  async function parseResponse(res) {
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const data = await res.json();
        const detail = data?.detail ?? data?.message ?? data;
        if (typeof detail === "string") msg = detail;
        else if (Array.isArray(detail)) {
          msg = detail
            .map((e) => (e && e.msg ? e.msg : JSON.stringify(e)))
            .join(" · ");
        } else if (detail && typeof detail === "object") {
          msg = detail.message || detail.error || JSON.stringify(detail);
        }
      } catch (_) {}
      throw new Error(msg);
    }
    if (res.status === 204) return null;
    const text = await res.text();
    return text ? JSON.parse(text) : null;
  }

  async function uploadFile(path, file, onProgress) {
    const form = new FormData();
    form.append("file", file, file.name || "attachment.png");

    if (
      typeof XMLHttpRequest !== "undefined" &&
      root.api &&
      typeof root.api.ready === "function"
    ) {
      try {
        await root.api.ready();
        const cfg = root.api.config;
        const tokenKey =
          (cfg && cfg.defaults && cfg.defaults.token_key) || "nea_access_token";
        const readTok = () => {
          try {
            return localStorage.getItem(tokenKey);
          } catch (_) {
            return null;
          }
        };

        const sendXhr = (tok) =>
          new Promise((resolve, reject) => {
            const xhr = new XMLHttpRequest();
            const url = (cfg ? cfg.api_base : "") + BASE + path;
            xhr.open("POST", url, true);
            xhr.setRequestHeader("Accept", "application/json");
            if (tok) xhr.setRequestHeader("Authorization", `Bearer ${tok}`);

            if (xhr.upload && typeof onProgress === "function") {
              xhr.upload.onprogress = (ev) => {
                if (!ev.lengthComputable || !ev.total) return;
                const rawPct = Math.round((ev.loaded / ev.total) * 100);
                const doneSending = ev.loaded >= ev.total;
                onProgress({
                  loaded: ev.loaded,
                  total: ev.total,
                  percent: doneSending ? 99 : Math.min(98, rawPct),
                  phase: doneSending ? "processing" : "uploading",
                });
              };
              xhr.upload.onload = () => {
                onProgress({
                  loaded: file.size || 0,
                  total: file.size || 0,
                  percent: 99,
                  phase: "processing",
                });
              };
            }

            xhr.onload = () => {
              let data = null;
              try {
                data = xhr.responseText ? JSON.parse(xhr.responseText) : null;
              } catch (_) {}
              if (xhr.status === 401) {
                resolve({ status: 401, data });
                return;
              }
              if (xhr.status < 200 || xhr.status >= 300) {
                const detail = data?.detail ?? data?.message ?? data;
                let msg = `HTTP ${xhr.status}`;
                if (typeof detail === "string") msg = detail;
                else if (Array.isArray(detail)) {
                  msg = detail
                    .map((e) => (e && e.msg ? e.msg : JSON.stringify(e)))
                    .join(" · ");
                } else if (detail && typeof detail === "object") {
                  msg =
                    detail.message || detail.error || JSON.stringify(detail);
                }
                reject(new Error(msg));
                return;
              }
              if (typeof onProgress === "function") {
                onProgress({
                  loaded: file.size || 0,
                  total: file.size || 0,
                  percent: 100,
                  phase: "done",
                });
              }
              resolve({ status: xhr.status, data });
            };

            xhr.onerror = () =>
              reject(new Error("Network error while uploading image"));
            xhr.onabort = () => reject(new Error("Image upload aborted"));
            xhr.send(form);
          });

        const first = await sendXhr(readTok());
        if (first.status !== 401) {
          return first.data;
        }
      } catch (err) {
        // Re-throw real validation / HTTP / network errors; fall back to fetch only if XHR bootstrap couldn't run
        if (err && !/panel_config/i.test(String(err.message || ""))) {
          throw err;
        }
      }
    }

    const res = await root.api.request(BASE + path, {
      method: "POST",
      body: form,
      headers: {},
    });
    const parsed = await parseResponse(res);
    if (typeof onProgress === "function") {
      onProgress({
        loaded: file.size || 0,
        total: file.size || 0,
        percent: 100,
        phase: "done",
      });
    }
    return parsed;
  }

  async function fetchBlobUrl(path) {
    const res = await root.api.request(path, { method: "GET" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  }

  const META_TTL_MS = 60_000;

  async function fetchPaginated(endpoint, extraParams) {
    const all = [];
    for (let page = 1; page <= 5; page++) {
      const batch = await root.api.get(
        `${BASE}${endpoint}${qs({ ...(extraParams || {}), page })}`,
      );
      if (!Array.isArray(batch) || !batch.length) break;
      all.push(...batch);
      if (batch.length < 100) break;
    }
    return all;
  }

  NS.api = {
    invalidateMeta() {
      if (NS.state && NS.state.metaCache) {
        NS.state.metaCache.labels = null;
        NS.state.metaCache.assignees = null;
        NS.state.metaCache.milestones = null;
        NS.state.metaCache.fetchedAt = 0;
      }
    },

    getStats(opts) {
      return root.api.get(`${BASE}/stats`, reqOpts(opts));
    },
    getGithubOverview(opts) {
      return root.api.get(`${BASE}/overview/github`, reqOpts(opts));
    },

    listIssues(params, opts) {
      return root.api.get(`${BASE}/issues${qs(params)}`, reqOpts(opts));
    },
    createIssue(payload) {
      return root.api.post(`${BASE}/issues`, payload);
    },
    bulkIssues(payload) {
      return root.api.post(`${BASE}/issues/bulk`, payload);
    },
    getIssue(number, opts) {
      return root.api.get(`${BASE}/issues/${number}`, reqOpts(opts));
    },
    editIssue(number, payload) {
      return root.api.patch(`${BASE}/issues/${number}`, payload);
    },
    getTimeline(number, opts) {
      return root.api.get(`${BASE}/issues/${number}/timeline`, reqOpts(opts));
    },
    addComment(number, body) {
      return root.api.post(`${BASE}/issues/${number}/comments`, { body });
    },
    editComment(number, commentId, body) {
      return root.api.patch(`${BASE}/issues/${number}/comments/${commentId}`, {
        body,
      });
    },
    deleteComment(number, commentId) {
      return root.api.del(`${BASE}/issues/${number}/comments/${commentId}`);
    },
    changeIssueState(number, action, payload = {}) {
      return root.api.post(`${BASE}/issues/${number}/${action}`, payload);
    },

    async getAllLabels(force = false) {
      const cache = NS.state.metaCache;
      if (
        !force &&
        cache.labels &&
        Date.now() - cache.fetchedAt < META_TTL_MS
      ) {
        return cache.labels;
      }
      const rows = await fetchPaginated("/labels");
      rows.sort((a, b) => (a.name || "").localeCompare(b.name || ""));
      cache.labels = rows;
      cache.fetchedAt = Date.now();
      return rows;
    },
    createLabel(payload) {
      this.invalidateMeta();
      return root.api.post(`${BASE}/labels`, payload);
    },
    editLabel(name, payload) {
      this.invalidateMeta();
      return root.api.patch(
        `${BASE}/labels/${encodeURIComponent(name)}`,
        payload,
      );
    },
    deleteLabel(name) {
      this.invalidateMeta();
      return root.api.del(`${BASE}/labels/${encodeURIComponent(name)}`);
    },
    initDefaultLabels() {
      this.invalidateMeta();
      return root.api.post(`${BASE}/github/labels`, {});
    },

    async getAllAssignees(force = false) {
      const cache = NS.state.metaCache;
      if (
        !force &&
        cache.assignees &&
        Date.now() - cache.fetchedAt < META_TTL_MS
      ) {
        return cache.assignees;
      }
      const rows = await fetchPaginated("/assignees");
      rows.sort((a, b) => (a.login || "").localeCompare(b.login || ""));
      cache.assignees = rows;
      cache.fetchedAt = Date.now();
      return rows;
    },

    async getAllMilestones(force = false) {
      const cache = NS.state.metaCache;
      if (
        !force &&
        cache.milestones &&
        Date.now() - cache.fetchedAt < META_TTL_MS
      ) {
        return cache.milestones;
      }
      const rows = await fetchPaginated("/milestones", { state: "open" });
      cache.milestones = rows;
      cache.fetchedAt = Date.now();
      return rows;
    },

    uploadIssueAttachment(file, onProgress) {
      return uploadFile("/attachments", file, onProgress);
    },

    listTickets(params, opts) {
      return root.api.get(`${BASE}/tickets${qs(params)}`, reqOpts(opts));
    },
    getTicket(id, opts) {
      return root.api.get(
        `${BASE}/tickets/${encodeURIComponent(id)}`,
        reqOpts(opts),
      );
    },
    changeTicketStatus(id, status) {
      return root.api.patch(`${BASE}/tickets/${encodeURIComponent(id)}`, {
        status,
      });
    },
    replyTicket(id, body) {
      return root.api.post(
        `${BASE}/tickets/${encodeURIComponent(id)}/messages`,
        { body },
      );
    },
    publishTicket(id) {
      return root.api.post(
        `${BASE}/tickets/${encodeURIComponent(id)}/publish`,
        {},
      );
    },
    ticketAttachmentUrl(ticketId, attId) {
      return `${BASE}/tickets/${encodeURIComponent(ticketId)}/attachments/${encodeURIComponent(attId)}`;
    },
    fetchPrivateBlobUrl(path) {
      return fetchBlobUrl(path);
    },

    crashDiagnostics(id, params, opts) {
      return root.api.get(
        `${BASE}/crashes/${encodeURIComponent(id)}/diagnostics${qs(params)}`,
        reqOpts(opts),
      );
    },
    ticketDiagnostics(id, opts) {
      return root.api.get(
        `${BASE}/tickets/${encodeURIComponent(id)}/diagnostics`,
        reqOpts(opts),
      );
    },
    listCrashes(opts) {
      return root.api.get(`${BASE}/crashes`, reqOpts(opts));
    },
    publishCrash(id) {
      return root.api.post(
        `${BASE}/crashes/${encodeURIComponent(id)}/publish`,
        {},
      );
    },

    listNotifications(opts) {
      return root.api.get(`${BASE}/notifications`, reqOpts(opts));
    },
    getUnreadCount() {
      return root.api.get(`${BASE}/notifications/unread-count`);
    },
    markNotificationRead(id) {
      return root.api.post(
        `${BASE}/notifications/${encodeURIComponent(id)}/read`,
        {},
      );
    },
    markAllNotificationsRead() {
      return root.api.post(`${BASE}/notifications/read-all`, {});
    },

    getGithubConfig(opts) {
      return root.api.get(`${BASE}/github`, reqOpts(opts));
    },
    testGithub() {
      return root.api.post(`${BASE}/github/test`, {});
    },
    runDiagnostics() {
      return root.api.post(`${BASE}/github/diagnostics`, {});
    },
    testImageUpload() {
      return root.api.post(`${BASE}/github/test-upload`, {});
    },
  };
})(typeof window !== "undefined" ? window : globalThis);
