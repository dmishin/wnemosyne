// Statistics (Phase E). Placeholder until the stats API exists.
import { el, setCounters } from "./util.js";

export function mountStats(view) {
  setCounters(null);
  view.append(el("div", { class: "empty" }, el("h2", {}, "Statistics"),
    el("p", {}, "Not implemented yet.")));
}
