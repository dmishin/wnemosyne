// Router.
import { mountReview } from "./review.js";
import { mountCards } from "./cards.js";
import { mountStats } from "./stats.js";
import { mountActivate } from "./activate.js";
import { openEditor } from "./editor.js";
import { openQuickSets } from "./quickset.js";

const routes = { review: mountReview, cards: mountCards, activate: mountActivate, stats: mountStats };
let unmount = null;

function route() {
  const name = (location.hash.match(/^#\/(\w+)/) || [])[1] || "review";
  const mount = routes[name] || mountReview;
  document.querySelectorAll("nav a").forEach((a) =>
    a.classList.toggle("active", a.dataset.route === name));
  if (unmount) unmount();
  const view = document.getElementById("view");
  view.replaceChildren();
  unmount = mount(view) || null;
}

window.addEventListener("hashchange", route);
document.getElementById("add-cards").addEventListener("click", () => openEditor({ mode: "add" }));
document.addEventListener("keydown", (e) => {
  // Ctrl+D: activate a saved set (overrides the browser's bookmark shortcut).
  if ((e.key === "d" || e.key === "D") && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
    e.preventDefault();
    openQuickSets();
    return;
  }
  if (e.key !== "a" || e.ctrlKey || e.altKey || e.metaKey || document.querySelector("dialog[open]")) return;
  if (e.target.closest("input, textarea, select")) return;
  e.preventDefault();
  openEditor({ mode: "add" });
});
route();
