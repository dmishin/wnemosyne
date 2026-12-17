// Statistics: KPI tiles, day series (schedule, reviews, added, learned, retention) and card
// distributions (grades, easiness). Hand-written SVG column charts with hover tooltips and a
// table view per chart.
import { api, el, setCounters } from "./util.js";

const SVG = "http://www.w3.org/2000/svg";
const RANGES = [7, 30, 90, 180, 365];
const H = 180, PAD = { top: 12, right: 8, bottom: 22, left: 40 };
let days = 30, cards = "all";

export function mountStats(view) {
  let alive = true;
  const root = el("div", { class: "stats" });
  view.append(root);
  const tip = el("div", { class: "chart-tip", hidden: true });
  document.body.append(tip);

  async function load() {
    try {
      const [data, tags] = await Promise.all([
        api(`/api/stats?days=${days}&cards=${encodeURIComponent(cards)}`),
        api("/api/tags"),
      ]);
      if (alive) render(root, tip, data, tags, load);
    } catch (e) {
      if (alive) root.replaceChildren(el("p", { class: "placeholder" }, String(e.message || e)));
    }
  }
  setCounters(null);
  root.append(el("p", { class: "placeholder" }, "Loading…"));
  load();
  const onResize = () => load();
  let t;
  const resize = () => { clearTimeout(t); t = setTimeout(onResize, 200); };
  window.addEventListener("resize", resize);
  return () => { alive = false; tip.remove(); window.removeEventListener("resize", resize); };
}

function render(root, tip, d, tags, reload) {
  const s = d.summary;
  setCounters({ scheduled: s.scheduled, non_memorised: s.non_memorised, active: s.active });
  const today = new Date(d.today_start * 1000);
  const dayLabel = (offset) => {          // offset in days from today
    const x = new Date(today); x.setDate(x.getDate() + offset);
    return x.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  };
  const past = (arr) => arr.map((v, i) => ({ label: dayLabel(i - days), value: v }));

  const rangeSel = el("select", { "aria-label": "Range",
    onchange: (e) => { days = +e.target.value; reload(); } },
    RANGES.map((n) => el("option", { value: n, selected: n === days }, `Last ${n} days`)));
  const cardSel = el("select", { "aria-label": "Cards",
    onchange: (e) => { cards = e.target.value; reload(); } },
    el("option", { value: "all", selected: cards === "all" }, "All cards"),
    el("option", { value: "active", selected: cards === "active" }, "Active cards"),
    tags.map((t) => el("option", { value: "tag:" + t.name, selected: cards === "tag:" + t.name },
      `Tag: ${t.name}`)));

  const tiles = el("div", { class: "tiles" },
    tile("Scheduled today", s.scheduled),
    tile("Not memorised", s.non_memorised),
    tile("Active", s.active, `of ${fmt(s.total)}`),
    tile("Reviews today", s.reviews_today),
    tile("Retention", s.retention == null ? "–" : s.retention + "%", `last ${days} days`));

  // Schedule: past days in gray (context), next days in the series colour.
  const sched = past(d.scheduled_past).map((p) => ({ ...p, muted: true }))
    .concat(d.scheduled_future.map((v, i) => ({ label: dayLabel(i + 1), value: v })));
  const grid = el("div", { class: "charts" });
  const charts = [
    chart("Schedule", `Cards due per day, last ${days} and next ${days} days`, sched, tip,
      { divider: days + 1, note: "Gray: as recorded on past days" }),
    chart("Reviews", "Repetitions per day", past(d.reviews), tip),
    chart("Retention", "Scheduled reviews graded 2 or more, %", past(d.retention), tip,
      { max: 100, unit: "%" }),
    chart("Cards learned", "First successful grade per day", past(d.learned), tip),
    chart("Cards added", "New cards per day", past(d.added), tip),
  ];
  grid.append(...charts);

  const gradeLabels = ["Not seen", "0", "1", "2", "3", "4", "5"];
  const dist = el("div", { class: "charts" },
    chart("Grades", "Cards by last grade", d.grades.map((v, i) => ({ label: gradeLabels[i], value: v })),
      tip, { allLabels: true }),
    chart("Easiness", "Seen cards by easiness",
      d.easiness.map((v, i) => ({ label: d.easiness_bins[i].toFixed(1), value: v })), tip,
      { labelEvery: 4 }));

  root.replaceChildren(
    tiles,
    el("div", { class: "stats-head" }, el("h2", {}, "Over time"), rangeSel),
    grid,
    el("div", { class: "stats-head" }, el("h2", {}, "Cards"), cardSel),
    dist);
}

function tile(label, value, sub) {
  return el("div", { class: "tile" }, el("div", { class: "tile-label" }, label),
    el("div", { class: "tile-value" }, typeof value === "number" ? fmt(value) : value),
    sub ? el("div", { class: "tile-sub" }, sub) : null);
}

const fmt = (v) => (v == null ? "–" : Number(v).toLocaleString());

// Axis scale: a whole-number tick step of 1, 2 or 5 × 10^k, about four ticks.
function niceScale(v) {
  if (v <= 0) return { max: 4, step: 1 };
  const raw = v / 4, p = 10 ** Math.floor(Math.log10(raw));
  let step = [1, 2, 5, 10].map((m) => m * p).find((x) => x >= raw);
  step = Math.max(1, step);
  return { max: step * Math.ceil(v / step), step };
}

function svg(tag, attrs = {}) {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
}

// A column chart. points: [{label, value, muted}]; value null = no bar.
function chart(title, subtitle, points, tip, opt = {}) {
  const box = el("section", { class: "chart" },
    el("h3", {}, title), el("div", { class: "chart-sub" }, subtitle));
  const holder = el("div", { class: "chart-plot" });
  box.append(holder);
  if (opt.note) box.append(el("div", { class: "chart-sub" }, opt.note));
  box.append(table(points, opt.unit));
  // Width is known only once attached; draw on the next frame.
  requestAnimationFrame(() => draw(holder, points, tip, opt));
  return box;
}

function draw(holder, points, tip, opt) {
  const W = Math.max(240, holder.clientWidth);
  const pw = W - PAD.left - PAD.right, ph = H - PAD.top - PAD.bottom;
  const { max, step } = opt.max ? { max: opt.max, step: opt.max / 4 }
    : niceScale(Math.max(0, ...points.map((p) => p.value || 0)));
  const s = svg("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img" });
  const y = (v) => PAD.top + ph - (v / max) * ph;

  for (let v = 0; v <= max; v += step) {
    const yy = Math.round(y(v)) + 0.5;
    s.append(svg("line", { x1: PAD.left, x2: W - PAD.right, y1: yy, y2: yy,
      class: v ? "grid" : "axis" }));
    const t = svg("text", { x: PAD.left - 6, y: yy + 4, "text-anchor": "end", class: "tick" });
    t.textContent = v.toLocaleString();
    s.append(t);
  }

  const n = points.length, slot = pw / n;
  const gap = slot >= 6 ? 2 : 0;
  const bw = Math.min(24, slot - gap);
  const r = Math.min(4, bw / 2);
  // Labels: at most ~every 60px, or as many as fit.
  const every = opt.allLabels ? 1 : opt.labelEvery || Math.max(1, Math.ceil(60 / slot));

  if (opt.divider) {
    const x = Math.round(PAD.left + opt.divider * slot) + 0.5;
    s.append(svg("line", { x1: x, x2: x, y1: PAD.top, y2: PAD.top + ph, class: "divider" }));
    const t = svg("text", { x: x + 4, y: PAD.top + 9, class: "tick" });
    t.textContent = "today →";
    s.append(t);
  }

  points.forEach((p, i) => {
    const cx = PAD.left + slot * i + slot / 2;
    if (p.value) {
      const h = Math.max(1, (Math.min(p.value, max) / max) * ph);
      s.append(svg("path", { d: barPath(cx - bw / 2, PAD.top + ph - h, bw, h, Math.min(r, h)),
        class: p.muted ? "bar muted" : "bar" }));
    }
    if (i % every === 0 && cx + 24 <= W) {
      const t = svg("text", { x: cx, y: H - 6, "text-anchor": "middle", class: "tick" });
      t.textContent = p.label;
      s.append(t);
    }
    // Hit target: the whole column slot.
    const hit = svg("rect", { x: PAD.left + slot * i, y: PAD.top, width: slot, height: ph,
      class: "hit" });
    hit.addEventListener("mouseenter", (e) => showTip(tip, e, p, opt.unit));
    hit.addEventListener("mousemove", (e) => moveTip(tip, e));
    hit.addEventListener("mouseleave", () => (tip.hidden = true));
    s.append(hit);
  });
  holder.replaceChildren(s);
}

// Rounded top corners, square base.
function barPath(x, y, w, h, r) {
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}` +
    `Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

function showTip(tip, e, p, unit = "") {
  const v = el("b"); v.textContent = p.value == null ? "–" : fmt(p.value) + unit;
  const l = el("span"); l.textContent = p.label;
  tip.replaceChildren(v, l);
  tip.hidden = false;
  moveTip(tip, e);
}

function moveTip(tip, e) {
  const w = tip.offsetWidth;
  const x = Math.min(e.clientX + 12, window.innerWidth - w - 8);
  tip.style.left = x + "px";
  tip.style.top = e.clientY - tip.offsetHeight - 10 + "px";
}

function table(points, unit = "") {
  return el("details", { class: "chart-table" }, el("summary", {}, "Table"),
    el("table", {}, el("tbody", {}, points.map((p) =>
      el("tr", {}, el("td", {}, p.label), el("td", {}, p.value == null ? "–" : fmt(p.value) + unit))))));
}
