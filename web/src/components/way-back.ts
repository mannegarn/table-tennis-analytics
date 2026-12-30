// "Back to Countries", for a page that explains another one. It stays at the bottom of the window, as a
// link can open the page far down, and comes to rest at its end.
//
// Someone who came from elsewhere has nothing to go back to. They get "See the ratings" at the end.

import { el } from "@/lib/dom";
import { goBack, lastPage } from "@/lib/last-page";
import { calledInBack } from "./site-map";
import "./way-back.css";

const HOME = import.meta.env.BASE_URL;

export function wayBack(): HTMLElement {
  const last = lastPage();
  const name = last && calledInBack(last.pathname.slice(HOME.length).replace(/(^index)?\.html$/, ""));
  if (!last || !name) {
    return el("p", { className: "way-back" }, [el("a", { text: "See the ratings", attrs: { href: HOME } })]);
  }
  const link = el("a", { text: `Back to ${name}`, attrs: { href: last.href } });
  link.addEventListener("click", (event) => {
    const newTab = event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;
    if (newTab || history.length < 2) return; // As any link.
    event.preventDefault();
    goBack(last.href);
  });
  return el("p", { className: "way-back is-back" }, [link]);
}
