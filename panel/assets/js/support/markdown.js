/* Nazar-e-Aalam — Full GFM Markdown parser & XSS-safe GitHub HTML renderer */
(function (root) {
  "use strict";

  const NS = (root.NazarSupport = root.NazarSupport || {});

  const GITHUB_ASSET_RE =
    /^https:\/\/(?:github\.com\/user-attachments\/assets\/[0-9a-fA-F-]{36}|(?:private-)?user-images\.githubusercontent\.com\/[^\s"'<>]+)$/;

  const SAFE_VOID_TAGS = new Set(["br", "hr", "img", "wbr", "source"]);
  const SAFE_INLINE_TAGS = new Set([
    "a",
    "abbr",
    "b",
    "bdi",
    "bdo",
    "cite",
    "code",
    "data",
    "del",
    "dfn",
    "em",
    "i",
    "ins",
    "kbd",
    "mark",
    "q",
    "rp",
    "rt",
    "ruby",
    "s",
    "samp",
    "small",
    "span",
    "strong",
    "sub",
    "sup",
    "time",
    "u",
    "var",
  ]);
  const SAFE_BLOCK_TAGS = new Set([
    "blockquote",
    "dd",
    "details",
    "div",
    "dl",
    "dt",
    "figcaption",
    "figure",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "ol",
    "p",
    "picture",
    "pre",
    "summary",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "ul",
  ]);

  const ALERT_META = {
    NOTE: { cls: "is-note", label: "Note" },
    TIP: { cls: "is-tip", label: "Tip" },
    IMPORTANT: { cls: "is-important", label: "Important" },
    WARNING: { cls: "is-warning", label: "Warning" },
    CAUTION: { cls: "is-caution", label: "Caution" },
  };

  function esc(str) {
    return String(str ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
  }

  function unescEntities(str) {
    return String(str ?? "")
      .replace(/&amp;/g, "&")
      .replace(/&lt;/g, "<")
      .replace(/&gt;/g, ">")
      .replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'");
  }

  function safeHref(raw) {
    const val = unescEntities(String(raw || "")).trim();
    if (!val) return null;
    if (/^(https?:|mailto:)/i.test(val)) return val;
    return null;
  }

  function safeImgUrl(raw) {
    const val = unescEntities(String(raw || "")).trim();
    if (!val) return null;
    if (/^https:\/\//i.test(val)) return val;
    return null;
  }

  function isTrustedAssetImage(url) {
    return GITHUB_ASSET_RE.test(String(url || "").trim());
  }

  function parseHtmlAttrs(attrStr) {
    const attrs = {};
    const re =
      /([a-zA-Z_:][-a-zA-Z0-9_.:]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
    let m;
    while ((m = re.exec(attrStr || ""))) {
      const name = m[1].toLowerCase();
      if (name.startsWith("on") || name === "style") continue;
      const val = m[2] ?? m[3] ?? m[4] ?? "";
      attrs[name] = unescEntities(val);
    }
    return attrs;
  }

  function thumbButtonHtml(url, alt, idx) {
    return (
      `<button type="button" class="sr-thumb-btn" data-sr-lightbox-idx="${idx}" ` +
      `title="Open full size (${esc(alt)})" aria-label="View image: ${esc(alt)}">` +
      `<img src="${esc(url)}" alt="${esc(alt)}" loading="lazy" referrerpolicy="no-referrer">` +
      `<span class="sr-thumb-zoom">Zoom</span>` +
      `</button>`
    );
  }

  function renderSafeImageTag(attrs, images) {
    const url = safeImgUrl(attrs.src || "");
    const alt = attrs.alt || "Attachment";
    if (!url) {
      const linkHref = safeHref(attrs.src || "");
      if (linkHref) {
        return `<a href="${esc(linkHref)}" target="_blank" rel="noopener noreferrer">${esc(alt)}</a>`;
      }
      return esc(alt ? `[${alt}]` : "");
    }
    const imgIndex = images.length;
    images.push({ src: url, alt });
    return thumbButtonHtml(url, alt, imgIndex);
  }

  function renderTagHtml(tag, attrs, isClosing, selfClosing, images) {
    if (isClosing) {
      if (SAFE_VOID_TAGS.has(tag)) return "";
      if (tag === "picture" || tag === "source") return "";
      return `</${tag}>`;
    }
    if (tag === "br") return "<br>";
    if (tag === "hr") return "<hr>";
    if (tag === "wbr") return "<wbr>";
    if (tag === "img") return renderSafeImageTag(attrs, images);
    if (tag === "picture" || tag === "source") return "";

    if (tag === "a") {
      const href = safeHref(attrs.href || "");
      if (!href) return "<span>";
      const title = attrs.title ? ` title="${esc(attrs.title)}"` : "";
      return `<a href="${esc(href)}"${title} target="_blank" rel="noopener noreferrer">`;
    }
    if (tag === "details") {
      const openAttr = Object.prototype.hasOwnProperty.call(attrs, "open")
        ? " open"
        : "";
      return `<details class="sr-details"${openAttr}>`;
    }
    if (tag === "th" || tag === "td") {
      const align = /^(left|center|right)$/i.test(attrs.align || "")
        ? ` style="text-align:${attrs.align.toLowerCase()}"`
        : "";
      const cs = /^\d+$/.test(attrs.colspan || "")
        ? ` colspan="${Math.min(20, Math.max(1, Number(attrs.colspan)))}"`
        : "";
      const rs = /^\d+$/.test(attrs.rowspan || "")
        ? ` rowspan="${Math.min(20, Math.max(1, Number(attrs.rowspan)))}"`
        : "";
      return `<${tag}${align}${cs}${rs}>`;
    }
    if (tag === "ol") {
      const start = /^\d+$/.test(attrs.start || "")
        ? ` start="${Number(attrs.start)}"`
        : "";
      const rev = Object.prototype.hasOwnProperty.call(attrs, "reversed")
        ? " reversed"
        : "";
      return `<ol${start}${rev}>`;
    }
    if ((tag === "abbr" || tag === "dfn") && attrs.title) {
      return `<${tag} title="${esc(attrs.title)}">`;
    }
    if (tag === "time" && attrs.datetime) {
      return `<time datetime="${esc(attrs.datetime)}">`;
    }
    if (tag === "blockquote" && attrs.cite) {
      const cite = safeHref(attrs.cite);
      return cite ? `<blockquote cite="${esc(cite)}">` : "<blockquote>";
    }
    return `<${tag}>`;
  }

  function renderCodeBlockHtml(lang, codeText) {
    const cleanLang = (lang || "text").trim() || "text";
    const encoded = encodeURIComponent(codeText);
    return (
      `<div class="sr-code-block">` +
      `<div class="sr-code-head"><span>${esc(cleanLang)}</span>` +
      `<button type="button" class="sr-btn sr-btn-ghost sr-btn-sm" data-sr-copy-code="${esc(encoded)}">Copy</button></div>` +
      `<pre><code>${esc(codeText)}</code></pre></div>`
    );
  }

  // Linear-time inline code span scanner (O(n)). Backtick runs are collected once and each
  // opening run is paired with the next run of the exact same length, per CommonMark.
  function replaceInlineCodeSpans(raw, stash) {
    const s = String(raw || "");
    if (s.indexOf("`") === -1) return s;

    const runs = [];
    for (let i = 0; i < s.length;) {
      if (s.charCodeAt(i) === 96) {
        let j = i + 1;
        while (j < s.length && s.charCodeAt(j) === 96) j++;
        runs.push({ pos: i, len: j - i });
        i = j;
      } else {
        const nt = s.indexOf("`", i);
        if (nt === -1) break;
        i = nt;
      }
    }

    const nextSame = new Array(runs.length).fill(-1);
    const lastByLen = new Map();
    for (let k = runs.length - 1; k >= 0; k--) {
      const L = runs[k].len;
      nextSame[k] = lastByLen.has(L) ? lastByLen.get(L) : -1;
      lastByLen.set(L, k);
    }

    let out = "";
    let cursor = 0;
    let k = 0;
    while (k < runs.length) {
      const m = nextSame[k];
      if (m === -1) {
        k++;
        continue;
      }
      const open = runs[k];
      const close = runs[m];
      out += s.slice(cursor, open.pos);
      let code = s.slice(open.pos + open.len, close.pos).replace(/\n/g, " ");
      if (
        code.length >= 2 &&
        code.startsWith(" ") &&
        code.endsWith(" ") &&
        /[^ ]/.test(code)
      ) {
        code = code.slice(1, -1);
      }
      out += stash(`<code>${esc(code)}</code>`);
      cursor = close.pos + close.len;
      k = m + 1;
    }
    return out + s.slice(cursor);
  }

  function stashInlineMarkdownTokens(rawText, images, opts) {
    const tokens = [];
    const stash = (html) => {
      const idx = tokens.length;
      tokens.push(html);
      return `\u0000T${idx}\u0000`;
    };

    let text = String(rawText || "");

    // Strip HTML comments safely
    text = text.replace(/<!--[\s\S]*?-->/g, "");

    // 1. Protect inline code spans FIRST using O(N) backtick scanner (`a`, ``a``, ```a```)
    text = replaceInlineCodeSpans(text, stash);

    // 2. Protect GFM <https://...> and <mailto:...> autolinks before HTML tag pass
    text = text.replace(/<((?:https?:|mailto:)[^\s<>]+)>/gi, (_, url) => {
      const href = safeHref(url);
      if (!href) return esc(`<${url}>`);
      const label = url.replace(/^mailto:/i, "");
      return stash(
        `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`,
      );
    });

    // 3. Protect backslash-escaped markdown characters before tag/formatting passes
    text = text.replace(/\\([\\`*_{}[\]()#+\-.!|~<>])/g, (_, ch) =>
      stash(esc(ch)),
    );

    // 4. Protect allowlisted safe inline/HTML tags cleanly (strip unsafe attrs/tags)
    const openStack = [];
    text = text.replace(
      /<(\/?)([a-zA-Z][a-zA-Z0-9]*)\b([^<>\n]*)>/g,
      (full, slash, rawTag, rawAttrs) => {
        const tag = rawTag.toLowerCase();
        const isClosing = Boolean(slash);
        if (
          !SAFE_VOID_TAGS.has(tag) &&
          !SAFE_INLINE_TAGS.has(tag) &&
          !SAFE_BLOCK_TAGS.has(tag)
        ) {
          // Leave un-stashed so step 5 escapes it cleanly once into &lt;tag...&gt;
          return full;
        }
        if (tag === "a" && isClosing) {
          const idx = openStack.lastIndexOf("a-fallback");
          const realIdx = openStack.lastIndexOf("a");
          if (idx > realIdx) {
            openStack.splice(idx, 1);
            return stash("</span>");
          }
        }
        if (
          !isClosing &&
          !SAFE_VOID_TAGS.has(tag) &&
          tag !== "picture" &&
          tag !== "source"
        ) {
          const attrs = parseHtmlAttrs(rawAttrs);
          if (tag === "a" && !safeHref(attrs.href || "")) {
            openStack.push("a-fallback");
          } else {
            openStack.push(tag);
          }
        } else if (isClosing && openStack.length) {
          const lastIdx = openStack.lastIndexOf(tag);
          if (lastIdx !== -1) openStack.splice(lastIdx, 1);
        }
        const attrs = isClosing ? {} : parseHtmlAttrs(rawAttrs);
        const selfClosing = /\/\s*$/.test(rawAttrs || "");
        return stash(renderTagHtml(tag, attrs, isClosing, selfClosing, images));
      },
    );

    // 5. Escape any remaining <, >, &, ", ' in plain text
    text = esc(text);

    const refs = (opts && opts.refs) || {};
    const footnotes = (opts && opts.footnotes) || {};
    const footnoteOrder = (opts && opts.footnoteOrder) || [];

    // 6. Markdown images ![alt](url "title")
    text = text.replace(
      /!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)/g,
      (_, alt, url, title) => {
        const cleanUrl = safeImgUrl(url);
        const cleanAlt = unescEntities(alt) || "Screenshot";
        if (cleanUrl) {
          const imgIndex = images.length;
          images.push({ src: cleanUrl, alt: cleanAlt });
          return stash(thumbButtonHtml(cleanUrl, cleanAlt, imgIndex));
        }
        const href = safeHref(url);
        if (!href) return esc(cleanAlt || "[blocked image]");
        const tAttr = title ? ` title="${esc(unescEntities(title))}"` : "";
        return stash(
          `<a href="${esc(href)}"${tAttr} target="_blank" rel="noopener noreferrer">${alt || "Image link"}</a>`,
        );
      },
    );

    // 7. Reference images ![alt][ref] or ![alt][]
    text = text.replace(/!\[([^\]]*)\]\[([^\]]*)\]/g, (full, alt, refId) => {
      const key = unescEntities(refId || alt)
        .trim()
        .toLowerCase();
      const def = refs[key];
      if (!def) return full;
      const cleanUrl = safeImgUrl(def.url);
      const cleanAlt = unescEntities(alt) || def.title || "Screenshot";
      if (cleanUrl) {
        const imgIndex = images.length;
        images.push({ src: cleanUrl, alt: cleanAlt });
        return stash(thumbButtonHtml(cleanUrl, cleanAlt, imgIndex));
      }
      const href = safeHref(def.url);
      return href
        ? stash(
            `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${alt || "Image"}</a>`,
          )
        : full;
    });

    // 8. Footnote references [^id]
    text = text.replace(/\[\^([^\]\s]+)\]/g, (full, rawId) => {
      const key = unescEntities(rawId).trim();
      if (!Object.prototype.hasOwnProperty.call(footnotes, key)) return full;
      let num = footnoteOrder.indexOf(key) + 1;
      if (num === 0) {
        footnoteOrder.push(key);
        num = footnoteOrder.length;
      }
      return stash(
        `<sup class="sr-fn-ref" title="Footnote ${esc(key)}">[${num}]</sup>`,
      );
    });

    // 9. Inline Markdown links [label](url "title")
    text = text.replace(
      /\[([^\]]+)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)/g,
      (_, label, url, title) => {
        const href = safeHref(url);
        if (!href) return label;
        const tAttr = title ? ` title="${esc(unescEntities(title))}"` : "";
        return stash(
          `<a href="${esc(href)}"${tAttr} target="_blank" rel="noopener noreferrer">${label}</a>`,
        );
      },
    );

    // 10. Reference Markdown links [label][ref], [label][], or [ref]
    text = text.replace(/\[([^\]]+)\]\[([^\]]*)\]/g, (full, label, refId) => {
      const key = unescEntities(refId || label)
        .trim()
        .toLowerCase();
      const def = refs[key];
      if (!def) return full;
      const href = safeHref(def.url);
      if (!href) return label;
      const tAttr = def.title ? ` title="${esc(def.title)}"` : "";
      return stash(
        `<a href="${esc(href)}"${tAttr} target="_blank" rel="noopener noreferrer">${label}</a>`,
      );
    });

    // 11. Bare HTTP(S) autolinks
    text = text.replace(
      /(^|[\s(])(https?:\/\/[^\s<)"']+)/gi,
      (m, lead, url) => {
        const clean = url.replace(/[.,;:!?]+$/, "");
        const trail = url.slice(clean.length);
        const href = safeHref(clean);
        if (!href) return m;
        return (
          lead +
          stash(
            `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${clean}</a>`,
          ) +
          trail
        );
      },
    );

    // 12. Bold + Italic, Bold, Strikethrough, Highlight, Italic
    text = text
      .replace(/\*\*\*([^*\n]+)\*\*\*/g, "<strong><em>$1</em></strong>")
      .replace(/___([^_\n]+)___/g, "<strong><em>$1</em></strong>")
      .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
      .replace(/__([^_\n]+)__/g, "<strong>$1</strong>")
      .replace(/~~([^~\n]+)~~/g, "<del>$1</del>")
      .replace(/==([^=\n]+)==/g, "<mark>$1</mark>")
      .replace(/(^|[^\w*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>")
      .replace(/(^|[^\w_])_([^_\n]+)_(?!_)/g, "$1<em>$2</em>");

    // 13. Issue cross-references #123
    if (opts && opts.linkIssueNumbers) {
      text = text.replace(/(^|[\s(])#(\d{1,6})\b/g, (m, pre, num) => {
        return (
          pre +
          stash(
            `<button type="button" class="sr-link-btn" data-sr-act="open-issue" data-num="${num}">#${num}</button>`,
          )
        );
      });
    }

    // Close any unclosed safe inline HTML tags inside this inline run
    let suffix = "";
    while (openStack.length) {
      const t = openStack.pop();
      suffix += t === "a-fallback" ? "</span>" : `</${t}>`;
    }

    // Restore protected tokens (and restore any nested tokens inside attributes/tags)
    for (let pass = 0; pass < 3 && /\u0000T\d+\u0000/.test(text); pass++) {
      text = text.replace(
        /\u0000T(\d+)\u0000/g,
        (_, idx) => tokens[Number(idx)] || "",
      );
    }
    return text + suffix;
  }

  function renderInline(rawText, images, opts) {
    return stashInlineMarkdownTokens(rawText, images, opts);
  }

  function parseTableRow(line) {
    const tokens = [];
    let masked = String(line || "").replace(/\\\|/g, () => {
      tokens.push("|");
      return `\u0001P${tokens.length - 1}\u0001`;
    });
    masked = masked.trim();
    if (masked.startsWith("|")) masked = masked.slice(1);
    if (masked.endsWith("|")) masked = masked.slice(0, -1);
    return masked
      .split("|")
      .map((c) => c.trim().replace(/\u0001P(\d+)\u0001/g, "\\|"));
  }

  function parseTableAligns(line) {
    const cells = parseTableRow(line);
    if (!cells.length) return null;
    const aligns = [];
    for (const c of cells) {
      if (!/^:?-{3,}:?$/.test(c)) return null;
      if (c.startsWith(":") && c.endsWith(":")) aligns.push("center");
      else if (c.endsWith(":")) aligns.push("right");
      else if (c.startsWith(":")) aligns.push("left");
      else aligns.push("");
    }
    return aligns;
  }

  // Linear-time grouping of paragraphs that contain only image thumbnails.
  // (The previous nested-quantifier regex backtracked exponentially with many images.)
  const THUMB_BTN_RE =
    /<button type="button" class="sr-thumb-btn"[\s\S]*?<\/button>/g;
  function groupStandaloneThumbs(html) {
    if (html.indexOf("sr-thumb-btn") === -1) return html;
    const grouped = html.replace(/<p>([\s\S]*?)<\/p>/g, (full, inner) => {
      if (inner.indexOf("sr-thumb-btn") === -1) return full;
      const leftover = inner
        .replace(THUMB_BTN_RE, "")
        .replace(/<br>/g, "")
        .trim();
      if (leftover) return full;
      return `<div class="sr-img-strip">${inner.replace(/<br>/g, "").trim()}</div>`;
    });
    return grouped.replace(/<\/div>\s*<div class="sr-img-strip">/g, "");
  }

  function extractPreprocessDefs(rawLines) {
    const refs = {};
    const footnotes = {};
    const kept = [];
    let inFence = false;
    let fenceChar = "";
    let fenceLen = 0;

    for (let i = 0; i < rawLines.length; i++) {
      const line = rawLines[i];
      const fOpen =
        !inFence &&
        (line.match(/^\s{0,3}(`{3,})[^`]*$/) ||
          line.match(/^\s{0,3}(~{3,}).*$/));
      if (fOpen) {
        inFence = true;
        fenceChar = fOpen[1][0];
        fenceLen = fOpen[1].length;
        kept.push(line);
        continue;
      }
      if (inFence) {
        const fClose = new RegExp(`^\\s{0,3}${fenceChar}{${fenceLen},}\\s*$`);
        if (fClose.test(line)) inFence = false;
        kept.push(line);
        continue;
      }

      // Footnote definition: [^id]: body
      const fnMatch = line.match(/^\[\^([^\]\s]+)\]:\s*(.*)$/);
      if (fnMatch) {
        const fnId = fnMatch[1];
        const buf = [fnMatch[2]];
        while (
          i + 1 < rawLines.length &&
          /^(?: {2,}|\t)\S/.test(rawLines[i + 1])
        ) {
          i++;
          buf.push(rawLines[i].trim());
        }
        footnotes[fnId] = buf.join(" ");
        continue;
      }

      // Link reference definition: [id]: https://... "optional title"
      const refMatch = line.match(
        /^\s{0,3}\[([^\]]+)\]:\s*<?([^\s>]+)>?(?:\s+(?:"([^"]*)"|'([^']*)'|\(([^)]*)\)))?\s*$/,
      );
      if (refMatch && safeHref(refMatch[2])) {
        refs[refMatch[1].trim().toLowerCase()] = {
          url: refMatch[2],
          title: refMatch[3] ?? refMatch[4] ?? refMatch[5] ?? "",
        };
        continue;
      }

      kept.push(line);
    }

    return { lines: kept, refs, footnotes };
  }

  function parseDetailsBlock(lines, startIdx, images, opts) {
    const firstLine = lines[startIdx];
    const openMatch = firstLine.match(/^\s*<details\b([^>]*)>(.*)$/i);
    if (!openMatch) return null;

    const openAttrs = parseHtmlAttrs(openMatch[1] || "");
    const openAttrStr = Object.prototype.hasOwnProperty.call(openAttrs, "open")
      ? " open"
      : "";
    const sameLineRest = openMatch[2] || "";

    // Helper to build final <details> HTML from collected inner text
    const buildDetailsHtml = (rawInner) => {
      let inner = String(rawInner || "");
      let summaryText = "Details";
      const sumMatch = inner.match(
        /^\s*<summary\b[^>]*>([\s\S]*?)<\/summary>/i,
      );
      if (sumMatch) {
        summaryText = sumMatch[1].trim() || "Details";
        inner = inner.slice(sumMatch[0].length);
      }
      const renderedSummary = renderInline(summaryText, images, opts);
      const nested = renderBlocks(inner.trim().split("\n"), images, opts);
      return (
        `<details class="sr-details"${openAttrStr}>` +
        `<summary>${renderedSummary}</summary>` +
        (nested ? `<div class="sr-details-body">${nested}</div>` : "") +
        `</details>`
      );
    };

    // Single-line <details>...</details> (or trailing </details)
    const singleClose = sameLineRest.match(/([\s\S]*?)<\/details\s*>?\s*$/i);
    if (singleClose && !/<details\b/i.test(singleClose[1])) {
      return { html: buildDetailsHtml(singleClose[1]), nextIdx: startIdx + 1 };
    }

    // Multi-line <details> block (supports nested <details> and tolerant closing `</details`)
    const buf = [];
    if (sameLineRest.trim()) buf.push(sameLineRest);
    let depth = 1;
    let i = startIdx + 1;

    while (i < lines.length) {
      const ln = lines[i];
      const opens = (ln.match(/<details\b/gi) || []).length;
      // Match `</details>` or a standalone `</details` at end of line
      const closes = (ln.match(/<\/details(?:\s*>|(?=\s*$))/gi) || []).length;

      if (depth + opens - closes <= 0 && closes > 0) {
        const beforeClose = ln.replace(
          /<\/details(?:\s*>|(?=\s*$))[\s\S]*$/i,
          "",
        );
        if (beforeClose.trim()) buf.push(beforeClose);
        i++;
        break;
      }

      depth += opens - closes;
      buf.push(ln);
      i++;
    }

    return { html: buildDetailsHtml(buf.join("\n")), nextIdx: i };
  }

  function parseHtmlPreBlock(lines, startIdx) {
    const first = lines[startIdx];
    const open = first.match(/^\s*<pre\b[^>]*>(?:<code\b([^>]*)>)?([\s\S]*)$/i);
    if (!open) return null;

    const codeAttrs = open[1] || "";
    const langMatch = codeAttrs.match(/language-([A-Za-z0-9_+-]+)/i);
    const lang = langMatch ? langMatch[1] : "text";
    let rest = open[2] || "";

    const buf = [];
    let i = startIdx;
    const closeRe = /(?:<\/code>\s*)?<\/pre\s*>?/i;

    if (closeRe.test(rest)) {
      buf.push(rest.replace(closeRe, ""));
      i++;
    } else {
      buf.push(rest);
      i++;
      while (i < lines.length) {
        if (closeRe.test(lines[i])) {
          buf.push(lines[i].replace(closeRe, ""));
          i++;
          break;
        }
        buf.push(lines[i]);
        i++;
      }
    }

    const codeText = unescEntities(buf.join("\n").replace(/^\n+|\n+$/g, ""));
    return { html: renderCodeBlockHtml(lang, codeText), nextIdx: i };
  }

  function listLineInfo(line) {
    const ul = line.match(/^(\s*)([-*+])\s+(.*)$/);
    if (ul) {
      return {
        indent: ul[1].replace(/\t/g, "    ").length,
        ordered: false,
        start: 1,
        text: ul[3],
      };
    }
    const ol = line.match(/^(\s*)(\d+)[.)]\s+(.*)$/);
    if (ol) {
      return {
        indent: ol[1].replace(/\t/g, "    ").length,
        ordered: true,
        start: Number(ol[2]) || 1,
        text: ol[3],
      };
    }
    return null;
  }

  function parseListBlock(lines, startIdx, images, opts) {
    function buildLevel(idx, minIndent) {
      const firstInfo = listLineInfo(lines[idx]);
      if (!firstInfo) return { html: "", nextIdx: idx };

      const baseIndent = firstInfo.indent;
      const ordered = firstInfo.ordered;
      const startAttr =
        ordered && firstInfo.start !== 1 ? ` start="${firstInfo.start}"` : "";
      const tag = ordered ? "ol" : "ul";
      const itemsHtml = [];
      let i = idx;

      while (i < lines.length) {
        const info = listLineInfo(lines[i]);
        if (!info) break;
        if (info.indent < baseIndent || info.indent < minIndent) break;
        if (info.indent > baseIndent) {
          // Nested sub-list belonging to previous item
          const sub = buildLevel(i, info.indent);
          if (itemsHtml.length) {
            itemsHtml[itemsHtml.length - 1] = itemsHtml[
              itemsHtml.length - 1
            ].replace(/<\/li>$/, `${sub.html}</li>`);
          } else {
            itemsHtml.push(`<li>${sub.html}</li>`);
          }
          i = sub.nextIdx > i ? sub.nextIdx : i + 1;
          continue;
        }
        if (info.ordered !== ordered) break;

        let itemContent = info.text;
        i++;

        // Collect indented continuation text lines belonging to this item
        while (i < lines.length && lines[i].trim() && !listLineInfo(lines[i])) {
          if (/^\s{2,}/.test(lines[i])) {
            itemContent += " " + lines[i].trim();
            i++;
          } else {
            break;
          }
        }

        const task = !ordered && itemContent.match(/^\[( |x|X)\]\s+(.*)$/);
        let liBody;
        let liCls = "";
        if (task) {
          const checked = task[1].toLowerCase() === "x";
          liCls = ` class="sr-task-item"`;
          liBody = `<input type="checkbox" disabled ${checked ? "checked" : ""}><span>${renderInline(task[2], images, opts)}</span>`;
        } else {
          liBody = renderInline(itemContent, images, opts);
        }

        // Check immediately following indented sub-list
        if (i < lines.length) {
          const nextInfo = listLineInfo(lines[i]);
          if (nextInfo && nextInfo.indent > baseIndent) {
            const sub = buildLevel(i, nextInfo.indent);
            liBody += sub.html;
            i = sub.nextIdx > i ? sub.nextIdx : i + 1;
          }
        }

        itemsHtml.push(`<li${liCls}>${liBody}</li>`);
      }

      return {
        html: `<${tag}${startAttr}>${itemsHtml.join("")}</${tag}>`,
        nextIdx: i,
      };
    }

    return buildLevel(startIdx, 0);
  }

  function parseHtmlContainerBlock(lines, startIdx, images, opts) {
    const first = lines[startIdx];
    const m = first.match(
      /^\s*<(table|ul|ol|blockquote|dl|figure|div|p|h[1-6])\b[^>]*>/i,
    );
    if (!m) return null;
    const tag = m[1].toLowerCase();
    const closeRe = new RegExp(`</${tag}\\s*>`, "i");
    const buf = [first];
    let i = startIdx + 1;
    if (!closeRe.test(first)) {
      while (i < lines.length) {
        buf.push(lines[i]);
        if (closeRe.test(lines[i])) {
          i++;
          break;
        }
        i++;
      }
    }
    const html = renderInline(buf.join("\n"), images, opts);
    return { html, nextIdx: i };
  }

  function renderBlocks(lines, images, opts) {
    const out = [];
    let i = 0;

    while (i < lines.length) {
      const iterStart = i;
      const line = lines[i];

      // Blank line
      if (!line.trim()) {
        i++;
        continue;
      }

      // HTML comment line(s)
      if (/^\s*<!--/.test(line)) {
        while (i < lines.length && !/-->/.test(lines[i])) i++;
        i++;
        continue;
      }

      // Fenced code block (``` or ~~~)
      const fence =
        line.match(/^\s{0,3}(`{3,})([^`\n]*)$/) ||
        line.match(/^\s{0,3}(~{3,})([^\n]*)$/);
      if (fence) {
        const fenceChar = fence[1][0];
        const fenceLen = fence[1].length;
        const rest = fence[2];
        const closeIdx = rest.indexOf(fenceChar.repeat(fenceLen));
        if (closeIdx !== -1) {
          const lang = rest.slice(0, closeIdx).trim().split(/\s+/)[0] || "text";
          const codeText = rest.slice(closeIdx + fenceLen);
          out.push(renderCodeBlockHtml(lang, codeText));
          i++;
          if (i <= iterStart) i = iterStart + 1;
          continue;
        }
        const lang = (rest || "").trim().split(/\s+/)[0] || "text";
        const closeRe = new RegExp(`^\\s{0,3}${fenceChar}{${fenceLen},}\\s*$`);
        const buf = [];
        i++;
        let foundClose = false;
        let lookahead = 0;
        while (i < lines.length && lookahead < 200) {
          if (closeRe.test(lines[i])) {
            foundClose = true;
            break;
          }
          buf.push(lines[i]);
          i++;
          lookahead++;
        }
        if (foundClose) {
          i++; // skip closing fence
        }
        out.push(renderCodeBlockHtml(lang, buf.join("\n")));
        if (i <= iterStart) i = iterStart + 1;
        continue;
      }

      // <details> collapsible block
      if (/^\s*<details\b/i.test(line)) {
        const det = parseDetailsBlock(lines, i, images, opts);
        if (det) {
          out.push(det.html);
          i = det.nextIdx;
          continue;
        }
      }

      // <pre> HTML code block
      if (/^\s*<pre\b/i.test(line)) {
        const pre = parseHtmlPreBlock(lines, i);
        if (pre) {
          out.push(pre.html);
          i = pre.nextIdx;
          continue;
        }
      }

      // HTML <hr>
      if (/^\s*<hr\s*\/?>\s*$/i.test(line)) {
        out.push("<hr>");
        i++;
        continue;
      }

      // Standalone safe HTML block (<table|ul|ol|blockquote|dl|figure|h1..h6>)
      if (/^\s*<(?:table|ul|ol|blockquote|dl|figure|h[1-6])\b/i.test(line)) {
        const blk = parseHtmlContainerBlock(lines, i, images, opts);
        if (blk) {
          out.push(blk.html);
          i = blk.nextIdx;
          continue;
        }
      }

      // ATX Heading (# .. ###### with optional trailing #s)
      const heading = line.match(/^\s{0,3}(#{1,6})\s+(.+?)(?:\s+#+\s*)?$/);
      if (heading) {
        const lvl = heading[1].length;
        out.push(
          `<h${lvl}>${renderInline(heading[2], images, opts)}</h${lvl}>`,
        );
        i++;
        continue;
      }

      // Setext Heading (Title\n=== or Title\n---)
      if (
        i + 1 < lines.length &&
        !/^\s{0,3}(?:>|#|\*|-|\+|\d+[.)])/.test(line) &&
        /^\s{0,3}(?:=+|-+)\s*$/.test(lines[i + 1])
      ) {
        const lvl = /^\s{0,3}=/.test(lines[i + 1]) ? 1 : 2;
        out.push(
          `<h${lvl}>${renderInline(line.trim(), images, opts)}</h${lvl}>`,
        );
        i += 2;
        continue;
      }

      // Horizontal Rule
      if (/^\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$/.test(line)) {
        out.push("<hr>");
        i++;
        continue;
      }

      // GFM Table
      if (
        line.includes("|") &&
        i + 1 < lines.length &&
        lines[i + 1].includes("|")
      ) {
        const aligns = parseTableAligns(lines[i + 1]);
        if (aligns) {
          const headers = parseTableRow(line);
          i += 2;
          const rows = [];
          while (
            i < lines.length &&
            lines[i].includes("|") &&
            lines[i].trim()
          ) {
            rows.push(parseTableRow(lines[i]));
            i++;
          }
          const ths = headers
            .map((h, cIdx) => {
              const al = aligns[cIdx]
                ? ` style="text-align:${aligns[cIdx]}"`
                : "";
              return `<th${al}>${renderInline(h, images, opts)}</th>`;
            })
            .join("");
          const trs = rows
            .map(
              (r) =>
                `<tr>${headers
                  .map((_, cIdx) => {
                    const al = aligns[cIdx]
                      ? ` style="text-align:${aligns[cIdx]}"`
                      : "";
                    return `<td${al}>${renderInline(r[cIdx] || "", images, opts)}</td>`;
                  })
                  .join("")}</tr>`,
            )
            .join("");
          out.push(
            `<table><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table>`,
          );
          continue;
        }
      }

      // Blockquote & GitHub Callout Alerts (> [!NOTE] / > [!TIP] / > [!IMPORTANT] / > [!WARNING] / > [!CAUTION])
      if (/^\s{0,3}>\s?/.test(line)) {
        const qLines = [];
        while (i < lines.length && /^\s{0,3}>\s?/.test(lines[i])) {
          qLines.push(lines[i].replace(/^\s{0,3}>\s?/, ""));
          i++;
        }
        const firstQ = (qLines[0] || "")
          .trim()
          .match(/^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]$/i);
        if (firstQ) {
          const key = firstQ[1].toUpperCase();
          const meta = ALERT_META[key];
          const innerHtml = renderBlocks(qLines.slice(1), images, opts);
          out.push(
            `<div class="sr-alert ${meta.cls}">` +
              `<div class="sr-alert-title">${esc(meta.label)}</div>` +
              `<div class="sr-alert-body">${innerHtml}</div>` +
              `</div>`,
          );
        } else {
          const nestedHtml = renderBlocks(qLines, images, opts);
          out.push(`<blockquote>${nestedHtml}</blockquote>`);
        }
        continue;
      }

      // Nested Unordered / Ordered / Task List
      if (listLineInfo(line)) {
        const listRes = parseListBlock(lines, i, images, opts);
        out.push(listRes.html);
        i = listRes.nextIdx;
        continue;
      }

      // Indented Code Block (4 spaces or tab)
      if (/^(?: {4}|\t)\S/.test(line)) {
        const buf = [];
        while (
          i < lines.length &&
          (/^(?: {4}|\t)/.test(lines[i]) || !lines[i].trim())
        ) {
          if (!lines[i].trim()) {
            // Look ahead to stop trailing blanks
            let j = i + 1;
            while (j < lines.length && !lines[j].trim()) j++;
            if (j >= lines.length || !/^(?: {4}|\t)/.test(lines[j])) break;
          }
          buf.push(lines[i].replace(/^(?: {4}|\t)/, ""));
          i++;
        }
        out.push(renderCodeBlockHtml("text", buf.join("\n")));
        continue;
      }

      // Paragraph (always consume at least the current line so progress is strictly guaranteed)
      const pLines = [lines[i]];
      i++;
      while (
        i < lines.length &&
        lines[i].trim() &&
        !/^\s{0,3}(?:`{3,}[^`]*$|~{3,})/.test(lines[i]) &&
        !/^\s{0,3}#{1,6}\s+/.test(lines[i]) &&
        !/^\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$/.test(
          lines[i],
        ) &&
        !/^\s{0,3}>\s?/.test(lines[i]) &&
        !/^\s*<(?:details|pre|table|ul|ol|blockquote|dl|figure|h[1-6]|hr)\b/i.test(
          lines[i],
        ) &&
        !listLineInfo(lines[i])
      ) {
        pLines.push(lines[i]);
        i++;
      }
      const joined = pLines.map((l) => l.replace(/ {2,}$/, "")).join("\n");
      out.push(
        `<p>${renderInline(joined, images, opts).replace(/\n/g, "<br>")}</p>`,
      );
      if (i <= iterStart) i = iterStart + 1;
    }

    return out.join("\n");
  }

  const MAX_RENDER_CHARS = 150000;

  function renderMarkdown(raw, opts = {}) {
    const images = [];
    if (String(raw ?? "").length > MAX_RENDER_CHARS) {
      return {
        html:
          `<p class="sr-muted">This content is too large to render as Markdown, showing plain text.</p>` +
          `<pre>${esc(String(raw).slice(0, MAX_RENDER_CHARS))}</pre>`,
        images,
      };
    }
    const rawLines = String(raw ?? "")
      .replace(/\r\n?/g, "\n")
      .split("\n");
    const { lines, refs, footnotes } = extractPreprocessDefs(rawLines);
    const footnoteOrder = [];
    const mergedOpts = { ...opts, refs, footnotes, footnoteOrder };

    let html = renderBlocks(lines, images, mergedOpts);

    if (footnoteOrder.length) {
      const fnItems = footnoteOrder
        .map(
          (key) =>
            `<li><span class="sr-mono">[${esc(key)}]</span> ${renderInline(footnotes[key], images, mergedOpts)}</li>`,
        )
        .join("");
      html += `\n<section class="sr-footnotes"><hr><ol>${fnItems}</ol></section>`;
    }

    return {
      html: groupStandaloneThumbs(html),
      images,
    };
  }

  function renderMdHtml(raw, opts) {
    return renderMarkdown(raw, opts).html;
  }

  function collectImages(raw) {
    return renderMarkdown(raw).images;
  }

  NS.markdown = {
    render: renderMarkdown,
    toHtml: renderMdHtml,
    collectImages,
    isTrustedAssetImage,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS.markdown;
  }
})(typeof window !== "undefined" ? window : globalThis);
