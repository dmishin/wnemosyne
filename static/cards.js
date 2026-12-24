// Card browser: search, tag filter, sortable table, details pane with edit and delete.
import { api, dueDate, el, qaBox, setCounters } from "./util.js";
import { cardStats } from "./cardstats.js";
import { deleteCard, openEditor } from "./editor.js";

const PAGE = 100;
const COLUMNS = [
  ["question", "Question", "text"], ["answer", "Answer", "text"], ["tags", "Tags", "tags"],
  ["grade", "Grade", "num"], ["next_rep", "Next rep", "date"], ["easiness", "Easiness", "num"],
  ["reps", "Reps", "num"],
];

export function mountCards(view) {
  const st = { q: "", tag: "", sort: "id", desc: false, offset: 0, selected: null };
  const tagSelect = el("select", { title: "Filter by tag" });
  const count = el("span", { class: "count" });
  const search = el("input", { type: "search", placeholder: "Search question, answer, tags…" });
  const tbody = el("tbody");
  const thead = el("thead");
  const cols = el("colgroup", {}, COLUMNS.map(([, , kind]) => el("col", { class: kind })));
  const pager = el("div", { class: "pager" });
  const detail = el("aside", { class: "detail" }, el("div", { class: "placeholder" }, "Select a card"));
  view.append(el("div", { class: "browse" },
    el("section", { class: "list" },
      el("div", { class: "toolbar" }, search, tagSelect, count),
      el("table", { class: "cards" }, cols, thead, tbody), pager),
    detail));
  setCounters(null);

  let timer;
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => { st.q = search.value.trim(); st.offset = 0; load(); }, 250);
  });

  function drawHead() {
    thead.replaceChildren(el("tr", {}, COLUMNS.map(([key, label]) => el("th", {
      class: (st.sort === key ? "sorted" + (st.desc ? " desc" : "") : null),
      onclick: () => {
        if (st.sort === key) st.desc = !st.desc; else { st.sort = key; st.desc = false; }
        st.offset = 0; load();
      },
    }, label))));
  }

  async function loadTags() {
    const tags = await api("/api/tags");
    tagSelect.replaceChildren(el("option", { value: "" }, "All tags"),
      ...tags.map((t) => el("option", { value: t.name }, `${t.name} (${t.count})`)));
  }
  tagSelect.addEventListener("change", () => { st.tag = tagSelect.value; st.offset = 0; load(); });

  async function load() {
    drawHead();
    const p = new URLSearchParams({ q: st.q, tag: st.tag, sort: st.sort, desc: st.desc ? 1 : 0,
                                    offset: st.offset, limit: PAGE });
    const r = await api("/api/cards?" + p);
    count.textContent = `${r.total} cards`;
    tbody.replaceChildren(...r.cards.map((c) => el("tr", {
      class: [c.active ? "" : "inactive", c.id === st.selected ? "selected" : ""].join(" ").trim() || null,
      onclick: (e) => { st.selected = c.id;
        tbody.querySelectorAll("tr.selected").forEach((t) => t.classList.remove("selected"));
        e.currentTarget.classList.add("selected");
        history.replaceState(null, "", `#/cards/${c.id}`); showDetail(c.id); },
    },
      el("td", { title: c.question }, c.question),
      el("td", { title: c.answer }, c.answer),
      el("td", {}, c.tags === "__UNTAGGED__" ? "" : c.tags),
      el("td", { class: "num" }, c.grade < 0 ? "–" : String(c.grade)),
      el("td", { class: "num" }, c.grade >= 2 ? dueDate(c.next_rep) : ""),
      el("td", { class: "num" }, c.grade < 0 ? "" : c.easiness.toFixed(2)),
      el("td", { class: "num" }, String(c.reps)),
    )));
    const pages = Math.max(1, Math.ceil(r.total / PAGE));
    const page = Math.floor(st.offset / PAGE) + 1;
    pager.replaceChildren(
      el("button", { disabled: page <= 1, onclick: () => { st.offset -= PAGE; load(); } }, "‹ Prev"),
      el("span", {}, `Page ${page} of ${pages}`),
      el("button", { disabled: page >= pages, onclick: () => { st.offset += PAGE; load(); } }, "Next ›"));
  }

  async function showDetail(id) {
    const c = await api(`/api/cards/${id}`);
    detail.classList.add("open");
    detail.replaceChildren(
      el("div", { class: "detail-tools" },
        c.edit_type ? el("button", { onclick: () => openEditor({ mode: "edit", cardId: id }) }, "Edit") : null,
        el("button", { class: "danger", onclick: () => deleteCard(id, c.sister_count) }, "Delete"),
        el("span", { class: "spacer" }),
        el("button", { onclick: () => detail.classList.remove("open"), class: "close-detail" }, "Close")),
      el("div", { class: "label" }, "Question"),
      qaBox("question", c.question, c.tag_names),
      el("div", { class: "label" }, "Answer"),
      qaBox("answer", c.answer, c.tag_names),
      ...cardStats(c));
  }

  const onChanged = (e) => {
    loadTags();
    load();
    const d = e.detail || {};
    if (st.selected && (d.deleted || []).includes(st.selected)) {
      st.selected = null;
      detail.replaceChildren(el("div", { class: "placeholder" }, "Select a card"));
    } else if (st.selected) {
      showDetail(st.selected);
    }
  };
  window.addEventListener("cards-changed", onChanged);

  loadTags();
  load();
  const deep = location.hash.match(/^#\/cards\/(\d+)(\/edit)?/);
  if (deep) {
    st.selected = Number(deep[1]);
    showDetail(st.selected);
    if (deep[2]) openEditor({ mode: "edit", cardId: st.selected });
  }
  return () => window.removeEventListener("cards-changed", onChanged);
}
