// Player photo and flag images, shared by every page.

import { el } from "./dom";
import { lazyImage } from "./lazy";
import { onThemeChange, placeholderUrl } from "./theme";
import type { Gender, Player } from "./types";

/**
 * Round player photo. It starts as the local placeholder; the real photo
 * loads lazily when it nears the screen. data-ph marks "showing the
 * placeholder", so keepPlaceholdersInTheme() can swap its colour.
 */
export function avatar(player: Player, gender: Gender, size = 52): HTMLImageElement {
  const img = el("img", {
    className: "avatar",
    attrs: {
      src: placeholderUrl(gender),
      alt: "",
      width: String(size),
      height: String(size),
      decoding: "async",
      "data-ph": gender,
    },
  });
  if (player.photo_url) {
    img.dataset.src = player.photo_url;
    delete img.dataset.ph; // The real photo is on its way.
    lazyImage(img, () => {
      img.dataset.ph = gender;
      img.src = placeholderUrl(gender);
    });
  }
  return img;
}

/** Small lazy-loaded country flag, or null if there is none. */
export function flag(player: Player): HTMLImageElement | null {
  if (!player.flag_url) return null;
  const img = el("img", {
    className: "flag",
    attrs: { alt: "", width: "20", height: "15", decoding: "async" },
  });
  img.dataset.src = player.flag_url;
  if (player.flag_url.includes("/w40/")) {
    img.dataset.srcset = `${player.flag_url} 1x, ${player.flag_url.replace("/w40/", "/w80/")} 2x`;
  }
  lazyImage(img, () => {
    img.hidden = true;
  });
  return img;
}

/** Swap placeholder photos inside root to the new theme's colours. */
export function keepPlaceholdersInTheme(root: ParentNode): void {
  onThemeChange((theme) => {
    for (const img of root.querySelectorAll<HTMLImageElement>("img[data-ph]")) {
      const gender = img.dataset.ph === "women" ? "women" : "men";
      img.src = placeholderUrl(gender, theme);
    }
  });
}

const ratingFormat = new Intl.NumberFormat("en-GB", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

/** Rating with one decimal, e.g. "2,430.7". */
export function formatRating(value: number): string {
  return ratingFormat.format(value);
}

const dateFormat = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

/** "2026-03-12" -> "12 Mar 2026". */
export function formatDate(iso: string | null): string {
  if (!iso) return "Unknown date";
  return dateFormat.format(new Date(Date.parse(iso)));
}
