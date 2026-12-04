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

/** Placeholder photo for a player with no photo, matching the theme. */
export function placeholderUrl(gender: Gender, theme: Theme = currentTheme()): string {
  return dataUrl(`placeholders/${gender}_${theme}.png`);
}
