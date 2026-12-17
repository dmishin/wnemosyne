// Router.
import { mountReview } from "./review.js";
import { mountCards } from "./cards.js";
import { mountStats } from "./stats.js";

const routes = { review: mountReview, cards: mountCards, stats: mountStats };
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
route();
