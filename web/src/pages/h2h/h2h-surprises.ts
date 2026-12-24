// The bottom match-up panel on the head to head page: toggles between
// "Most surprising" (Glicko-2) and "Most dominant" (50/50 coin flip), and
// between Men and Women. Tap a row to load that pair.

import { choiceGroup } from "@/components/choice-group";
import { nameWithFlag } from "@/components/player-ui";
import type { Gender, PlayerEntry, Players, SurpriseRow, SurprisesData } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, formatDecimal } from "@/lib/format";
import { GENDER_LABEL, GENDERS } from "@/stats/players";
import { chanceText, type DominantRow, dominantRows, pairKey } from "@/stats/surprises";

/** Rows shown per list. The rest still give a pair its rank note. */
const SHOWN = 20;

type MatchupTab = "surprising" | "dominant";

const TABS: { value: MatchupTab; label: string }[] = [
  { value: "surprising", label: "Most surprising" },
  { value: "dominant", label: "Most dominant" },
];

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
      `Glicko-2 expected ${formatDecimal(row.expected_a)}–${formatDecimal(row.expected_b)}` +
      ` · ${chanceText(row.chance)}`,
  };
}

function toDominantDisplay(row: DominantRow): DisplayRow {
  return {
    rank: row.rank,
    a_sk: row.a_sk,
    a_name: row.a_name,
    b_sk: row.b_sk,
    b_name: row.b_name,
    wins_a: row.wins_a,
    wins_b: row.wins_b,
    detail:
      `${capitalise(chanceText(row.fairChance))} if 50/50 · ` +
      `Glicko-2 expected ${formatDecimal(row.expected_a)}–${formatDecimal(row.expected_b)}`,
  };
}

function matchupRow(
  row: DisplayRow,
  players: Players,
  onPick: (a: PlayerEntry, b: PlayerEntry) => void,
): HTMLLIElement {
  const a = players.get(row.a_sk);
  const b = players.get(row.b_sk);
  // No aria-label: screen readers read the visible text, chance included.
  const button = el("button", { className: "sp-row", attrs: { type: "button" } }, [
    el("span", { className: "sp-rank num", text: String(row.rank) }),
    el("span", { className: "sp-main" }, [
      el("span", { className: "sp-line" }, [
        nameWithFlag(row.a_name, a),
        el("span", { className: "sp-score num", text: `${row.wins_a}–${row.wins_b}` }),
        nameWithFlag(row.b_name, b),
      ]),
      el("span", { className: "sp-detail", text: row.detail }),
    ]),
  ]);
  // Both players are on the leaderboard in practice; a row without them
  // stays visible but cannot load.
  if (a && b) button.addEventListener("click", () => onPick(a, b));
  else button.disabled = true;
  button.dataset.pair = pairKey(row.a_sk, row.b_sk);
  return el("li", {}, [button]);
}

export function surprisePanel(
  data: SurprisesData,
  players: Players,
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

  const tabs = choiceGroup("Match-up ranking", TABS, tab, (picked) => {
    tab = picked;
    render();
  });
  const genders = choiceGroup(
    "Men or women",
    GENDERS.map((value) => ({ value, label: GENDER_LABEL[value] })),
    gender,
    (picked) => {
      gender = picked;
      render();
    },
  );

  function markPicked(): void {
    for (const button of list.querySelectorAll<HTMLButtonElement>(".sp-row")) {
      if (button.dataset.pair === pickedKey) button.setAttribute("aria-current", "true");
      else button.removeAttribute("aria-current");
    }
  }

  function render(): void {
    if (tab === "surprising") {
      const rows = data[gender];
      list.replaceChildren(...rows.slice(0, SHOWN).map((row) => matchupRow(toSurpriseDisplay(row), players, onPick)));
      note.textContent =
        `Pairs with ${data.min_meetings} or more matches, ranked by how unlikely their record was ` +
        "if Glicko-2 were right, from each player's win chance before every match. " +
        `With ${rows.length} pairs on this list, a few odd-looking records are expected by luck alone.`;
    } else {
      const rows = dominantByGender[gender];
      list.replaceChildren(...rows.slice(0, SHOWN).map((row) => matchupRow(toDominantDisplay(row), players, onPick)));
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
      el("div", { className: "sp-controls" }, [tabs.element, genders.element]),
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
        genders.choose(gender);
        render();
      } else {
        markPicked();
      }
    },
  };
}
