// Activate cards: card types and tags to include, saved sets.
// Port of Mnemosyne's "Activate cards" dialog (pyqt_ui/activate_cards_dlg.py).
import { api, el, setCounters, toast } from "./util.js";

async function post(path, body) {
  const r = await fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
  });
  const data = await r.json().catch(() => ({ error: `${r.status} ${r.statusText}` }));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

// Tag tree as in libmnemosyne/tag_tree.py: '::' separates levels; a tag that also has
// children becomes an "Untagged" leaf below its own node.
function buildTagTree(tags) {
  const root = { label: "All tags", children: new Map(), tag: null };
  const names = new Set(tags.map((t) => t.name));
  for (const t of tags) {
    if (t.name === "__UNTAGGED__") {
      root.children.set("\u0000untagged", { label: "Untagged", children: new Map(), tag: t });
      continue;
    }
    const isParent = [...names].some((n) => n.startsWith(t.name + "::"));
    const parts = t.name.split("::");
    let node = root;
    parts.forEach((part, i) => {
      if (!node.children.has(part)) node.children.set(part, { label: part, children: new Map(), tag: null });
      node = node.children.get(part);
      if (i === parts.length - 1) {
        if (isParent) node.children.set("\u0000self", { label: "Untagged", children: new Map(), tag: t });
        else node.tag = t;
      }
    });
  }
  return root;
}

function leaves(node) {
  const out = node.tag ? [node.tag] : [];
  for (const c of node.children.values()) out.push(...leaves(c));
  return out;
}

// Alphabetical with numbers in order; "Untagged" entries last (as Mnemosyne).
const sortedChildren = (node) => [...node.children.entries()]
  .sort(([a], [b]) => (a[0] === "\u0000") - (b[0] === "\u0000")
    || a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" }))
  .map(([, v]) => v);

export function mountActivate(view) {
  setCounters(null);
  let st = null;              // server state
  let selectedSet = null;     // saved set _id currently loaded, or null
  let mode = "active";        // "active" | "forbidden"
  let checkedTags = new Set();
  let deactivated = new Set(); // "ct|fv"
  let countTimer;

  const setsBox = el("div", { class: "sets" });
  const typesBox = el("div", { class: "tree" });
  const tagsBox = el("div", { class: "tree" });
  const modeSelect = el("select", {},
    el("option", { value: "active" }, "Activate cards with these tags"),
    el("option", { value: "forbidden" }, "Activate all cards except these tags"));
  const summary = el("span", { class: "summary" });
  const applyBtn = el("button", { class: "primary", onclick: apply }, "Apply");
  view.append(el("div", { class: "activate" },
    el("section", {}, el("h3", {}, "Saved sets"), setsBox,
      el("div", { class: "set-buttons" },
        el("button", { onclick: saveSet }, "Save as set…"))),
    el("section", {}, el("h3", {}, "Card types"), typesBox),
    el("section", {}, el("h3", {}, "Tags"), modeSelect, tagsBox),
    el("footer", {}, summary, el("span", { class: "spacer" }),
      el("button", { onclick: () => load(st) }, "Reset"), applyBtn)));

  modeSelect.addEventListener("change", () => {
    mode = modeSelect.value;
    checkedTags = new Set(mode === "active" ? st.tags.map((t) => t.id) : []);
    userChanged();
  });

  function criterion() {
    const deact = [...deactivated].map((k) => k.split("|"));
    if (mode === "active") return { deactivated: deact, active: [...checkedTags], forbidden: [] };
    return { deactivated: deact, active: st.tags.map((t) => t.id), forbidden: [...checkedTags] };
  }

  function showCriterion(c) {
    deactivated = new Set(c.deactivated.map(([a, b]) => `${a}|${b}`));
    mode = c.forbidden.length ? "forbidden" : "active";
    checkedTags = new Set(mode === "forbidden" ? c.forbidden : c.active);
    modeSelect.value = mode;
  }

  function load(state) {
    st = state;
    const current = st.sets.find((s) => s.is_current);
    selectedSet = current ? current.id : null;
    showCriterion(st.current || { deactivated: [], active: st.tags.map((t) => t.id), forbidden: [] });
    draw();
  }

  function userChanged() {
    selectedSet = null;      // like Mnemosyne: changes are not stored in the loaded set
    draw();
  }

  // Checkbox helpers: a node's state comes from its leaves.
  function checkbox(keys, isOn, setOn) {
    const on = keys.filter(isOn).length;
    const box = el("input", { type: "checkbox" });
    box.checked = keys.length > 0 && on === keys.length;
    box.indeterminate = on > 0 && on < keys.length;
    box.addEventListener("change", () => { keys.forEach((k) => setOn(k, box.checked)); userChanged(); });
    return box;
  }

  function drawTypes() {
    const isOn = (k) => !deactivated.has(k);
    const setOn = (k, on) => (on ? deactivated.delete(k) : deactivated.add(k));
    const all = st.card_types.flatMap((t) => t.views.map((v) => `${t.id}|${v.id}`));
    const total = st.card_types.reduce((n, t) => n + t.views.reduce((m, v) => m + v.count, 0), 0);
    typesBox.replaceChildren(el("ul", {}, el("li", {},
      el("label", {}, checkbox(all, isOn, setOn), `All card types (${total})`),
      el("ul", {}, st.card_types.map((t) => {
        const keys = t.views.map((v) => `${t.id}|${v.id}`);
        const n = t.views.reduce((m, v) => m + v.count, 0);
        return el("li", {},
          el("label", {}, checkbox(keys, isOn, setOn), `${t.name} (${n})`),
          t.views.length > 1 ? el("ul", {}, t.views.map((v) => el("li", {},
            el("label", {}, checkbox([`${t.id}|${v.id}`], isOn, setOn), `${v.name} (${v.count})`))))
            : null);
      })))));
  }

  function drawTags() {
    const isOn = (id) => checkedTags.has(id);
    const setOn = (id, on) => (on ? checkedTags.add(id) : checkedTags.delete(id));
    const node = (n, top = false) => {
      const ids = leaves(n).map((t) => t.id);
      const label = top ? `${n.label} (${st.card_count})` : n.tag ? `${n.label} (${n.tag.count})` : n.label;
      const kids = sortedChildren(n);
      return el("li", {}, el("label", {}, checkbox(ids, isOn, setOn), label),
        kids.length ? el("ul", {}, kids.map((c) => node(c))) : null);
    };
    tagsBox.replaceChildren(el("ul", {}, node(buildTagTree(st.tags), true)));
  }

  function drawSets() {
    if (!st.sets.length) {
      setsBox.replaceChildren(el("p", { class: "muted" },
        "No saved sets yet. Choose card types and tags, then save them as a set to switch quickly later."));
      return;
    }
    setsBox.replaceChildren(el("ul", {}, st.sets.map((s) => el("li", {
      class: [s.id === selectedSet ? "selected" : "", s.is_current ? "current" : ""].join(" ").trim() || null,
      title: "Click to load, double-click to load and apply",
      onclick: () => { selectedSet = s.id; showCriterion(s.data); draw(); },
      ondblclick: () => { selectedSet = s.id; showCriterion(s.data); apply(); },
    }, el("span", { class: "name" }, s.name), s.is_current ? el("small", {}, "active now") : null,
      el("span", { class: "spacer" }),
      el("button", { class: "link", title: "Rename", onclick: (e) => { e.stopPropagation(); renameSet(s); } }, "Rename"),
      el("button", { class: "link", title: "Delete", onclick: (e) => { e.stopPropagation(); deleteSet(s); } }, "Delete"),
    ))));
  }

  function draw() {
    drawSets();
    drawTypes();
    drawTags();
    clearTimeout(countTimer);
    countTimer = setTimeout(updateCount, 150);
  }

  async function updateCount() {
    try {
      const r = await post("/api/activation/count", criterion());
      const set = st.sets.find((s) => s.id === selectedSet);
      summary.textContent = r.empty ? "This set can never contain any cards."
        : `${r.count} of ${st.card_count} cards will be active (now ${st.active_count})` +
          (set ? ` · set “${set.name}”` : "");
      summary.classList.toggle("error", r.empty);
      applyBtn.disabled = r.empty;
    } catch (e) { summary.textContent = e.message; }
  }

  async function apply() {
    const set = st.sets.find((s) => s.id === selectedSet);
    try {
      const state = await post("/api/activation/apply", { data: criterion(), name: set ? set.name : "" });
      load(state);
      toast(`${state.active_count} cards active.`);
      window.dispatchEvent(new CustomEvent("cards-changed", { detail: { activated: true, fromActivatePage: true } }));
    } catch (e) { toast(e.message); }
  }

  async function saveSet() {
    const set = st.sets.find((s) => s.id === selectedSet);
    const name = (prompt("Name of this set:", set ? set.name : "") || "").trim();
    if (!name) return;
    if (st.sets.some((s) => s.name === name) && !confirm(`Update the set “${name}”?`)) return;
    try {
      const data = criterion();
      st = await post("/api/activation/sets", { name, data });
      selectedSet = (st.sets.find((s) => s.name === name) || {}).id ?? null;
      draw();
    } catch (e) { toast(e.message); }
  }

  async function renameSet(s) {
    const name = (prompt("New name:", s.name) || "").trim();
    if (!name || name === s.name) return;
    try { st = await post(`/api/activation/sets/${s.id}`, { name }); draw(); } catch (e) { toast(e.message); }
  }

  async function deleteSet(s) {
    if (!confirm(`Delete the set “${s.name}”? This does not change which cards are active.`)) return;
    try {
      st = await post(`/api/activation/sets/${s.id}/delete`);
      if (selectedSet === s.id) selectedSet = null;
      draw();
    } catch (e) { toast(e.message); }
  }

  const onChanged = (e) => { if (!(e.detail || {}).fromActivatePage) api("/api/activation").then(load); };
  window.addEventListener("cards-changed", onChanged);
  api("/api/activation").then(load).catch((e) => toast(e.message));
  return () => window.removeEventListener("cards-changed", onChanged);
}
