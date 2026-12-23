// Settings: data location (database and media folder; select, move, import), scheduler options, custom card styles per tag and web search
// engines for selected words.
import { api, applySearchEngines, applyTagStyles, el, loadCardSettings, qaBox, setCounters, toast }
  from "./util.js";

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
      dataSection(),
      schedulerSection(s.scheduler),
      tagStylesSection(s.tag_styles),
      searchEnginesSection(s.search_engines));
  }

  const post = (body) => api("/api/settings", body);

  // Data location. Every change reloads the page: all views, counters and cached tag lists
  // follow the database that is open now.
  function dataSection() {
    const box = el("section", { class: "panel" }, el("h3", {}, "Data"));
    const rows = el("div");
    const busy = (on) => box.querySelectorAll("button.act").forEach((b) => (b.disabled = on || b.dataset.off === "1"));
    const run = async (url, extra = {}) => {
      busy(true);
      try {
        let r;
        try {
          r = await api(url, extra);
        } catch (e) {
          if (e.status !== 409 || !e.data?.cards) throw e;
          const n = e.data.cards.toLocaleString();
          if (!confirm(`The current database has ${n} cards. Replace it with ${e.data.path}?\n\n` +
            `The current one is kept as ${e.data.backup}.`)) return;
          r = await api(url, { path: e.data.path, force: true });
        }
        if (!r.cancelled) location.reload();
      } catch (e) { toast(e.message); }
      finally { busy(false); }
    };
    const act = (label, title, url) => el("button", { class: "act", title, onclick: () => run(url) }, label);
    const moveBtn = act("Move to new location…",
      "Move the database and its media folder to another folder, and continue there.", "/api/data/move");
    const row = (label, path, exists) => el("div", { class: "path-row" },
      el("span", { class: "path-label" }, label),
      el("code", { class: "path" }, path),
      el("span", { class: "path-tail" },
        el("span", { class: "badge " + (exists ? "ok" : "missing") }, exists ? "exists" : "not found"),
        el("button", { class: "small", onclick: () => copy(path) }, "Copy")));
    function show(d) {
      rows.replaceChildren(row("Database", d.database, d.database_exists),
        row("Media folder", d.media, d.media_exists));
      moveBtn.dataset.off = d.database_exists ? "0" : "1";
      busy(false);
    }
    box.append(rows,
      el("div", { class: "panel-buttons" },
        act("Select location…",
          "Work on the data in another folder. Nothing is moved; a folder without a database gets a new empty one.",
          "/api/data/select"),
        moveBtn,
        act("Import from Mnemosyne…",
          "Replace the database with a copy of a Mnemosyne database and its media. The current one is kept as .bak.",
          "/api/data/import")),
      el("p", { class: "path-hint" }, "Select location: work on another folder (a new empty database if it has none). " +
        "Move: take the current data there. Import: copy a Mnemosyne database over the current one."));
    api("/api/data").then(show).catch((e) => rows.replaceChildren(el("p", { class: "muted" }, e.message)));
    return box;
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

  // Search engines.
  function searchEnginesSection(engines) {
    const list = el("div", { class: "engines" });
    const saveBtn = el("button", { class: "primary", disabled: true }, "Save engines");
    const changed = () => (saveBtn.disabled = false);
    const datalist = el("datalist", { id: "engine-tags" });
    api("/api/tags").then((tags) => datalist.replaceChildren(...tags
      .filter((t) => t.name !== "__UNTAGGED__").map((t) => el("option", { value: t.name }))));
    let rows = [];

    function addRow(e = { name: "", url: "", tags: [] }) {
      const row = {};
      row.name = el("input", { type: "text", value: e.name, placeholder: "Name", oninput: changed });
      row.url = el("input", { type: "text", value: e.url, spellcheck: "false",
        placeholder: "https://example.com/search?q=%s", oninput: changed });
      row.tags = el("input", { type: "text", value: e.tags.join(", "), list: "engine-tags",
        placeholder: "All tags", title: "Tags, separated by commas; empty: all cards",
        oninput: changed });
      const move = (d) => {
        const i = rows.indexOf(row), j = i + d;
        if (j < 0 || j >= rows.length) return;
        [rows[i], rows[j]] = [rows[j], rows[i]];
        list.replaceChildren(...rows.map((r) => r.box));
        changed();
      };
      row.box = el("div", { class: "engine" }, row.name, row.url, row.tags,
        el("div", { class: "engine-buttons" },
          el("button", { class: "link", title: "Move up", onclick: () => move(-1) }, "↑"),
          el("button", { class: "link", title: "Move down", onclick: () => move(1) }, "↓"),
          el("button", { class: "link danger", title: "Remove this engine", onclick: () => {
            rows.splice(rows.indexOf(row), 1); row.box.remove(); changed();
          } }, "Remove")));
      rows.push(row);
      list.append(row.box);
      return row;
    }

    for (const e of engines) addRow(e);
    saveBtn.onclick = async () => {
      const body = rows
        .map((r) => ({ name: r.name.value.trim(), url: r.url.value.trim(),
                       tags: r.tags.value.split(",").map((t) => t.trim()).filter(Boolean) }))
        .filter((e) => e.name || e.url);
      try {
        const s = await post({ search_engines: body });
        applySearchEngines(s.search_engines);
        saveBtn.disabled = true;
        toast("Search engines saved.");
      } catch (e) { toast(e.message); }
    };
    return el("section", { class: "panel" },
      el("h3", {}, "Search engines"),
      el("p", { class: "help" },
        "Select a word in a card's question or answer to search it with these engines. ",
        el("code", {}, "%s"), " in the URL is replaced by the selected text. Tags limit an engine to ",
        "cards with one of them (", el("code", {}, "lang"), " covers ", el("code", {}, "lang::ja"),
        "); without tags it is offered on every card. The menu lists the engines in this order."),
      list, datalist,
      el("div", { class: "panel-buttons" },
        el("button", { onclick: () => { addRow().name.focus(); changed(); } }, "+ Add engine"),
        el("span", { class: "spacer" }), saveBtn));
  }

  return () => {
    alive = false;
    if (saved) applyTagStyles(saved); else loadCardSettings();   // drop unsaved drafts
  };
}
