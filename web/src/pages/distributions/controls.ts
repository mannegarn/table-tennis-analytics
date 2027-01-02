// Series metadata, URL state, and toggle controls for the Rating distributions page.

import type { DistributionKind } from "@/data/types";
import { el } from "@/lib/dom";
import type { ScaleMode } from "@/stats/density";

export const SCALE_MODES: readonly ScaleMode[] = ["raw", "mean", "standard"];
export const DEFAULT_SCALE: ScaleMode = "raw";

export const SCALE_LABELS: Record<ScaleMode, string> = {
  raw: "Raw",
  mean: "Same mean",
  standard: "Standardised",
};

export interface SeriesMeta {
  kind: DistributionKind;
  label: string;
  colorVar: string;
}

export interface SeriesGroup {
  label: string;
  items: readonly SeriesMeta[];
}

export const SERIES_GROUPS: readonly SeriesGroup[] = [
  {
    label: "All matches",
    items: [
      { kind: "match", label: "Match", colorVar: "--dist-1" },
      { kind: "sets", label: "Sets", colorVar: "--dist-2" },
      { kind: "points", label: "Points", colorVar: "--dist-3" },
    ],
  },
  {
    label: "Serve & receive",
    items: [
      { kind: "serve", label: "Serve", colorVar: "--dist-4" },
      { kind: "receive", label: "Receive", colorVar: "--dist-5" },
    ],
  },
  {
    label: "Against",
    items: [
      { kind: "left_handers", label: "Left-handers", colorVar: "--dist-6" },
      { kind: "choppers", label: "Defenders", colorVar: "--dist-7" },
      { kind: "chinese", label: "Chinese", colorVar: "--dist-8" },
    ],
  },
  {
    label: "Under pressure",
    items: [
      { kind: "finals", label: "Finals", colorVar: "--dist-9" },
      { kind: "deciders", label: "Deciding sets", colorVar: "--dist-10" },
      { kind: "deuce", label: "Deuce", colorVar: "--dist-11" },
    ],
  },
  {
    label: "Consistency",
    items: [{ kind: "consistency", label: "Consistency", colorVar: "--dist-12" }],
  },
];

export const ALL_SERIES: readonly SeriesMeta[] = SERIES_GROUPS.flatMap((group) => group.items);
export const ALL_KINDS: readonly DistributionKind[] = ALL_SERIES.map((item) => item.kind);
export const DEFAULT_KINDS: readonly DistributionKind[] = ["match", "sets", "points"];

export const SERIES_BY_KIND: Record<DistributionKind, SeriesMeta> = Object.fromEntries(
  ALL_SERIES.map((item) => [item.kind, item]),
) as Record<DistributionKind, SeriesMeta>;

const VALID_KINDS = new Set<string>(ALL_KINDS);

function canonicalizeKinds(kinds: Iterable<DistributionKind>): DistributionKind[] {
  const chosen = new Set(kinds);
  return ALL_KINDS.filter((kind) => chosen.has(kind));
}

function isDefaultKinds(kinds: readonly DistributionKind[]): boolean {
  return kinds.length === DEFAULT_KINDS.length && kinds.every((kind, i) => kind === DEFAULT_KINDS[i]);
}

/** Read the chosen scale mode from a URL query string. */
export function parseScale(search: string): ScaleMode {
  const value = new URLSearchParams(search).get("scale");
  return SCALE_MODES.find((mode) => mode === value) ?? DEFAULT_SCALE;
}

/** Read the active series list from a URL query string, in canonical order. */
export function parseKinds(search: string): DistributionKind[] {
  const raw = new URLSearchParams(search).get("kinds");
  if (raw === null) return [...DEFAULT_KINDS];
  const trimmed = raw.trim();
  if (trimmed === "none") return [];
  if (trimmed === "") return [...DEFAULT_KINDS];
  const chosen = new Set<DistributionKind>();
  for (const part of trimmed.split(",")) {
    const token = part.trim();
    if (VALID_KINDS.has(token)) chosen.add(token as DistributionKind);
  }
  if (chosen.size === 0) return [...DEFAULT_KINDS];
  return canonicalizeKinds(chosen);
}

/** Value for ?kinds= in the URL, or null when it matches the default selection. */
export function serializeKinds(selected: readonly DistributionKind[]): string | null {
  const canonical = canonicalizeKinds(selected);
  if (canonical.length === 0) return "none";
  if (isDefaultKinds(canonical)) return null;
  return canonical.join(",");
}

/** Toggle one series on or off, returning the active list in canonical order. */
export function toggleKind(selected: readonly DistributionKind[], kind: DistributionKind): DistributionKind[] {
  const next = new Set(selected);
  if (next.has(kind)) next.delete(kind);
  else next.add(kind);
  return canonicalizeKinds(next);
}

export function selectAllKinds(): DistributionKind[] {
  return [...ALL_KINDS];
}

export function clearAllKinds(): DistributionKind[] {
  return [];
}

/** Update one query parameter without touching any others (such as ?show= or ?list=). */
export function writeQuery(search: string, key: "scale" | "kinds", value: string | null): string {
  const params = new URLSearchParams(search);
  if (value === null) params.delete(key);
  else params.set(key, value);
  // Keep commas readable in the address bar (same as pages/ratings/view/view-url.ts).
  const query = params.toString().replaceAll("%2C", ",");
  return query ? `?${query}` : "";
}

function replaceParam(key: "scale" | "kinds", value: string | null): void {
  const query = writeQuery(location.search, key, value);
  history.replaceState(history.state, "", `${location.pathname}${query}${location.hash}`);
}

export function saveScale(scale: ScaleMode): void {
  replaceParam("scale", scale === DEFAULT_SCALE ? null : scale);
}

export function saveKinds(selected: readonly DistributionKind[]): void {
  replaceParam("kinds", serializeKinds(selected));
}

/** True when consistency and at least one Glicko rating are shown together off the standardised scale. */
export function needsCrossScaleHint(selected: readonly DistributionKind[], scale: ScaleMode): boolean {
  if (scale === "standard") return false;
  const hasConsistency = selected.includes("consistency");
  const hasRating = selected.some((kind) => kind !== "consistency");
  return hasConsistency && hasRating;
}

/** X-axis label matching the active series and scale mode. */
export function xAxisLabel(selected: readonly DistributionKind[], scale: ScaleMode): string {
  if (scale === "standard") return "Standard deviations (σ)";
  if (scale === "mean") return "Difference from mean";
  const hasConsistency = selected.includes("consistency");
  const hasRating = selected.some((kind) => kind !== "consistency");
  if (hasConsistency && !hasRating) return "Consistency ratio";
  if (hasConsistency && hasRating) return "Value";
  return "Rating";
}

export interface SeriesControls {
  element: HTMLElement;
}

/** Grouped toggle chips plus Show all and Clear all actions. */
export function seriesControls(
  initial: readonly DistributionKind[],
  onChange: (selected: DistributionKind[]) => void,
): SeriesControls {
  let selected = canonicalizeKinds(initial);
  const buttons = new Map<DistributionKind, HTMLButtonElement>();

  const showAllButton = el("button", { className: "dist-action", text: "Show all", attrs: { type: "button" } });
  const clearAllButton = el("button", { className: "dist-action", text: "Clear all", attrs: { type: "button" } });

  function sync(): void {
    const active = new Set(selected);
    for (const [kind, button] of buttons) {
      button.setAttribute("aria-pressed", String(active.has(kind)));
    }
    showAllButton.disabled = selected.length === ALL_KINDS.length;
    clearAllButton.disabled = selected.length === 0;
  }

  function apply(next: DistributionKind[]): void {
    selected = next;
    sync();
    onChange(selected);
  }

  showAllButton.addEventListener("click", () => apply(selectAllKinds()));
  clearAllButton.addEventListener("click", () => apply(clearAllKinds()));

  const groups = SERIES_GROUPS.map((group) => {
    const chips = group.items.map((item) => {
      const chip = el(
        "button",
        {
          className: "dist-chip",
          attrs: {
            type: "button",
            "aria-pressed": "false",
            "data-kind": item.kind,
            style: `--chip-color: var(${item.colorVar})`,
          },
        },
        [
          el("span", { className: "dist-dot", attrs: { "aria-hidden": "true" } }),
          el("span", { className: "dist-chip-label", text: item.label }),
        ],
      );
      chip.addEventListener("click", () => apply(toggleKind(selected, item.kind)));
      buttons.set(item.kind, chip);
      return chip;
    });

    return el("div", { className: "dist-group", attrs: { role: "group", "aria-label": group.label } }, [
      el("span", { className: "dist-group-label", text: group.label, attrs: { "aria-hidden": "true" } }),
      el("div", { className: "dist-chips" }, chips),
    ]);
  });

  sync();

  const element = el("div", { className: "dist-picker" }, [
    el("div", { className: "dist-picker-bar" }, [
      el("span", { className: "control-label", text: "Compare", attrs: { "aria-hidden": "true" } }),
      el("div", { className: "dist-actions" }, [showAllButton, clearAllButton]),
    ]),
    el("div", { className: "dist-groups" }, groups),
  ]);

  return { element };
}
