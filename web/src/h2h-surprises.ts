// The "most surprising match-ups" list on the head to head page.
// Tap a row to load that pair. The list follows the picked pair's gender.

import { el } from "./dom";
import { flag } from "./player-ui";
import { slidingPill } from "./sliding-pill";
import { chanceText, pairKey } from "./surprises";
import type { Gender, PlayerEntry, SurpriseRow, SurprisesData } from "./types";

/** Rows shown per list. The rest still give a pair its rank note. */
const SHOWN = 20;

const oneDecimal = new Intl.NumberFormat("en-GB", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

export interface SurprisePanel {
  element: HTMLElement;
  /** Mark the picked pair (null for none) and show its gender's list. */
  showPair: (skA: string | null, skB: string | null, gender: Gender | null) => void;
}

function nameWithFlag(player: PlayerEntry | undefined, fallback: string): HTMLElement {
  return el("span", { className: "sp-name" }, [
    player ? flag(player) : null,
    el("span", { text: player?.name ?? fallback }),
  ]);
}

function surpriseRow(
  row: SurpriseRow,
  players: Map<string, PlayerEntry>,
  onPick: (a: PlayerEntry, b: PlayerEntry) => void,
): HTMLLIElement {
  const a = players.get(row.a_sk);
  const b = players.get(row.b_sk);
  const nameA = a?.name ?? row.a_name;
  const nameB = b?.name ?? row.b_name;
  const button = el(
    "button",
    {
      className: "sp-row",
      attrs: {
        type: "button",
        "aria-label": `Number ${row.rank}: ${nameA} ${row.wins_a}, ${nameB} ${row.wins_b}. Show this pair.`,
      },
    },
    [
      el("span", { className: "sp-rank num", text: String(row.rank) }),
      el("span", { className: "sp-main" }, [
        el("span", { className: "sp-line" }, [
          nameWithFlag(a, row.a_name),
          el("span", { className: "sp-score num", text: `${row.wins_a}–${row.wins_b}` }),
          nameWithFlag(b, row.b_name),
        ]),
        el("span", {
          className: "sp-detail",
          text:
            `Glicko-2 expected ${oneDecimal.format(row.expected_a)}–${oneDecimal.format(row.expected_b)}` +
            ` · ${chanceText(row.chance)}`,
        }),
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
  let gender: Gender = "men";
  let pickedKey: string | null = null;

  const list = el("ol", { className: "sp-list" });
  const note = el("p", { className: "versus-note" });

  const buttons = (["men", "women"] as const).map((key) => {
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
  const toggle = el(
    "div",
    { className: "seg", attrs: { role: "group", "aria-label": "Which surprise list" } },
    buttons.map((b) => b.button),
  );
  slidingPill(toggle);

  function markPicked(): void {
    for (const button of list.querySelectorAll<HTMLButtonElement>(".sp-row")) {
      if (button.dataset.pair === pickedKey) button.setAttribute("aria-current", "true");
      else button.removeAttribute("aria-current");
    }
  }

  function render(): void {
    for (const { key, button } of buttons) button.setAttribute("aria-pressed", String(key === gender));
    const rows = data[gender];
    list.replaceChildren(...rows.slice(0, SHOWN).map((row) => surpriseRow(row, players, onPick)));
    note.textContent =
      `Pairs with ${data.min_meetings} or more matches, ranked by how unlikely their record was ` +
      "if Glicko-2 were right, from each player's win chance before every match. " +
      `With ${rows.length} pairs on this list, a few odd-looking records are expected by luck alone.`;
    markPicked();
  }
  render();

  const element = el("section", { className: "surprises panel" }, [
    el("div", { className: "sp-head" }, [
      el("h2", { className: "versus-label", text: "Most surprising match-ups" }),
      toggle,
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
