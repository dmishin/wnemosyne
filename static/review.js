// Review screen: question, show answer, grades 0-5.
import { api, el, isTypingOrDialog, letterKey, qaBox, setCounters, toast } from "./util.js";
import { openCardStats } from "./cardstats.js";
import { deleteCard, openEditor } from "./editor.js";

// Tooltips from libmnemosyne/review_controllers/SM2_controller.py.
const TIPS = {
  acq: [
    "You don't remember this card yet.",
    "Like '0', but it's getting more familiar. Show it less often.",
    "You've memorised this card now, and might remember it tomorrow.",
    "You've memorised this card now, and should remember it tomorrow.",
    "You've memorised this card now, and might remember it in 2 days.",
    "You've memorised this card now, and should remember it in 2 days.",
  ],
  ret: [
    "You've forgotten this card completely.",
    "You've forgotten this card.",
    "Barely correct answer. The interval was way too long.",
    "Correct answer, but with much effort. The interval was probably too long.",
    "Correct answer, with some effort. The interval was probably just right.",
    "Correct answer, but without any difficulties. The interval was probably too short.",
  ],
};

// The pre-selected grade, as in SM2_controller.update_grades_area: 2 while learning, else 4.
const defaultGrade = (card) => (card.grade >= 2 ? 4 : 2);

export function mountReview(view) {
  let data = null;
  let busy = false;

  const root = el("div", { class: "review" });
  view.append(root);

  async function call(path, body) {
    if (busy) return;
    busy = true;
    try {
      data = await api(path, body);
    } catch (e) {
      toast(e.message);
      if (e.status !== 409) return;     // 409: not the current card; the reply is the current state
      data = e.data;
    } finally {
      busy = false;
    }
    for (const m of data.messages || []) toast(m);
    draw();
  }

  const show = () => call("/api/review/show", {});
  const grade = (g) => call("/api/review/grade", { grade: g, card_id: data.card.id });
  const undo = () => call("/api/review/undo", {});
  const undoButton = () => data.can_undo
    ? el("button", { class: "link", title: "Take back the last grade and grade the card again",
        onclick: undo }, "Undo grade ", el("kbd", {}, "Ctrl+Z"))
    : "";

  function draw() {
    setCounters(data.counters);
    const s = data.state;
    if (s === "EMPTY") {
      root.replaceChildren(el("div", { class: "empty" },
        el("h2", {}, "No active cards"),
        el("p", {}, "This database has no active cards to review."), undoButton()));
      return;
    }
    if (s === "SELECT AHEAD") {
      root.replaceChildren(el("div", { class: "empty" },
        el("h2", {}, "No more work for today"),
        el("p", {}, "Come back tomorrow, or learn ahead of schedule. Use learning ahead sparingly."),
        el("button", { class: "primary", onclick: show }, "Learn ahead of schedule"),
        el("p", {}, undoButton())));
      return;
    }
    const c = data.card;
    const answered = s === "SELECT GRADE";
    const tips = c.grade >= 2 ? TIPS.ret : TIPS.acq;
    const def = defaultGrade(c);
    const actions = answered
      ? [0, 1, 2, 3, 4, 5].map((g) => el("button", {
          class: g === def ? "grade default" : "grade", style: `--gc: var(--g${g})`, title: tips[g],
          onclick: () => grade(g),
        }, el("b", {}, String(g)), el("kbd", {}, g === def ? `${g} · Space` : String(g))))
      : [el("button", { class: "primary show", onclick: show }, "Show answer ", el("kbd", {}, "Space"))];
    const tagText = c.tags && c.tags !== "__UNTAGGED__" ? c.tags : "";
    const hint = data.last_interval_days != null
      ? `Previous card returns in ${data.last_interval_days} day(s).` : "";
    const tools = el("div", { class: "card-tools" },
      undoButton(),
      el("button", { class: "link", onclick: () => openEditor({ mode: "edit", cardId: c.id }) },
        "Edit ", el("kbd", {}, "E")),
      el("button", { class: "link", title: "Statistics of this card", onclick: () => openCardStats(c.id) },
        "Stats ", el("kbd", {}, "I")),
      el("button", { class: "link", onclick: () => deleteCard(c.id, c.sister_count) }, "Delete"));
    root.replaceChildren(
      el("div", { class: "card-bar" },
        tagText ? el("span", { class: "card-tags", title: tagText }, tagText) : "",
        data.learning_ahead ? el("span", {}, "learning ahead") : "",
        hint ? el("span", {}, hint) : "",
        tools),
      qaBox("question", c.question, c.tags),
      qaBox("answer", answered ? c.answer : "", c.tags, answered ? "" : "hidden"),
      el("div", { class: "actions" }, actions),
    );
  }

  function onKey(e) {
    if (!data || busy || isTypingOrDialog(e)) return;
    // Undo grade: Ctrl+Z or Backspace.
    const isUndo = (letterKey(e) === "z" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey)
      || (e.key === "Backspace" && !e.ctrlKey && !e.altKey && !e.metaKey);
    if (isUndo) {
      e.preventDefault();
      if (data.can_undo && !e.repeat) undo();
      return;
    }
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const s = data.state;
    if (letterKey(e) === "e" && !e.shiftKey && data.card) {
      e.preventDefault();
      openEditor({ mode: "edit", cardId: data.card.id });
      return;
    }
    if (letterKey(e) === "i" && !e.shiftKey && data.card) {
      e.preventDefault();
      openCardStats(data.card.id);
      return;
    }
    if ((e.key === " " || e.key === "Enter") && (s === "SELECT SHOW" || s === "SELECT AHEAD")) {
      e.preventDefault();
      show();
    } else if ((e.key === " " || e.key === "Enter") && s === "SELECT GRADE") {
      e.preventDefault();
      if (!e.repeat) grade(defaultGrade(data.card));   // a held Space must not grade too
    } else if (s === "SELECT GRADE" && /^[0-5]$/.test(e.key)) {
      e.preventDefault();
      grade(Number(e.key));
    }
  }
  document.addEventListener("keydown", onKey);
  const onChanged = () => api("/api/review").then((d) => { data = d; draw(); }).catch((e) => toast(e.message));
  window.addEventListener("cards-changed", onChanged);

  api("/api/review").then((d) => { data = d; draw(); }).catch((e) => {
    root.replaceChildren(el("div", { class: "empty" }, el("h2", {}, "Cannot open the database"),
      el("p", {}, e.message)));
  });

  return () => {
    document.removeEventListener("keydown", onKey);
    window.removeEventListener("cards-changed", onChanged);
  };
}
