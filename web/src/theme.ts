import { dataUrl } from "./data";
import type { Gender } from "./types";

export type Theme = "dark" | "light";

// Also read by the inline script in each page's <head>, which sets the theme
// before the page draws, so it does not flash the wrong colours.
const STORAGE_KEY = "pps-theme";
const EVENT_NAME = "pps-themechange";

export function currentTheme(): Theme {
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

export function setTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem(STORAGE_KEY, theme);
  } catch {
    // Storage can be blocked (private mode). The theme still changes.
  }
  window.dispatchEvent(new CustomEvent<Theme>(EVENT_NAME, { detail: theme }));
}

export function onThemeChange(handler: (theme: Theme) => void): void {
  window.addEventListener(EVENT_NAME, (event) => {
    handler((event as CustomEvent<Theme>).detail);
  });
}

/**
 * Take over a theme picked in another tab, or while this page was kept in the
 * background (the Back button, or a page prepared before the click).
 */
export function followTheme(): void {
  const follow = (): void => {
    let saved: string | null = null;
    try {
      saved = localStorage.getItem(STORAGE_KEY);
    } catch {
      return; // Storage can be blocked (private mode).
    }
    if ((saved === "light" || saved === "dark") && saved !== currentTheme()) setTheme(saved);
  };
  window.addEventListener("storage", (event) => {
    if (event.key === STORAGE_KEY) follow();
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) follow();
  });
  document.addEventListener("prerenderingchange", follow);
}

/** Placeholder photo for a player with no photo, matching the theme. */
export function placeholderUrl(gender: Gender, theme: Theme = currentTheme()): string {
  return dataUrl(`placeholders/${gender}_${theme}.png`);
}
