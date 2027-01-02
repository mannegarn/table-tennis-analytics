// "Consistency": how closely this player's results follow the win chances before each match,
// and how they do as favourite and as underdog (app/lib/consistency.py).

import { infoPanel } from "@/components/info-panel";
import type { Panel } from "@/components/page-tabs";
import { thinLink } from "@/components/thin-link";
import type { PlayerConsistency, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatWhole } from "@/lib/format";
import { consistencyUrl, howItWorksUrl } from "@/lib/links";
import { compareCard, compareCards, compareLine, smallCard } from "./compare-card";

const STEADY_RATIO = 0.95;
const STREAKY_RATIO = 1.05;
const MIN_ROLE_MATCHES = 5;

function verdictOf(ratio: number): { text: string; tone: string } {
  if (ratio < STEADY_RATIO) return { text: "More consistent than expected", tone: " is-steady" };
  if (ratio > STREAKY_RATIO) return { text: "More streaky than expected", tone: " is-streaky" };
  return { text: "About as expected", tone: "" };
}

function roleCard(title: string, about: string, won: number, played: number, expected: number): HTMLElement {
  if (played < MIN_ROLE_MATCHES) {
    return smallCard(title, about, el("span", { text: `${won} of ${played} won` }));
  }
  const expectedPct = (100 * expected) / played;
  return compareCard({
    title,
    about,
    percent: (100 * won) / played,
    mark: expectedPct,
    record: el("span", { text: `${won} W / ${played - won} L` }),
    lines: [
      compareLine("Expected", expectedPct, true),
      el("p", { className: "consistency-expected", text: `Expected ${expected.toFixed(1)} wins` }),
    ],
  });
}

export function consistencyPanel(player: PlayerEntry, consistency: PlayerConsistency | undefined): Panel {
  if (!consistency) return null;
  const { text: verdictText, tone } = verdictOf(consistency.ratio);
  const rank =
    consistency.place && consistency.of
      ? el("span", { className: `consistency-rank num${consistency.place <= 10 ? " is-top" : ""}` }, [
          thinLink(
            `#${formatWhole(consistency.place)} of ${formatWhole(consistency.of)} ${player.gender}`,
            consistencyUrl(),
          ),
        ])
      : el("span", {
          className: "consistency-rank is-unranked",
          text: "Unranked (needs 30 matches and activity in the last year)",
        });

  const cards: HTMLElement[] = [];
  if (consistency.fav_played > 0) {
    cards.push(
      roleCard(
        "As favourite",
        "Matches with a win chance over 50%.",
        consistency.fav_won,
        consistency.fav_played,
        consistency.fav_expected,
      ),
    );
  }
  if (consistency.dog_played > 0) {
    cards.push(
      roleCard(
        "As underdog",
        "Matches with a win chance under 50%.",
        consistency.dog_won,
        consistency.dog_played,
        consistency.dog_expected,
      ),
    );
  }

  const hint = el("p", { className: "info-hint" }, [
    document.createTextNode(
      "1.00 means results match Glicko-2 win chances. Under 1.00 means fewer upsets than expected (winning as favourite and losing as underdog). Over 1.00 means more upsets both ways. Scores are pulled slightly toward 1.00 for smaller samples. ",
    ),
    thinLink("How consistency works", howItWorksUrl("consistency")),
  ]);

  return () =>
    infoPanel("Consistency", [
      el("div", { className: "consistency-head" }, [
        el("strong", { className: `consistency-ratio num${tone}`, text: consistency.ratio.toFixed(2) }),
        el("p", { className: "consistency-verdict" }, [el("strong", { text: verdictText }), rank]),
        el("p", {
          className: "consistency-error",
          text: `Match error ${consistency.rmse.toFixed(2)} vs ${consistency.expected_rmse.toFixed(2)} expected over ${countOf(consistency.matches, "match", "matches")} (both ±100 or less).`,
        }),
      ]),
      cards.length > 0 ? compareCards(cards) : null,
      hint,
    ]);
}
