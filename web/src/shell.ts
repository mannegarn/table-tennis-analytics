import { el } from "./dom";
import { currentTheme, onThemeChange, setTheme, type Theme } from "./theme";

type PageId = "ratings" | "graphs";

const PAGES: { id: PageId; label: string; href: string }[] = [
  { id: "ratings", label: "Ratings", href: `${import.meta.env.BASE_URL}` },
  { id: "graphs", label: "Graphs", href: `${import.meta.env.BASE_URL}graphs.html` },
];

function themeButtonLabel(theme: Theme): string {
  return theme === "dark" ? "☀ Light" : "☾ Dark";
}

/** Add the shared top bar (brand, page links, theme button) to the page. */
export function mountShell(active: PageId): void {
  const nav = el(
    "nav",
    { className: "topnav", attrs: { "aria-label": "Pages" } },
    PAGES.map((page) =>
      el("a", {
        text: page.label,
        attrs:
          page.id === active
            ? { href: page.href, "aria-current": "page" }
            : { href: page.href },
      }),
    ),
  );

  const themeButton = el("button", {
    className: "themebtn",
    text: themeButtonLabel(currentTheme()),
    attrs: { type: "button", "aria-label": "Switch colour theme" },
  });
  themeButton.addEventListener("click", () => {
    setTheme(currentTheme() === "dark" ? "light" : "dark");
  });
  onThemeChange((theme) => {
    themeButton.textContent = themeButtonLabel(theme);
  });

  const brand = el("a", { className: "brand", attrs: { href: PAGES[0]?.href ?? "/" } }, [
    el("i", { attrs: { "aria-hidden": "true" } }),
    el("span", { text: "PingPongStats" }),
  ]);

  const header = el("header", { className: "topbar" }, [
    el("div", { className: "topbar-inner" }, [brand, nav, themeButton]),
  ]);
  document.body.prepend(header);
}
