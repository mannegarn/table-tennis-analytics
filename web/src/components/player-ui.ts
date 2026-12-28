// How a player looks on every page: photo, flag, country, playing style and link to their page.

import type { Gender, LeaderboardData, Player, PlayerEntry } from "@/data/types";
import { el, svgIcon } from "@/lib/dom";
import { titleCase } from "@/lib/format";
import { lazyImage } from "@/lib/lazy";
import { countryUrl } from "@/lib/links";
import { currentTheme, onThemeChange, type Theme } from "@/lib/theme";
import { DEFAULT_MIN_MATCHES, isActive } from "@/stats/players";
import "./player-ui.css";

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

/** Placeholder photo for a player with no photo, matching the theme. */
function placeholderUrl(gender: Gender, theme: Theme = currentTheme()): string {
  return `${import.meta.env.BASE_URL}placeholders/${gender}_${theme}.webp`;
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

/** Holds the place of a flag in a list, so the names stay in line. */
const noFlag = (): HTMLElement => el("i", { className: "flag flag-none", attrs: { "aria-hidden": "true" } });

/** For a list: the flag, or an empty one if there is none. */
export const flagInList = (player: Pick<Player, "flag_url"> | undefined): HTMLElement =>
  (player && flag(player)) ?? noFlag();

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
  lazyImage(img, () => img.replaceWith(noFlag()));
  return img;
}

/** Flag and name in one line. Someone without a flag, or who is not on the list, has an empty one. */
export function nameWithFlag(name: string, player: Pick<Player, "flag_url"> | undefined): HTMLElement {
  return el("span", { className: "flag-name" }, [flagInList(player), el("span", { text: name })]);
}

/**
 * "Germany · GER · Age 26", with the flag. The country opens everyone from there on the
 * ratings page, this player included. The code is left out when it is the same as the country.
 * With a month the link opens that month, and data has to be from then too.
 */
export function whereLine(player: PlayerEntry, data: LeaderboardData, month?: string): HTMLElement {
  const { org, gender } = player;
  const name = titleCase(player.country);
  const country = [flag(player), el("span", { text: name })];
  const rest = [org !== player.country ? org : null, player.age === null ? null : `Age ${player.age}`];
  return el("span", { className: "where" }, [
    org
      ? el(
          "a",
          {
            className: "country-link",
            attrs: {
              "aria-label": `Players from ${name}`,
              href: countryUrl(org, {
                first: gender,
                inactive: !isActive(player, data[gender].latest_match_date),
                fewMatches: player.matches < DEFAULT_MIN_MATCHES,
                month,
              }),
            },
          },
          country,
        )
      : el("span", { className: "country-link" }, country),
    ...rest.filter((part) => part !== null).map((text) => el("span", { className: "where-part", text })),
  ]);
}

/** Flag of a country or a league by its flagcdn code, e.g. "de" or "eu". */
export function countryFlag(code: string, width: number): HTMLImageElement {
  // No crossorigin here: flagcdn does not allow it for the EU flag, which
  // would then not load at all.
  return el("img", {
    className: "flag",
    attrs: {
      src: `https://flagcdn.com/w80/${code}.png`,
      alt: "",
      width: String(width),
      height: String(width * 0.75),
    },
  });
}

const GLOBE_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/>' +
  '<path d="M3 12h18M12 3c3 2.6 4.2 5.6 4.2 9s-1.2 6.4-4.2 9c-3-2.6-4.2-5.6-4.2-9s1.2-6.4 4.2-9z"/></svg>';

/** Flag of a league: a flagcdn code, null for a globe (no one country), "" for nothing. */
export function leagueFlag(code: string | null, width: number): HTMLElement | null {
  if (code === null) return svgIcon("flag-globe", GLOBE_SVG);
  return code === "" ? null : countryFlag(code, width);
}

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
  const badge = svgIcon(`style-badge style-${key}`, key === "attacker" ? SWORD_SVG : SHIELD_SVG);
  badge.setAttribute("role", "img");
  badge.setAttribute("aria-label", label);
  badge.title = label;
  return badge;
}

/**
 * Sword for attackers, shield for defenders. Null when the style is unknown,
 * so nothing is shown rather than a guess.
 */
export function styleBadge(player: Player): HTMLElement | null {
  return styleIcon(player.style);
}

/** L or R in a small box: the hand a player plays with. Null when it is unknown. */
export function handMark({ hand }: Pick<Player, "hand">): HTMLElement | null {
  if (hand !== "Left" && hand !== "Right") return null;
  const label = `${hand}-handed`;
  return el("span", {
    className: "hand-mark",
    text: hand.charAt(0),
    attrs: { role: "img", "aria-label": label, title: label },
  });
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

/** "Player details" link. It opens in the same tab: Back returns to the same spot (src/lib/place.ts). */
export function detailsLink(name: string, href: string): HTMLAnchorElement {
  return el("a", {
    className: "details-link",
    text: "Player details →",
    attrs: { href, "aria-label": `Player details for ${name}` },
  });
}
