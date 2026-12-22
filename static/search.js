// Web search for a word selected in a card: selecting text in a question or answer box pops up
// "Search in…" with the engines for the card's tags (settings.search_engines).
import { el, enginesForTags } from "./util.js";

const MAX_LEN = 200;
let menu = null;          // the popover, made on first use
let shownFor = "";        // text and box of the open menu, to skip redrawing it
let pointerDown = false;
let timer = 0;

function getMenu() {
  if (!menu) {
    menu = el("div", { class: "search-menu", popover: "manual" });
    // Keep the selection (and the focus) when a menu item is pressed.
    menu.addEventListener("pointerdown", (e) => e.preventDefault());
  }
  return menu;
}

const isOpen = () => !!menu && menu.matches(":popover-open");

function close() {
  if (isOpen()) menu.hidePopover();
  shownFor = "";
}

function elementOf(node) {
  return node && (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement);
}

/** Show the menu for the current selection, or close it. */
function check() {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount) { close(); return; }
  const text = sel.toString().replace(/\s+/g, " ").trim();
  const box = elementOf(sel.anchorNode)?.closest(".qa");
  if (!text || text.length > MAX_LEN || !box || box.classList.contains("hidden")
      || elementOf(sel.focusNode)?.closest(".qa") !== box) { close(); return; }
  const engines = enginesForTags(box.dataset.tags ? box.dataset.tags.split("\n") : []);
  if (!engines.length) { close(); return; }
  const rect = sel.getRangeAt(0).getBoundingClientRect();
  const key = `${text}\n${rect.left},${rect.bottom}`;
  if (isOpen() && shownFor === key) return;
  show(text, engines, rect, box);
  shownFor = key;
}

function show(text, engines, rect, box) {
  const m = getMenu();
  m.replaceChildren(
    el("div", { class: "search-head", title: text }, "Search ", el("b", {}, `“${text}”`), " in:"),
    ...engines.map((e) => el("button", { type: "button", title: e.url, onclick: () => {
      const url = e.url.replaceAll("%s", encodeURIComponent(text));
      if (window.pywebview?.api) window.pywebview.api.open_url(url);  // system browser
      else window.open(url, "_blank", "noopener");
      close();
    } }, e.name)));
  // Inside an open modal dialog the menu must belong to it, or the dialog makes it inert.
  const host = box.closest("dialog[open]") || document.body;
  if (isOpen()) m.hidePopover();
  if (m.parentNode !== host) host.append(m);
  m.style.left = "0px";
  m.style.top = "0px";
  m.showPopover();                // on top of everything, also of a dialog opened since
  const w = m.offsetWidth, h = m.offsetHeight, pad = 8;
  const left = Math.min(Math.max(pad, rect.left), window.innerWidth - w - pad);
  let top = rect.bottom + 6;
  if (top + h > window.innerHeight - pad) top = Math.max(pad, rect.top - h - 6);
  m.style.left = `${left}px`;
  m.style.top = `${top}px`;
}

export function installWordSearch() {
  document.addEventListener("pointerdown", (e) => {
    if (menu && menu.contains(e.target)) return;
    pointerDown = true;
    close();
  });
  document.addEventListener("pointerup", (e) => {
    pointerDown = false;
    if (menu && menu.contains(e.target)) return;
    clearTimeout(timer);
    timer = setTimeout(check, 0);           // after the click has set the selection
  });
  // Keyboard and touch selections: wait until the selection has settled.
  document.addEventListener("selectionchange", () => {
    if (pointerDown) return;
    clearTimeout(timer);
    timer = setTimeout(check, 350);
  });
  // Escape closes the menu (and nothing else); any other key closes it and goes on to the page.
  document.addEventListener("keydown", (e) => {
    if (!isOpen()) return;
    close();
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
    }
  }, true);
  window.addEventListener("scroll", close, true);
  window.addEventListener("resize", close);
  window.addEventListener("hashchange", close);
}
