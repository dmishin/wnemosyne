// Shared helpers.

/** GET path, or POST body as JSON. Returns the JSON reply. On an HTTP error, throws an
 * Error with the server's message, and the reply as .data and the code as .status. */
export async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({ error: `${r.status} ${r.statusText}` }));
  if (!r.ok) throw Object.assign(new Error(data.error || r.statusText), { status: r.status, data });
  return data;
}

/** True if a key press belongs to a dialog or a text field, not to page shortcuts. */
export function isTypingOrDialog(e) {
  return !!document.querySelector("dialog[open]") || !!e.target.closest?.("input, textarea, select");
}

/** The Latin letter of a key press, lower case, or "". In a non-Latin layout (e.g. Russian)
 * it comes from the physical key, so shortcuts stay on the QWERTY positions. */
export function letterKey(e) {
  if (/^[a-z]$/i.test(e.key)) return e.key.toLowerCase();
  const m = /^Key([A-Z])$/.exec(e.code || "");
  return m && !/^[\x00-\x7f]$/.test(e.key) ? m[1].toLowerCase() : "";
}

export function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "html") e.innerHTML = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null) e.append(c);
  return e;
}

let toastTimer;
export function toast(text) {
  const t = document.getElementById("toast");
  t.textContent = text;
  t.hidden = false;
  t.onclick = () => (t.hidden = true);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 8000);
}

export function setCounters(c) {
  const box = document.getElementById("counters");
  if (!c) { box.textContent = ""; return; }
  box.replaceChildren(
    "Scheduled ", el("b", {}, String(c.scheduled)),
    " · Not memorised ", el("b", {}, String(c.non_memorised)),
    " · Active ", el("b", {}, String(c.active)));
}

// Dates: next_rep is midnight UTC of the due date; show it as that date.
export function dueDate(ts) {
  if (ts == null || ts < 0) return "";
  return new Date(ts * 1000).toISOString().slice(0, 10);
}
export function localDate(ts) {
  if (ts == null || ts < 0) return "";
  const d = new Date(ts * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

// Segmented toggle (radio buttons). options: [[value, label, title?]].
export function segmented(options, value, onChange, label = "") {
  const box = el("div", { class: "seg", role: "radiogroup", "aria-label": label || null });
  const buttons = options.map(([v, text, title]) => el("button", {
    type: "button", role: "radio", title: title || null,
    onclick: () => { set(v); onChange(v); },
  }, text));
  function set(v) {
    value = v;
    options.forEach(([ov], i) => buttons[i].setAttribute("aria-checked", String(ov === v)));
  }
  box.append(...buttons);
  set(value);
  box.setValue = set;
  return box;
}

// Custom card styles per tag (settings.tag_styles). A tag's style also applies to its
// subtags; deeper tags come later in the sheet, so they win over their parents.
let tagStyleClass = new Map();

export function applyTagStyles(styles) {
  const names = Object.keys(styles || {}).sort((a, b) =>
    a.split("::").length - b.split("::").length || a.localeCompare(b));
  tagStyleClass = new Map(names.map((n, i) => [n, `ts-${i}`]));
  let sheet = document.getElementById("tag-styles");
  if (!sheet) {
    sheet = el("style", { id: "tag-styles" });
    document.head.append(sheet);
  }
  // Native CSS nesting: plain declarations style the card text, nested rules
  // (e.g. `.fk-b { color: gray }`) style parts of it.
  sheet.textContent = names.map((n) => `.qa.${tagStyleClass.get(n)} {\n${styles[n]}\n}`).join("\n");
}

// Web search engines for a selected word (settings.search_engines): [{name, url, tags}].
let searchEngines = [];
export function applySearchEngines(list) { searchEngines = list || []; }

/** The engines for a card with these tags: those for all tags, or for one of its tags or
 * their parents (an engine for lang covers lang::ja). */
export function enginesForTags(tags) {
  const names = new Set();
  for (const t of tagList(tags)) {
    const parts = t.split("::");
    for (let i = 1; i <= parts.length; i++) names.add(parts.slice(0, i).join("::"));
  }
  return searchEngines.filter((e) => !e.tags.length || e.tags.some((t) => names.has(t)));
}

/** Tag styles and search engines from the settings. */
export async function loadCardSettings() {
  try {
    const s = await api("/api/settings");
    applyTagStyles(s.tag_styles);
    applySearchEngines(s.search_engines);
  } catch { /* keep going */ }
}

/** Tag names from a list or the "a, b" string of cards.tags. */
export function tagList(tags) {
  if (Array.isArray(tags)) return tags;
  return (tags || "").split(",").map((t) => t.trim()).filter((t) => t && t !== "__UNTAGGED__");
}

/** Style classes for a card with these tags. */
export function tagClasses(tags) {
  const out = new Set();
  for (const t of tagList(tags)) {
    const parts = t.split("::");
    for (let i = 1; i <= parts.length; i++) {
      const c = tagStyleClass.get(parts.slice(0, i).join("::"));
      if (c) out.add(c);
    }
  }
  return [...out].join(" ");
}

/** A question or answer box with the card's tag styles. */
export function qaBox(kind, html, tags, extra = "") {
  return el("div", { class: `qa ${kind} ${tagClasses(tags)} ${extra}`.trim(), html: html || "&nbsp;",
    "data-tags": tagList(tags).join("\n") });
}
