// Add / edit dialog, and delete with confirmation.
// After a change, a "cards-changed" event is sent on window so views can reload.
import { api, el, letterKey, qaBox, segmented, toast } from "./util.js";

// Short names for the type buttons.
const SHORT = { "1": "One way", "2": "Both ways", "3": "Vocabulary" };

let cardTypes = null;
let tagNames = [];
let lastAdded = null;   // _id of the first card of the last fact added in this session

window.addEventListener("cards-changed", (e) => {
  if (e.detail?.deleted?.includes(lastAdded)) lastAdded = null;
});

async function loadMeta() {
  if (!cardTypes) cardTypes = await api("/api/card_types");
  tagNames = (await api("/api/tags")).map((t) => t.name);
}

function changed(detail) {
  window.dispatchEvent(new CustomEvent("cards-changed", { detail }));
}

// Tags input: comma-separated, suggestions for the part after the last comma.
function tagInput(value) {
  const listId = "tag-suggestions";
  const list = el("datalist", { id: listId });
  const input = el("input", { type: "text", value, list: listId, autocomplete: "off",
                              placeholder: "Comma-separated, e.g. japanese, lang::ja" });
  const update = () => {
    const v = input.value;
    const cut = v.lastIndexOf(",");
    const prefix = cut < 0 ? "" : v.slice(0, cut + 1) + " ";
    const part = v.slice(cut + 1).trim().toLowerCase();
    const used = new Set(v.split(",").map((t) => t.trim()));
    list.replaceChildren(...tagNames
      .filter((t) => !used.has(t) && t.toLowerCase().includes(part)).slice(0, 30)
      .map((t) => el("option", { value: prefix + t })));
  };
  input.addEventListener("input", update);
  update();
  return [input, list];
}

/** Open the editor. mode "add", or "edit" with cardId. onClose: called when it closes. */
export async function openEditor({ mode = "add", cardId = null, onClose = null } = {}) {
  await loadMeta();
  let card = null;
  if (mode === "edit") {
    card = await api(`/api/cards/${cardId}`);
    if (!card.edit_type) {
      toast(`Cards of type ${card.card_type_id} cannot be edited here.`);
      onClose?.();
      return;
    }
  }
  const last = JSON.parse(prefs.getItem("wnem-add") || "{}");
  let type = mode === "edit" ? card.edit_type
    : cardTypes.find((t) => t.id === last.type) || cardTypes[0];

  const dlg = el("dialog", { class: "editor" });
  const fieldsBox = el("div", { class: "fields" });
  const [tags, tagList] = tagInput(mode === "edit" ? card.tag_names.join(", ") : (last.tags || ""));
  let initialGrade = -1;
  const grade = segmented(
    [[-1, "Yet to learn", "Learn the new cards as usual"],
     ...[2, 3, 4, 5].map((g) => [g, String(g), `Already known: start with grade ${g}`])],
    initialGrade, (g) => (initialGrade = g), "Initial grade");
  const typeSelect = segmented(
    (mode === "edit" ? [type] : cardTypes).map((t) => [t.id, SHORT[t.id] || t.name, t.name]),
    type.id, (id) => {
      const keep = values();
      type = cardTypes.find((t) => t.id === id);
      drawFields(keep);
      // As in Mnemosyne, the type is remembered when chosen, the tags only when cards are added.
      const stored = JSON.parse(prefs.getItem("wnem-add") || "{}");
      prefs.setItem("wnem-add", JSON.stringify({ ...stored, type: id }));
    }, "Card type");
  if (mode === "edit") typeSelect.classList.add("fixed");
  const message = el("div", { class: "editor-msg" });

  function drawFields(values = {}) {
    fieldsBox.replaceChildren(...type.fields.map((f) => el("label", {},
      el("span", {}, f.label, f.required ? " *" : ""),
      el("textarea", { name: f.key, rows: f.key === "n" ? 2 : 3 }, values[f.key] || ""))));
  }
  function values() {
    const v = {};
    fieldsBox.querySelectorAll("textarea").forEach((t) => (v[t.name] = t.value));
    return v;
  }
  drawFields(mode === "edit" ? card.fields : {});

  async function save(force = false) {
    message.textContent = "";
    const body = { fields: values(), tags: tags.value };
    if (mode === "add") Object.assign(body, { card_type_id: type.id, grade: initialGrade, force });
    let r;
    try {
      r = await api(mode === "add" ? "/api/cards" : `/api/cards/${cardId}`, body);
    } catch (e) {
      if (e.status === 409 && e.data.duplicates) {
        const shown = e.data.duplicates.map((d) => Object.values(d).join(" / ")).join("\n");
        if (confirm(`There is already a card with this data:\n\n${shown}\n\nAdd anyway?`)) save(true);
      } else {
        message.textContent = e.message;
      }
      return;
    }
    if (mode === "add") {
      prefs.setItem("wnem-add", JSON.stringify({ type: type.id, tags: tags.value }));
      toast(r.ids.length === 1 ? "Card added." : `${r.ids.length} cards added.`);
      lastAdded = r.ids[0];
      editLast.disabled = false;
      drawFields();
      tagNames = (await api("/api/tags")).map((t) => t.name);
      fieldsBox.querySelector("textarea").focus();
      changed({ added: r.ids });
    } else {
      dlg.close();
      changed({ edited: r.ids });
    }
  }

  async function preview() {
    let cards;
    try { cards = await api("/api/preview", { card_type_id: type.id, fields: values() }); }
    catch (e) { message.textContent = e.message; return; }
    const tagNames = tags.value.split(",").map((t) => t.trim()).filter(Boolean);
    const pv = el("dialog", { class: "editor preview" },
      el("h2", {}, "Preview"),
      cards.map((c) => el("section", { class: "preview-card" },
        cards.length > 1 ? el("div", { class: "label" }, c.view) : null,
        el("div", { class: "label" }, "Question"),
        qaBox("question", c.question, tagNames),
        el("div", { class: "label" }, "Answer"),
        qaBox("answer", c.answer, tagNames))),
      el("div", { class: "editor-buttons" }, el("span", { class: "spacer" }),
        el("button", { class: "primary", onclick: () => pv.close() }, "Close")));
    pv.addEventListener("keydown", (e) => e.stopPropagation());
    pv.addEventListener("close", () => { pv.remove(); dlg.querySelector("textarea")?.focus(); });
    document.body.append(pv);
    pv.showModal();
  }

  // Add mode: edit the last added card, then come back here with this dialog as it was.
  let hidden = false;
  const editLast = el("button", { title: "Edit the last added card (Ctrl+E)",
                                  onclick: () => editLastAdded() }, "Edit last added");
  editLast.disabled = !lastAdded;
  function editLastAdded() {
    if (!lastAdded) return;
    hidden = true;
    dlg.close();
    openEditor({ mode: "edit", cardId: lastAdded, onClose: () => {
      hidden = false;
      editLast.disabled = !lastAdded;
      dlg.showModal();
      fieldsBox.querySelector("textarea").focus();
    } });
  }

  const buttons = [
    mode === "add" ? editLast : null,
    mode === "edit" ? el("button", { class: "danger", onclick: async () => {
      if (await deleteCard(cardId, card.sister_count)) dlg.close();
    } }, "Delete…") : null,
    el("span", { class: "spacer" }),
    el("button", { onclick: preview, title: "Preview (Ctrl+P)" }, "Preview"),
    el("button", { onclick: () => dlg.close() }, mode === "add" ? "Close" : "Cancel"),
    el("button", { class: "primary", onclick: () => save() },
      mode === "add" ? "Add" : "Save", " ", el("kbd", {}, "Ctrl+Enter")),
  ];
  dlg.append(...[
    el("h2", {}, mode === "add" ? "Add cards" : "Edit card"),
    el("div", { class: "field-row" }, el("span", {}, "Card type"), typeSelect),
    fieldsBox,
    el("label", {}, el("span", {}, mode === "edit" && card.sister_count > 1
      ? `Tags (for all ${card.sister_count} sister cards)` : "Tags"), tags, tagList),
    mode === "add" ? el("div", { class: "field-row" }, el("span", {}, "Initial grade"), grade) : null,
    message,
    el("div", { class: "editor-buttons" }, buttons)].filter(Boolean));
  dlg.addEventListener("keydown", (e) => {
    e.stopPropagation();       // keep review shortcuts out of the dialog
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); }
    if (letterKey(e) === "p" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); preview(); }
    if (mode === "add" && letterKey(e) === "e" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault(); editLastAdded();
    }
  });
  dlg.addEventListener("close", () => {
    if (hidden) return;
    dlg.remove();
    onClose?.();
  });
  document.body.append(dlg);
  dlg.showModal();
  fieldsBox.querySelector("textarea").focus();
}

/** Ask, then delete the card and its sister cards. Returns true if deleted. */
export async function deleteCard(cardId, sisterCount = 1) {
  let q = "Delete this card?";
  if (sisterCount === 2) q = "Delete this card and 1 sister card?";
  else if (sisterCount > 2) q = `Delete this card and ${sisterCount - 1} sister cards?`;
  if (sisterCount > 1) q += " Are you sure you want to do this, and not just deactivate cards?";
  if (!confirm(q)) return false;
  let r;
  try { r = await api(`/api/cards/${cardId}/delete`, {}); } catch (e) { toast(e.message); return false; }
  toast(r.ids.length === 1 ? "Card deleted." : `${r.ids.length} cards deleted.`);
  changed({ deleted: r.ids });
  return true;
}
