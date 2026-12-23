// Statistics: KPI tiles, the schedule from today on, day series (reviews, retention, cards
// learned and added) and card distributions (grades, easiness). Hand-written SVG charts:
// columns for counts per day, continuous lines for cumulative totals and smoothed retention.
import { api, el, segmented, setCounters } from "./util.js";

const SVG = "http://www.w3.org/2000/svg";
const RANGES = [7, 30, 90, 180, 365];
const H = 180, PAD = { top: 12, right: 10, bottom: 22, left: 44 };
let days = 30, cards = "all";
const modes = JSON.parse(prefs.getItem("wnem-stats-modes") || "{}");

export function mountStats(view) {
  let alive = true;
  const root = el("div", { class: "stats" });
  view.append(root);
  const tip = el("div", { class: "chart-tip", hidden: true });
  document.body.append(tip);
  let last = null;

  async function load() {
    try {
      const tags = withActive(await api("/api/tags"));
      // A tag that left the active set since it was chosen: back to all cards.
      if (tags.some((t) => cards === "tag:" + t.name && !t.hasActive)) cards = "all";
      const data = await api(`/api/stats?days=${days}&cards=${encodeURIComponent(cards)}`);
      last = [data, tags];
      if (alive) render(root, tip, data, tags, load);
    } catch (e) {
      if (alive) root.replaceChildren(el("p", { class: "placeholder" }, String(e.message || e)));
    }
  }
  setCounters(null);
  root.append(el("p", { class: "placeholder" }, "Loading…"));
  load();
  let t;
  const resize = () => {
    clearTimeout(t);
    t = setTimeout(() => { if (last) render(root, tip, ...last, load); }, 150);
  };
  window.addEventListener("resize", resize);
  // Ctrl+D (activation), and adding, editing or deleting a card from any dialog.
  const onChanged = () => load();
  window.addEventListener("cards-changed", onChanged);
  return () => {
    alive = false; tip.remove();
    window.removeEventListener("resize", resize);
    window.removeEventListener("cards-changed", onChanged);
  };
}

// hasActive: the tag or one of its subtags has active cards (the filter covers subtags).
// The others are grayed out in the filter: their schedule would be empty.
function withActive(tags) {
  const live = tags.filter((t) => t.active > 0).map((t) => t.name);
  return tags.map((t) => ({ ...t,
    hasActive: live.some((n) => n === t.name || n.startsWith(t.name + "::")) }));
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
  const cumulative = (arr, base) => {
    let sum = base;
    return arr.map((v, i) => ({ label: dayLabel(i - days), value: (sum += v) }));
  };

  // Mean per day over the range (today included, as it is a day of the range).
  const avg = (arr, unit) => ({ value: arr.reduce((a, b) => a + b, 0) / arr.length, unit });

  const rangeSel = segmented(RANGES.map((n) => [n, `${n} days`]), days,
    (n) => { days = n; reload(); }, "Range");
  const cardSel = el("select", { "aria-label": "Cards",
    title: "Cards of all the charts below. Reviews of deleted cards count only under All cards; tags are the cards' current tags",
    onchange: (e) => { cards = e.target.value; reload(); } },
    el("option", { value: "all", selected: cards === "all" }, "All cards"),
    el("option", { value: "active", selected: cards === "active" }, "Active cards"),
    tags.map((t) => el("option", { value: "tag:" + t.name, selected: cards === "tag:" + t.name,
      disabled: !t.hasActive, title: t.hasActive ? null : "No active cards: not in the current card set" },
      `Tag: ${t.name}`)));

  const tiles = el("div", { class: "tiles" },
    tile("Scheduled today", s.scheduled),
    tile("Not memorised", s.non_memorised),
    tile("Active", s.active, `of ${fmt(s.total)}`),
    tile("Reviews today", s.reviews_today),
    tile("Retention", s.retention == null ? "–" : s.retention + "%", `last ${days} days`));

  const sched = d.scheduled_future.map((v, i) => ({ label: i ? dayLabel(i) : "Today", value: v }));
  const grid = el("div", { class: "charts" },
    chart(tip, "Schedule", [{ subtitle: `Cards due today (overdue included) and on each of the next ${days} days`,
      points: sched, opt: { wide: true } }],
      { ...avg(d.scheduled_future.slice(1), "cards/day"), note: `next ${days} days, today not included` }),
    chart(tip, "Reviews", [{ subtitle: "Repetitions per day", points: past(d.reviews) }],
      avg(d.reviews, "reviews/day")),
    chart(tip, "Retention", [
      { key: "day", label: "Per day", subtitle: "Scheduled reviews graded 2 or more, %",
        points: past(d.retention), opt: { max: 100, unit: "%" } },
      { key: "avg", label: "7-day average", subtitle: "Scheduled reviews graded 2 or more over the last 7 days, %",
        points: past(d.retention_smoothed), opt: { line: true, unit: "%", clamp: [0, 100] } }]),
    chart(tip, "Cards learned", [
      { key: "day", label: "Per day", subtitle: "First successful grade per day", points: past(d.learned) },
      { key: "sum", label: "Cumulative", subtitle: "Cards learned in total",
        points: cumulative(d.learned, d.learned_before), opt: { line: true } }],
      avg(d.learned, "cards/day")),
    chart(tip, "Cards added", [
      { key: "day", label: "Per day", subtitle: "New cards per day", points: past(d.added) },
      { key: "sum", label: "Cumulative", subtitle: "Cards added in total",
        points: cumulative(d.added, d.added_before), opt: { line: true } }],
      avg(d.added, "cards/day")));

  const gradeLabels = ["Not seen", "0", "1", "2", "3", "4", "5"];
  const dist = el("div", { class: "charts" },
    chart(tip, "Grades", [{ subtitle: "Cards by last grade",
      points: d.grades.map((v, i) => ({ label: gradeLabels[i], value: v })), opt: { allLabels: true } }]),
    chart(tip, "Easiness", [{ subtitle: "Seen cards by easiness",
      points: d.easiness.map((v, i) => ({ label: d.easiness_bins[i].toFixed(1), value: v })),
      opt: { labelEvery: 4 } }]));

  root.replaceChildren(
    tiles,
    el("div", { class: "stats-head" }, el("label", { class: "stats-filter" }, "Charts for ", cardSel)),
    el("div", { class: "stats-head" }, el("h2", {}, "Over time"), rangeSel),
    grid,
    el("div", { class: "stats-head" }, el("h2", {}, "Cards")),
    dist);
}

function tile(label, value, sub) {
  return el("div", { class: "tile" }, el("div", { class: "tile-label" }, label),
    el("div", { class: "tile-value" }, typeof value === "number" ? fmt(value) : value),
    sub ? el("div", { class: "tile-sub" }, sub) : null);
}

const fmt = (v) => (v == null ? "–" : Number(v).toLocaleString());

function niceStep(raw, whole = true) {
  const p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * p).find((x) => x >= raw);
  return whole ? Math.max(1, step) : step;
}

// Axis from 0 with a whole-number step of 1, 2 or 5 × 10^k, about four ticks.
function scaleFromZero(v) {
  if (v <= 0) return { min: 0, max: 4, step: 1 };
  const step = niceStep(v / 4);
  return { min: 0, max: step * Math.ceil(v / step), step };
}

// Axis around the data (lines need not start at zero).
function scaleAround(lo, hi, clamp) {
  if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
  const step = niceStep((hi - lo) / 4, false);
  let min = Math.floor(lo / step) * step, max = Math.ceil(hi / step) * step;
  if (clamp) { min = Math.max(clamp[0], min); max = Math.min(clamp[1], max); }
  return { min, max, step };
}

function svg(tag, attrs = {}) {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
}

// A chart card. variants: [{key, label, subtitle, points, opt}]; with more than one, a
// toggle switches between them (remembered per chart).
function chart(tip, title, variants, mean = null) {
  let current = variants.find((v) => v.key === modes[title]) || variants[0];
  const sub = el("div", { class: "chart-sub" });
  const plot = el("div", { class: "chart-plot" });
  const head = el("div", { class: "chart-head" }, el("h3", {}, title),
    mean ? el("span", { class: "chart-avg", title: mean.note || `mean over the last ${days + 1} days` },
      "avg ", el("b", {}, mean.value.toLocaleString(undefined,
        { minimumFractionDigits: 1, maximumFractionDigits: 1 })), " ", mean.unit) : null);
  if (variants.length > 1) {
    head.append(segmented(variants.map((v) => [v.key, v.label]), current.key, (key) => {
      current = variants.find((v) => v.key === key);
      modes[title] = key;
      prefs.setItem("wnem-stats-modes", JSON.stringify(modes));
      show();
    }, title));
  }
  const box = el("section", { class: "chart" + ((current.opt || {}).wide ? " wide" : "") }, head, sub, plot);
  function show() {
    sub.textContent = current.subtitle;
    requestAnimationFrame(() => draw(plot, current.points, tip, current.opt || {}));
  }
  show();
  return box;
}

function draw(holder, points, tip, opt) {
  const W = Math.max(240, holder.clientWidth);
  const pw = W - PAD.left - PAD.right, ph = H - PAD.top - PAD.bottom;
  const values = points.map((p) => p.value).filter((v) => v != null);
  const { min, max, step } = opt.max ? { min: 0, max: opt.max, step: opt.max / 4 }
    : opt.line ? (values.length ? scaleAround(Math.min(...values), Math.max(...values), opt.clamp)
                                : { min: 0, max: 4, step: 1 })
    : scaleFromZero(Math.max(0, ...values));
  const s = svg("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img" });
  const y = (v) => PAD.top + ph - ((v - min) / (max - min)) * ph;

  const digits = step < 1 ? Math.min(2, Math.ceil(-Math.log10(step))) : 0;
  for (let v = min; v <= max + step / 1000; v += step) {
    const yy = Math.round(y(v)) + 0.5;
    s.append(svg("line", { x1: PAD.left, x2: W - PAD.right, y1: yy, y2: yy,
      class: v === min && min === 0 ? "axis" : "grid" }));
    const t = svg("text", { x: PAD.left - 6, y: yy + 4, "text-anchor": "end", class: "tick" });
    t.textContent = v.toLocaleString(undefined, { maximumFractionDigits: digits });
    s.append(t);
  }

  const n = points.length, slot = pw / n;
  const cx = (i) => PAD.left + slot * i + slot / 2;
  // Labels: about every 60px, or as given.
  const every = opt.allLabels ? 1 : opt.labelEvery || Math.max(1, Math.ceil(60 / slot));
  points.forEach((p, i) => {
    if (i % every === 0 && cx(i) + 24 <= W) {
      const t = svg("text", { x: cx(i), y: H - 6, "text-anchor": "middle", class: "tick" });
      t.textContent = p.label;
      s.append(t);
    }
  });

  if (opt.line) drawLine(s, points, cx, y);
  else drawBars(s, points, slot, cx, y, min, max, ph);

  // Hover: the whole column slot is the target; lines get a crosshair and a point.
  const cross = svg("line", { y1: PAD.top, y2: PAD.top + ph, class: "crosshair", visibility: "hidden" });
  const dot = svg("circle", { r: 4, class: "line-dot", visibility: "hidden" });
  if (opt.line) s.append(cross, dot);
  points.forEach((p, i) => {
    const hit = svg("rect", { x: PAD.left + slot * i, y: PAD.top, width: slot, height: ph, class: "hit" });
    hit.addEventListener("mouseenter", (e) => {
      showTip(tip, e, p, opt.unit);
      if (!opt.line) return;
      const x = cx(i);
      cross.setAttribute("x1", x); cross.setAttribute("x2", x);
      cross.setAttribute("visibility", "visible");
      if (p.value != null) {
        dot.setAttribute("cx", x); dot.setAttribute("cy", y(p.value));
        dot.setAttribute("visibility", "visible");
      } else dot.setAttribute("visibility", "hidden");
    });
    hit.addEventListener("mousemove", (e) => moveTip(tip, e));
    hit.addEventListener("mouseleave", () => {
      tip.hidden = true;
      cross.setAttribute("visibility", "hidden");
      dot.setAttribute("visibility", "hidden");
    });
    s.append(hit);
  });
  holder.replaceChildren(s);
}

function drawBars(s, points, slot, cx, y, min, max, ph) {
  const gap = slot >= 6 ? 2 : 0;
  const bw = Math.min(24, slot - gap);
  const r = Math.min(4, bw / 2);
  points.forEach((p, i) => {
    if (!p.value) return;
    const h = Math.max(1, (Math.min(p.value, max) / max) * ph);
    s.append(svg("path", { d: barPath(cx(i) - bw / 2, PAD.top + ph - h, bw, h, Math.min(r, h)),
      class: "bar" }));
  });
}

// A continuous 2px line; days without a value break it (a lone point becomes a dot).
function drawLine(s, points, cx, y) {
  let d = "", run = 0;
  points.forEach((p, i) => {
    if (p.value == null) { run = 0; return; }
    d += `${run ? "L" : "M"}${cx(i).toFixed(1)},${y(p.value).toFixed(1)}`;
    run++;
    const next = points[i + 1];
    if (run === 1 && (!next || next.value == null)) {
      s.append(svg("circle", { cx: cx(i), cy: y(p.value), r: 2.5, class: "line-point" }));
    }
  });
  if (d) s.append(svg("path", { d, class: "line" }));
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
