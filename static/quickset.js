// Quick activation of a saved set (Ctrl+D, as Mnemosyne's "Activate cards" shortcut).
// ↑/↓ or 1–9 pick a set, Enter or a click applies it, Esc closes.
import { api, el, toast } from "./util.js";

export async function openQuickSets() {
  if (document.querySelector("dialog[open]")) return;
  let st;
  try { st = await api("/api/activation"); } catch (e) { toast(e.message); return; }

  const dlg = el("dialog", { class: "editor quickset" });
  const list = el("ul", { class: "quickset-list", role: "listbox", tabindex: "0" });
  let index = Math.max(0, st.sets.findIndex((s) => s.is_current));
  let busy = false;

  const items = st.sets.map((s, i) => el("li", {
    role: "option", onclick: () => apply(i),
    onmousemove: () => { if (index !== i) { index = i; mark(); } },
  },
  el("kbd", {}, i < 9 ? String(i + 1) : ""),
  el("span", { class: "quickset-name" }, s.name),
  s.is_current ? el("span", { class: "quickset-current" }, "current") : null));
  list.append(...items);

  function mark() {
    items.forEach((li, i) => li.setAttribute("aria-selected", String(i === index)));
    items[index]?.scrollIntoView({ block: "nearest" });
  }

  async function apply(i) {
    const s = st.sets[i];
    if (!s || busy) return;
    busy = true;
    dlg.classList.add("busy");
    try {
      const r = await api("/api/activation/apply", { data: s.data, name: s.name });
      if (r.error) throw new Error(r.error);
      dlg.close();
      toast(`“${s.name}”: ${r.active_count} cards active.`);
      window.dispatchEvent(new CustomEvent("cards-changed", { detail: { activated: true } }));
    } catch (e) {
      toast(e.message);
      busy = false;
      dlg.classList.remove("busy");
    }
  }

  dlg.append(
    el("h2", {}, "Activate a saved set"),
    st.sets.length ? list : el("p", { class: "hint" }, "There are no saved sets yet."),
    el("div", { class: "quickset-foot" },
      el("a", { href: "#/activate", onclick: () => dlg.close() }, "Activate cards…"),
      el("span", { class: "spacer" }),
      el("button", { onclick: () => dlg.close() }, "Close")));

  dlg.addEventListener("keydown", (e) => {
    e.stopPropagation();       // keep page shortcuts out of the dialog
    const n = st.sets.length;
    if (e.key === "ArrowDown" && n) { index = (index + 1) % n; mark(); }
    else if (e.key === "ArrowUp" && n) { index = (index - 1 + n) % n; mark(); }
    else if (e.key === "Enter" && n && !e.target.closest("a, button")) apply(index);
    else if (/^[1-9]$/.test(e.key) && +e.key <= n) apply(+e.key - 1);
    else if ((e.key === "d" || e.key === "D") && (e.ctrlKey || e.metaKey)) dlg.close();
    else return;
    e.preventDefault();
  });
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
  mark();
  if (st.sets.length) list.focus();
}
