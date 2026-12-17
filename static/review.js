// Review screen: question, show answer, grades 0-5.
import { api, el, setCounters, toast } from "./util.js";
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
      if (data.error) toast(data.error);
      for (const m of data.messages || []) toast(m);
      draw();
    } catch (e) {
      toast(e.message);
    } finally {
      busy = false;
    }
  }

  const show = () => call("/api/review/show", {});
  const grade = (g) => call("/api/review/grade", { grade: g, card_id: data.card.id });

  function draw() {
    setCounters(data.counters);
    const s = data.state;
    if (s === "EMPTY") {
      root.replaceChildren(el("div", { class: "empty" },
        el("h2", {}, "No active cards"),
        el("p", {}, "This database has no active cards to review.")));
      return;
    }
    if (s === "SELECT AHEAD") {
      root.replaceChildren(el("div", { class: "empty" },
        el("h2", {}, "No more work for today"),
        el("p", {}, "Come back tomorrow, or learn ahead of schedule. Use learning ahead sparingly."),
        el("button", { class: "primary", onclick: show }, "Learn ahead of schedule")));
      return;
    }
    const c = data.card;
    const answered = s === "SELECT GRADE";
    const tips = c.grade >= 2 ? TIPS.ret : TIPS.acq;
    const actions = answered
      ? [0, 1, 2, 3, 4, 5].map((g) => el("button", {
          class: "grade", style: `--gc: var(--g${g})`, title: tips[g], onclick: () => grade(g),
        }, el("b", {}, String(g)), el("kbd", {}, String(g))))
      : [el("button", { class: "primary show", onclick: show }, "Show answer ", el("kbd", {}, "Space"))];
    const tagText = c.tags && c.tags !== "__UNTAGGED__" ? c.tags : "";
    const hint = data.last_interval_days != null
      ? `Previous card returns in ${data.last_interval_days} day(s).` : "";
    const tools = el("div", { class: "card-tools" },
      el("button", { class: "link", onclick: () => openEditor({ mode: "edit", cardId: c.id }) },
        "Edit ", el("kbd", {}, "E")),
      el("button", { class: "link", onclick: () => deleteCard(c.id, c.sister_count) }, "Delete"));
    root.replaceChildren(
      el("div", { class: "label" }, "Question", data.learning_ahead ? " · learning ahead" : "", tools),
      el("div", { class: "qa question", html: c.question || "&nbsp;" }),
      el("div", { class: "label" }, "Answer"),
      el("div", { class: "qa answer" + (answered ? "" : " hidden"),
                  html: answered ? (c.answer || "&nbsp;") : "&nbsp;" }),
      el("div", { class: "actions" }, actions),
      el("div", { class: "hint" }, tagText ? `Tags: ${tagText}` : "", tagText && hint ? " · " : "", hint),
    );
  }

  function onKey(e) {
    if (!data || busy || e.ctrlKey || e.altKey || e.metaKey) return;
    if (document.querySelector("dialog[open]")) return;
    if (e.target.closest("input, textarea, select")) return;
    const s = data.state;
    if (e.key === "e" && data.card) {
      e.preventDefault();
      openEditor({ mode: "edit", cardId: data.card.id });
      return;
    }
    if ((e.key === " " || e.key === "Enter") && (s === "SELECT SHOW" || s === "SELECT AHEAD")) {
      e.preventDefault();
      show();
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
