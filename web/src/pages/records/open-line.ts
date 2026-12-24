// A line that opens to show the matches behind it: a title, or a winning streak.

import { type Fact, factParts } from "@/components/fact-rows";
import { el } from "@/lib/dom";
import { formatChance, formatScore } from "@/lib/format";
import { h2hUrl } from "@/lib/links";

export function openLine(fact: Fact, inside: HTMLElement[]): HTMLElement {
  return el("details", { className: "open-line" }, [
    el("summary", { className: "fact-row" }, factParts(fact)),
    ...inside,
  ]);
}

interface Match {
  /** The two players, for the link that puts them side by side. */
  player_sk: string;
  opponent_sk: string;
  /** Small and grey in front, e.g. the round. */
  label: string;
  text: string;
  score: string | null;
  /** The player's chance before the match. */
  chance: number;
  className?: string;
}

/** The matches in an open line. Each one opens the two players side by side. */
export function matchLines(matches: Match[]): HTMLElement {
  return el(
    "ol",
    { className: "match-lines" },
    matches.map(({ player_sk, opponent_sk, label, text, score, chance, className = "" }) =>
      el("li", { className }, [
        el("a", { attrs: { href: h2hUrl(player_sk, opponent_sk) } }, [
          el("span", { className: "match-label", text: label }),
          el("span", { text }),
          el("span", { className: "num", text: formatScore(score) }),
          el("span", { className: "num", text: formatChance(chance) }),
        ]),
      ]),
    ),
  );
}
