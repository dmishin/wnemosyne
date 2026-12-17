// Router.
import { mountReview } from "./review.js";
import { mountCards } from "./cards.js";
import { mountStats } from "./stats.js";
import { mountActivate } from "./activate.js";
import { mountSettings } from "./settings.js";
import { openEditor } from "./editor.js";
import { openQuickSets } from "./quickset.js";
import { api, el, loadTagStyles, toast } from "./util.js";

// Stop the server, then close the window. Browsers let a page close only a window that a
// script opened or that has a single history entry; otherwise a "closed" screen stays.
async function quit() {
  try { await api("/api/quit", {}); } catch (e) { toast(e.message); return; }
  window.close();
  document.querySelector(".topbar").remove();
  document.getElementById("view").replaceChildren(el("div", { class: "empty" },
    el("h2", {}, "Wnemosyne has quit"),
    el("p", {}, "You can close this tab. Reloading the page starts the app again.")));
}

const routes = { review: mountReview, cards: mountCards, activate: mountActivate, stats: mountStats,
                 settings: mountSettings };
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
document.getElementById("quit").addEventListener("click", quit);
document.addEventListener("keydown", (e) => {
  // Ctrl+D: activate a saved set (overrides the browser's bookmark shortcut).
  if ((e.key === "d" || e.key === "D") && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
    e.preventDefault();
    openQuickSets();
    return;
  }
  if ((e.key === "q" || e.key === "Q") && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
    e.preventDefault();
    if (!document.querySelector("dialog[open]")) quit();
    return;
  }
  if (e.key !== "a" || e.ctrlKey || e.altKey || e.metaKey || document.querySelector("dialog[open]")) return;
  if (e.target.closest("input, textarea, select")) return;
  e.preventDefault();
  openEditor({ mode: "add" });
});
loadTagStyles().then(route);
