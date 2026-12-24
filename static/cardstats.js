// Statistics of one card: the browser's details pane and the review screen's dialog (I), as
// Mnemosyne's "Current card" statistics page, with the repetition history.
import { api, dueDate, el, letterKey, localDate, toast } from "./util.js";

const days = (s) => (s == null ? "" : (s / 86400).toFixed(s % 86400 ? 1 : 0) + " d");
const secs = (s) => `${Math.round(s)} s`;

/** [dl of properties, history table] of a card from GET /api/cards/<id>. */
export function cardStats(c) {
  const prop = (k, v) => [el("dt", {}, k), el("dd", {}, v == null ? "" : String(v))];
  const seen = c.grade >= 0;
  const when = (date, text) => (date && text ? `${date} (${text})` : date);
  return [
    el("dl", { class: "props" },
      prop("Tags", c.tags === "__UNTAGGED__" ? "" : c.tags),
      prop("Active", c.active ? "yes" : "no"),
      prop("Grade", seen ? c.grade : "unseen"),
      prop("Easiness", seen ? c.easiness.toFixed(2) : ""),
      prop("Repetitions", `${c.acq_reps} learning, ${c.ret_reps} review`),
      prop("Lapses", c.lapses),
      prop("Last repetition", seen ? when(localDate(c.last_rep), c.last_rep_text) : ""),
      prop("Next repetition", seen ? when(dueDate(c.next_rep), c.next_rep_text) : ""),
      prop("Thinking time", seen && c.thinking_time
        ? `${secs(c.thinking_time.average)} average, ${secs(c.thinking_time.total)} total` : ""),
      prop("Created", localDate(c.creation_time)),
      prop("Card view", c.fact_view_id)),
    c.history.length ? el("table", { class: "history" },
      el("tr", {}, ["Date", "Grade", "Easiness", "Scheduled", "Actual", "Think"].map((h) => el("th", {}, h))),
      c.history.map((h) => el("tr", {},
        el("td", {}, localDate(h.timestamp)), el("td", {}, String(h.grade)),
        el("td", {}, h.easiness == null ? "" : h.easiness.toFixed(2)),
        el("td", {}, days(h.scheduled_interval)), el("td", {}, days(h.actual_interval)),
        el("td", {}, h.thinking_time == null ? "" : h.thinking_time + " s"))))
      : el("div", { class: "placeholder" }, "No repetitions yet"),
  ];
}

/** A dialog with the statistics of a card; I or Esc closes it. */
export async function openCardStats(cardId) {
  if (document.querySelector("dialog[open]")) return;
  let c;
  try { c = await api(`/api/cards/${cardId}`); } catch (e) { toast(e.message); return; }
  const dlg = el("dialog", { class: "editor card-stats" },
    el("h2", {}, "Card statistics"),
    ...cardStats(c),
    el("div", { class: "panel-buttons" }, el("span", { class: "spacer" }),
      el("button", { class: "primary", onclick: () => dlg.close() }, "Close")));
  dlg.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (letterKey(e) === "i" && !e.ctrlKey && !e.altKey && !e.metaKey) { e.preventDefault(); dlg.close(); }
  });
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}
