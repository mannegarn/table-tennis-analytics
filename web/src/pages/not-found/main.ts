// GitHub Pages shows 404.html for every wrong address, also one with folders in it.
// So all links here start with the address of the site (lib/links.ts).

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { el } from "@/lib/dom";
import "./not-found.css";

const link = (text: string, path: string): HTMLElement =>
  el("a", { className: "btn", text, attrs: { href: `${import.meta.env.BASE_URL}${path}` } });

startPage({
  loading: "",
  load: () => Promise.resolve(),
  show: (app) =>
    app.replaceChildren(
      el("section", { className: "table-hero" }, [
        el("h1", { text: "Out!" }),
        el("p", {
          className: "lead",
          text: "This page does not exist. The address may be old or mistyped.",
        }),
        el("div", { className: "controls" }, [link("Go to the ratings", ""), link("Play a ball", "rally")]),
      ]),
    ),
});
