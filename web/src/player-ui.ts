// Player photo and flag images, shared by every page.

import { el } from "./dom";
import { lazyImage } from "./lazy";
import { onThemeChange, placeholderUrl } from "./theme";
import type { Gender, Player } from "./types";

// Hosts known to send CORS headers and cached by public/sw.js. Other photo
// hosts omit crossorigin so images still load instead of failing CORS checks.
const CORS_IMAGE_HOSTS = new Set(["wttsimfiles.blob.core.windows.net", "www.ttbl.de"]);

function supportsCorsImage(url: string): boolean {
  try {
    return CORS_IMAGE_HOSTS.has(new URL(url).hostname);
  } catch {
    return false;
  }
}

/**
 * Round player photo. It starts as the local placeholder; the real photo
 * loads lazily when it nears the screen. data-ph marks "showing the
 * placeholder", so keepPlaceholdersInTheme() can swap its colour.
 */
export function avatar(player: Pick<Player, "photo_url">, gender: Gender, size = 52): HTMLImageElement {
  const attrs: Record<string, string> = {
    src: placeholderUrl(gender),
    alt: "",
    width: String(size),
    height: String(size),
    decoding: "async",
    "data-ph": gender,
  };
  if (player.photo_url && supportsCorsImage(player.photo_url)) {
    // CORS request, so the image cache (public/sw.js) gets a readable
    // response and can check it loaded fine before keeping it.
    attrs.crossorigin = "anonymous";
  }
  const img = el("img", {
    className: "avatar",
    attrs,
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
export function flag(player: Pick<Player, "flag_url">): HTMLImageElement | null {
  if (!player.flag_url) return null;
  const img = el("img", {
    className: "flag",
    attrs: { alt: "", width: "20", height: "15", decoding: "async", crossorigin: "anonymous" },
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

// Fixed line icons (no data in them), so innerHTML is safe below.
const SWORD_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true">' +
  '<path d="M20 4v3L9.6 17.4l-3-3L17 4z"/>' + // Blade.
  '<path d="M5 12.9l6.1 6.1M8.1 15.9l-4 4"/>' + // Cross-guard and grip.
  '<circle cx="3.6" cy="20.4" r="0.9"/>' + // Pommel.
  "</svg>";
const SHIELD_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true">' +
  '<path d="M12 3l7.5 2.8v5.7c0 4.5-3.2 8.1-7.5 9.5-4.3-1.4-7.5-5-7.5-9.5V5.8z"/>' +
  '<path d="M12 3v18"/>' +
  "</svg>";

/** Sword or shield icon for a style name, or null for any other style. */
export function styleIcon(style: string): HTMLElement | null {
  const key = style.toLowerCase();
  if (key !== "attacker" && key !== "defender") return null;
  const label = key === "attacker" ? "Attacker" : "Defender";
  const badge = el("span", {
    className: `style-badge style-${key}`,
    attrs: { role: "img", "aria-label": label, title: label },
  });
  badge.innerHTML = key === "attacker" ? SWORD_SVG : SHIELD_SVG;
  return badge;
}

/**
 * Sword for attackers, shield for defenders. Null when the style is unknown,
 * so nothing is shown rather than a guess.
 */
export function styleBadge(player: Player): HTMLElement | null {
  return styleIcon(player.style);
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

/** "CHINESE TAIPEI" -> "Chinese Taipei". Names already in mixed case stay as they are. */
export function titleCase(name: string): string {
  if (name !== name.toUpperCase()) return name;
  return name.toLowerCase().replace(/(^|[\s\-(/])(\p{L})/gu, (_, before: string, letter: string) => {
    return before + letter.toUpperCase();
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

const wholeFormat = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });

/** Rating with no decimals, e.g. "2,431". For the ratings page, which is read at a glance. */
export function formatRatingWhole(value: number): string {
  return wholeFormat.format(value);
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

const percentFormat = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });

/** 87.23 -> "87.2". Without the % sign. */
export function formatPercent(value: number): string {
  return percentFormat.format(value);
}

/** Rating change as an arrow and a number, with a class for its colour. */
export function formText(trend: number): { text: string; className: string } {
  const rounded = Math.round(trend * 10) / 10;
  if (rounded === 0) return { text: "±0", className: "" };
  return rounded > 0
    ? { text: `▲ ${formatRating(rounded)}`, className: "up" }
    : { text: `▼ ${formatRating(-rounded)}`, className: "down" };
}

/** "Right-handed · Shakehand · Attacker", leaving out what is unknown. */
export function traits(player: Player): string {
  const hand = player.hand === "Right" || player.hand === "Left" ? `${player.hand}-handed` : null;
  return [hand, player.grip, player.style]
    .filter((t): t is string => t !== null && t !== "" && t !== "Unknown")
    .join(" · ");
}

/** "Player details" link that opens in a new tab, so the page you are on stays as it is. */
export function detailsLink(name: string, href: string): HTMLAnchorElement {
  return el("a", { className: "details-link", text: "Player details ↗", attrs: {
    href,
    target: "_blank",
    rel: "noopener",
    "aria-label": `Player details for ${name}, opens in a new tab`,
  } });
}
