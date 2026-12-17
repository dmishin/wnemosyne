// Router.
import { mountReview } from "./review.js";
import { mountCards } from "./cards.js";
import { mountStats } from "./stats.js";
import { mountActivate } from "./activate.js";
import { openEditor } from "./editor.js";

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
  if (e.key !== "a" || e.ctrlKey || e.altKey || e.metaKey || document.querySelector("dialog[open]")) return;
  if (e.target.closest("input, textarea, select")) return;
  e.preventDefault();
  openEditor({ mode: "add" });
});
route();
