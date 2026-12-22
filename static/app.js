// Router.
import { mountReview } from "./review.js";
import { mountCards } from "./cards.js";
import { mountStats } from "./stats.js";
import { mountActivate } from "./activate.js";
import { mountSettings } from "./settings.js";
import { openEditor } from "./editor.js";
import { openQuickSets } from "./quickset.js";
import { api, el, isTypingOrDialog, letterKey, loadCardSettings, toast } from "./util.js";
import { installWordSearch } from "./search.js";

// Stop the server, then close the window. Browsers let a page close only a window that a
// script opened or that has a single history entry; otherwise a "closed" screen stays.
async function quit() {
  if (window.pywebview?.api) { window.pywebview.api.quit(); return; }  // desktop window (desktop.py)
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

// Night switch: flips light/dark. A choice equal to the system's is forgotten, so the page
// follows the system again.
const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
const MOON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';
const SUN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
const themeBtn = document.getElementById("theme");
const isDark = () => (document.documentElement.dataset.theme || (systemDark.matches ? "dark" : "light")) === "dark";
function showThemeButton() {
  themeBtn.innerHTML = isDark() ? SUN : MOON;
  themeBtn.title = isDark() ? "Day mode" : "Night mode";
}
themeBtn.addEventListener("click", () => {
  const next = isDark() ? "light" : "dark";
  if (next === (systemDark.matches ? "dark" : "light")) {
    delete document.documentElement.dataset.theme;
    localStorage.removeItem("wnem-theme");
  } else {
    document.documentElement.dataset.theme = next;
    localStorage.setItem("wnem-theme", next);
  }
  showThemeButton();
});
systemDark.addEventListener("change", showThemeButton);
showThemeButton();
document.addEventListener("keydown", (e) => {
  // Ctrl+D: activate a saved set (overrides the browser's bookmark shortcut).
  if (letterKey(e) === "d" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
    e.preventDefault();
    openQuickSets();
    return;
  }
  if (letterKey(e) === "q" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
    e.preventDefault();
    if (!document.querySelector("dialog[open]")) quit();
    return;
  }
  if (letterKey(e) !== "a" || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey || isTypingOrDialog(e)) return;
  e.preventDefault();
  openEditor({ mode: "add" });
});
installWordSearch();
loadCardSettings().then(route);
