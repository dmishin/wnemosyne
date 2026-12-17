// Shared helpers.
export async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({ error: `${r.status} ${r.statusText}` }));
  if (!r.ok && r.status !== 409) throw new Error(data.error || r.statusText);
  return data;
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
