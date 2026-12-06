// The bottom match-up panel on the head to head page: toggles between
// "Most surprising" (Glicko-2) and "Most dominant" (50/50 coin flip), and
// between Men and Women. Tap a row to load that pair.

import { el } from "./dom";
import { flag } from "./player-ui";
import { slidingPill } from "./sliding-pill";
import { chanceText, dominantRows, pairKey, type DominantRow } from "./surprises";
import type { Gender, PlayerEntry, SurpriseRow, SurprisesData } from "./types";

/** Rows shown per list. The rest still give a pair its rank note. */
const SHOWN = 20;

type MatchupTab = "surprising" | "dominant";

const TABS: { key: MatchupTab; label: string }[] = [
  { key: "surprising", label: "Most surprising" },
  { key: "dominant", label: "Most dominant" },
];

const oneDecimal = new Intl.NumberFormat("en-GB", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

export interface SurprisePanel {
  element: HTMLElement;
  /** Mark the picked pair (null for none) and show its gender's list. */
  showPair: (skA: string | null, skB: string | null, gender: Gender | null) => void;
}

interface DisplayRow {
  rank: number;
  a_sk: string;
  a_name: string;
  b_sk: string;
  b_name: string;
  wins_a: number;
  wins_b: number;
  detail: string;
}

function nameWithFlag(player: PlayerEntry | undefined, fallback: string): HTMLElement {
  return el("span", { className: "sp-name" }, [
    player ? flag(player) : null,
    el("span", { text: player?.name ?? fallback }),
  ]);
}

function toSurpriseDisplay(row: SurpriseRow): DisplayRow {
  return {
    rank: row.rank,
    a_sk: row.a_sk,
    a_name: row.a_name,
    b_sk: row.b_sk,
    b_name: row.b_name,
    wins_a: row.wins_a,
    wins_b: row.wins_b,
    detail:
      `Glicko-2 expected ${oneDecimal.format(row.expected_a)}–${oneDecimal.format(row.expected_b)}` +
      ` · ${chanceText(row.chance)}`,
  };
}

function toDominantDisplay(row: DominantRow): DisplayRow {
  const odds = chanceText(row.fairChance);
  const oddsLabel = odds[0] ? `${odds[0].toUpperCase()}${odds.slice(1)}` : odds;
  return {
    rank: row.rank,
    a_sk: row.a_sk,
    a_name: row.a_name,
    b_sk: row.b_sk,
    b_name: row.b_name,
    wins_a: row.wins_a,
    wins_b: row.wins_b,
    detail:
      `${oddsLabel} if 50/50 · ` +
      `Glicko-2 expected ${oneDecimal.format(row.expected_a)}–${oneDecimal.format(row.expected_b)}`,
  };
}

function matchupRow(
  row: DisplayRow,
  players: Map<string, PlayerEntry>,
  onPick: (a: PlayerEntry, b: PlayerEntry) => void,
): HTMLLIElement {
  const a = players.get(row.a_sk);
  const b = players.get(row.b_sk);
  // No aria-label: screen readers read the visible text, chance included.
  const button = el(
    "button",
    { className: "sp-row", attrs: { type: "button" } },
    [
      el("span", { className: "sp-rank num", text: String(row.rank) }),
      el("span", { className: "sp-main" }, [
        el("span", { className: "sp-line" }, [
          nameWithFlag(a, row.a_name),
          el("span", { className: "sp-score num", text: `${row.wins_a}–${row.wins_b}` }),
          nameWithFlag(b, row.b_name),
        ]),
        el("span", { className: "sp-detail", text: row.detail }),
      ]),
    ],
  );
  // Both players are on the leaderboard in practice; a row without them
  // stays visible but cannot load.
  if (a && b) button.addEventListener("click", () => onPick(a, b));
  else button.disabled = true;
  button.dataset.pair = pairKey(row.a_sk, row.b_sk);
  return el("li", {}, [button]);
}

export function surprisePanel(
  data: SurprisesData,
  players: Map<string, PlayerEntry>,
  onPick: (a: PlayerEntry, b: PlayerEntry) => void,
): SurprisePanel {
  let tab: MatchupTab = "surprising";
  let gender: Gender = "men";
  let pickedKey: string | null = null;

  const dominantByGender: Record<Gender, DominantRow[]> = {
    men: dominantRows(data.men),
    women: dominantRows(data.women),
  };

  const list = el("ol", { className: "sp-list" });
  const note = el("p", { className: "versus-note" });

  const tabButtons = TABS.map(({ key, label }) => {
    const button = el("button", {
      text: label,
      attrs: { type: "button", "aria-pressed": String(key === tab) },
    });
    button.addEventListener("click", () => {
      if (tab === key) return;
      tab = key;
      render();
    });
    return { key, button };
  });
  const tabToggle = el(
    "div",
    { className: "seg", attrs: { role: "group", "aria-label": "Match-up ranking" } },
    tabButtons.map((b) => b.button),
  );
  slidingPill(tabToggle);

  const genderButtons = (["men", "women"] as const).map((key) => {
    const button = el("button", {
      text: key === "men" ? "Men" : "Women",
      attrs: { type: "button", "aria-pressed": String(key === gender) },
    });
    button.addEventListener("click", () => {
      if (gender === key) return;
      gender = key;
      render();
    });
    return { key, button };
  });
  const genderToggle = el(
    "div",
    { className: "seg", attrs: { role: "group", "aria-label": "Men or women" } },
    genderButtons.map((b) => b.button),
  );
  slidingPill(genderToggle);

  function markPicked(): void {
    for (const button of list.querySelectorAll<HTMLButtonElement>(".sp-row")) {
      if (button.dataset.pair === pickedKey) button.setAttribute("aria-current", "true");
      else button.removeAttribute("aria-current");
    }
  }

  function render(): void {
    for (const { key, button } of tabButtons) button.setAttribute("aria-pressed", String(key === tab));
    for (const { key, button } of genderButtons) button.setAttribute("aria-pressed", String(key === gender));

    if (tab === "surprising") {
      const rows = data[gender];
      list.replaceChildren(
        ...rows.slice(0, SHOWN).map((row) => matchupRow(toSurpriseDisplay(row), players, onPick)),
      );
      note.textContent =
        `Pairs with ${data.min_meetings} or more matches, ranked by how unlikely their record was ` +
        "if Glicko-2 were right, from each player's win chance before every match. " +
        `With ${rows.length} pairs on this list, a few odd-looking records are expected by luck alone.`;
    } else {
      const rows = dominantByGender[gender];
      list.replaceChildren(
        ...rows.slice(0, SHOWN).map((row) => matchupRow(toDominantDisplay(row), players, onPick)),
      );
      note.textContent =
        `Pairs with ${data.min_meetings} or more matches, ranked by how unlikely their record would be ` +
        "if each match were a 50/50 coin flip. " +
        "Ties show the higher win rate, then the most recent meeting first.";
    }
    markPicked();
  }
  render();

  const element = el("section", { className: "surprises panel" }, [
    el("div", { className: "sp-head" }, [
      el("h2", { className: "versus-label", text: "Notable match-ups" }),
      el("div", { className: "sp-controls" }, [tabToggle, genderToggle]),
    ]),
    list,
    note,
  ]);

  return {
    element,
    showPair(skA, skB, pairGender) {
      pickedKey = skA && skB ? pairKey(skA, skB) : null;
      if (pairGender && pairGender !== gender) {
        gender = pairGender;
        render();
      } else {
        markPicked();
      }
    },
  };
}
