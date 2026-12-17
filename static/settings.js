// Settings: database location, scheduler options and custom card styles per tag.
import { api, applyTagStyles, el, loadTagStyles, qaBox, setCounters, toast } from "./util.js";

const SCHED = [
  ["day_starts_at", "New day starts at", "hour", "Hour (0–23) when a new day starts."],
  ["non_memorised_cards_in_hand", "Non-memorised cards in hand", "number",
    "How many cards that are not memorised yet are studied at the same time."],
  ["randomise_new_cards", "Randomise new cards", "bool", "Pick unseen cards at random, not in order of adding."],
  ["randomise_scheduled_cards", "Randomise scheduled cards", "bool",
    "Review due cards in random order, not shortest interval first."],
  ["max_scheduled_interval_days", "Maximum interval (days)", "optional",
    "Never schedule a card further ahead than this. Empty: no limit."],
];

export function mountSettings(view) {
  setCounters(null);
  const root = el("div", { class: "settings" });
  view.append(root);
  let saved = null;        // last saved tag styles, restored when leaving without saving
  let alive = true;

  api("/api/settings").then((s) => { if (alive) draw(s); })
    .catch((e) => root.replaceChildren(el("p", { class: "placeholder" }, e.message)));

  function draw(s) {
    saved = s.tag_styles;
    root.replaceChildren(
      el("h2", {}, "Settings"),
      databaseSection(s.paths),
      schedulerSection(s.scheduler),
      tagStylesSection(s.tag_styles));
  }

  async function post(body) {
    const r = await fetch("/api/settings", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await r.json().catch(() => ({ error: r.statusText }));
    if (!r.ok) throw new Error(data.error || r.statusText);
    return data;
  }

  // Database.
  function databaseSection(p) {
    const row = (label, path, hint) => el("div", { class: "path-row" },
      el("span", { class: "path-label" }, label),
      el("code", { class: "path" }, path || "–"),
      path ? el("button", { class: "small", onclick: () => copy(path) }, "Copy") : el("span"),
      hint ? el("span", { class: "path-hint" }, hint) : null);
    return el("section", { class: "panel" },
      el("h3", {}, "Database"),
      row("Database", p.database, "The app works on this copy."),
      row("Media", p.media),
      row("Copied from", p.source_db,
        "Used only when the database above does not exist: delete it to make a new copy."),
      row("Settings file", p.settings_file));
  }

  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const t = el("textarea", { style: "position:fixed;opacity:0" }, text);
      document.body.append(t); t.select(); document.execCommand("copy"); t.remove();
    }
    toast("Copied: " + text);
  }

  // Scheduler.
  function schedulerSection(values) {
    const inputs = {};
    const saveBtn = el("button", { class: "primary", disabled: true }, "Save");
    const dirty = () => (saveBtn.disabled = false);
    const rows = SCHED.map(([key, label, kind, hint]) => {
      let input;
      if (kind === "bool") {
        input = el("input", { type: "checkbox", checked: !!values[key], onchange: dirty });
      } else {
        input = el("input", { type: "number", min: kind === "hour" ? 0 : 1, max: kind === "hour" ? 23 : null,
          value: values[key] ?? "", placeholder: kind === "optional" ? "No limit" : null, oninput: dirty });
      }
      inputs[key] = [input, kind];
      return el("label", { class: "setting" }, el("span", {}, label), input,
        el("small", {}, hint));
    });
    saveBtn.onclick = async () => {
      const body = {};
      for (const [key, [input, kind]] of Object.entries(inputs)) {
        if (kind === "bool") body[key] = input.checked;
        else if (kind === "optional" && input.value.trim() === "") body[key] = null;
        else body[key] = Number(input.value);
      }
      try {
        await post({ scheduler: body });
        saveBtn.disabled = true;
        toast("Saved. The review queue was rebuilt.");
      } catch (e) { toast(e.message); }
    };
    return el("section", { class: "panel" }, el("h3", {}, "Scheduling"), ...rows,
      el("div", { class: "panel-buttons" }, saveBtn));
  }

  // Tag styles.
  function tagStylesSection(styles) {
    const list = el("div", { class: "tag-styles" });
    const saveBtn = el("button", { class: "primary", disabled: true }, "Save styles");
    const datalist = el("datalist", { id: "style-tags" });
    api("/api/tags").then((tags) =>
      datalist.replaceChildren(...tags.map((t) => el("option", { value: t.name }))));
    const entries = [];

    const current = () => Object.fromEntries(entries
      .map((e) => [e.tag.value.trim(), e.css.value]).filter(([t, c]) => t && c.trim()));
    const changed = () => {
      saveBtn.disabled = false;
      applyTagStyles(current());          // live: the app uses the draft until left
      entries.forEach((e) => e.refresh());
    };

    function addEntry(tag = "", css = "") {
      const entry = {};
      entry.tag = el("input", { type: "text", value: tag, list: "style-tags",
        placeholder: "Tag, e.g. 日本語 or lang::ja", oninput: () => { entry.sample = null; changed(); } });
      entry.css = el("textarea", { class: "css", rows: 4, spellcheck: "false",
        placeholder: "font-family: \"Yu Mincho\", serif;\nfont-size: 2em;\n.fk-b { color: gray; }",
        oninput: changed }, css);
      const sampleBox = el("div", { class: "style-sample" });
      entry.sample = null;
      entry.refresh = async (another = false) => {
        const name = entry.tag.value.trim();
        if (!name) { sampleBox.replaceChildren(); return; }
        if (!entry.sample || another) {
          const first = await api(`/api/cards?tag=${encodeURIComponent(name)}&limit=1`);
          if (!first.total) {
            entry.sample = { none: true };
          } else {
            const offset = another ? Math.floor(Math.random() * first.total) : 0;
            const pick = offset ? await api(`/api/cards?tag=${encodeURIComponent(name)}&limit=1&offset=${offset}`)
              : first;
            entry.sample = await api(`/api/cards/${pick.cards[0].id}`);
          }
        }
        if (name !== entry.tag.value.trim()) return;      // typed on meanwhile
        const c = entry.sample;
        sampleBox.replaceChildren(...(c.none
          ? [el("small", {}, "No card has exactly this tag.")]
          : [el("div", { class: "sample-head" }, el("small", {}, "Sample card"),
              el("button", { class: "link", onclick: () => entry.refresh(true) }, "Another")),
            qaBox("question", c.question, c.tag_names), qaBox("answer", c.answer, c.tag_names)]));
      };
      const box = el("div", { class: "tag-style" },
        el("div", { class: "tag-style-edit" },
          el("div", { class: "tag-style-head" }, entry.tag,
            el("button", { class: "link danger", title: "Remove this style", onclick: () => {
              entries.splice(entries.indexOf(entry), 1); box.remove(); changed();
            } }, "Remove")),
          entry.css),
        sampleBox);
      entries.push(entry);
      list.append(box);
      entry.refresh();
      return entry;
    }

    for (const [tag, css] of Object.entries(styles)) addEntry(tag, css);
    saveBtn.onclick = async () => {
      try {
        const s = await post({ tag_styles: current() });
        saved = s.tag_styles;
        applyTagStyles(saved);
        saveBtn.disabled = true;
        toast("Styles saved.");
      } catch (e) { toast(e.message); }
    };
    return el("section", { class: "panel" },
      el("h3", {}, "Card styles per tag"),
      el("p", { class: "help" },
        "CSS for the text of cards with a tag. A style also applies to the subtags (",
        el("code", {}, "lang"), " styles ", el("code", {}, "lang::ja"),
        "); a card with several styled tags gets all of them. Plain declarations style the whole card; ",
        "nested rules style the fields: ", el("code", {}, ".fk-f"), " front, ", el("code", {}, ".fk-b"),
        " back, ", el("code", {}, ".fk-p_1"), " pronunciation, ", el("code", {}, ".fk-m_1"),
        " meaning, ", el("code", {}, ".fk-n"), " notes."),
      list, datalist,
      el("div", { class: "panel-buttons" },
        el("button", { onclick: () => addEntry().tag.focus() }, "+ Add style"),
        el("span", { class: "spacer" }), saveBtn));
  }

  return () => {
    alive = false;
    if (saved) applyTagStyles(saved); else loadTagStyles();   // drop unsaved drafts
  };
}
