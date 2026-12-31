// A line that opens to show the matches behind it: a title, or a streak. Used by the
// records and the event page.

import { el } from "@/lib/dom";
import { formatChance, formatDecimal, formatScore } from "@/lib/format";
import { h2hUrl } from "@/lib/links";
import { roundName } from "@/stats/rounds";
import { matchOdds, type Odds } from "./match-odds";
import "./open-line.css";

/** Always one decimal, as most of these chances are below 5%. */
export const smallChance = (chance: number): string => `${formatDecimal(chance * 100)}%`;

/**
 * line is what always shows. The arrow comes after the <strong> in it. inside makes the rest, the
 * first time it opens: a list of a hundred lines has thousands of matches in them.
 */
export function openLine(line: (Node | null)[], inside: () => (Node | null)[], className = "fact-row"): HTMLElement {
  const summary = el("summary", { className }, line);
  const element = el("details", { className: "open-line" }, [summary]);
  // Before the browser opens it, so it opens with everything in it. A key press is a click too.
  summary.addEventListener("click", () => element.append(...inside().filter((part) => part !== null)), { once: true });
  return element;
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
  chance: number | null;
  before: Odds["before"];
  className?: string;
}

/** The matches in an open line. Each one opens the two players side by side. */
export function matchLines(matches: Match[]): HTMLElement {
  return el(
    "ol",
    { className: "match-lines" },
    matches.map(({ player_sk, opponent_sk, label, text, score, chance, before, className = "" }) =>
      el("li", { className }, [
        el("a", { attrs: { href: h2hUrl(player_sk, opponent_sk) } }, [
          el("span", { className: "match-label", text: label }),
          el("span", {}, [document.createTextNode(text), matchOdds({ before })]),
          el("span", { className: "num", text: formatScore(score) }),
          el("span", { className: "num", text: chance === null ? "" : formatChance(chance) }),
        ]),
      ]),
    ),
  );
}

interface Win {
  round: string | null;
  loser: { player_sk: string; name: string };
  score: string | null;
  chance: number;
  before: Odds["before"];
}

/** Every win on the way to a title. */
export function titleWins(playerSk: string, wins: readonly Win[]): HTMLElement {
  return matchLines(
    wins.map(({ round, loser, score, chance, before }) => ({
      player_sk: playerSk,
      opponent_sk: loser.player_sk,
      label: roundName(round) ?? "",
      text: loser.name,
      score,
      chance,
      before,
    })),
  );
}
