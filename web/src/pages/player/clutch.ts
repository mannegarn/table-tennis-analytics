// "Clutch": finals, deciding sets and sets at deuce, next to what is expected there.

import { infoHint, infoPanel } from "@/components/info-panel";
import type { Panel } from "@/components/page-tabs";
import type { ClutchCount, HistoryFile } from "@/data/types";
import { el } from "@/lib/dom";
import { KIND_NAMES } from "@/stats/match-kinds";
import { compareCard, compareCards, compareLine, smallCard } from "./compare-card";
import { finalsLink } from "./finals-link";
import { matchesLink, type OpenMatches } from "./matches-link";
import { clutchRate, MIN_CLUTCH, type Verdict } from "./player-record";

type Clutch = NonNullable<HistoryFile["clutch"]>;

const KINDS: { kind: keyof Clutch; about: string; others: string }[] = [
  { kind: "finals", about: "The final of a singles event.", others: "All but finals" },
  { kind: "deciders", about: "Matches that went to the last set.", others: "Other matches" },
  { kind: "deuce", about: "Sets that reached 10–10.", others: "Other sets" },
];

const VERDICTS: Record<Verdict, string> = {
  better: "Better than expected",
  "maybe-better": "Better, but could be luck",
  usual: "As expected",
  "maybe-worse": "Worse, but could be luck",
  worse: "Worse than expected",
};

function card(
  { kind, about, others }: (typeof KINDS)[number],
  count: ClutchCount,
  playerSk: string,
  openMatches: OpenMatches,
): HTMLElement {
  const title = KIND_NAMES[kind];
  const { won, played, other_won, other_played } = count;
  const rate = clutchRate(count);
  /** Finals have a page of their own. The others open the matches. */
  const record = (text: string): Node =>
    kind === "finals" ? finalsLink(playerSk, text) : matchesLink(title, text, () => openMatches({ kind: title }));
  if (!rate) return smallCard(title, about, record(`${won} of ${played} won`));
  return compareCard({
    title,
    about,
    percent: rate.percent,
    mark: rate.expected,
    record: record(`${won} W / ${played - won} L`),
    verdict: el("p", { className: `compare-verdict is-${rate.verdict}`, text: VERDICTS[rate.verdict] }),
    lines: [
      compareLine("Expected", rate.expected, true),
      other_played > 0 ? compareLine(others, (100 * other_won) / other_played) : null,
    ],
  });
}

/** Null for a player with too few of all three: three times "too few" says nothing. */
export function clutchPanel(playerSk: string, clutch: Clutch | undefined, openMatches: OpenMatches): Panel {
  const counts = KINDS.flatMap((info) => {
    const count = clutch?.[info.kind];
    return count ? [{ info, count }] : [];
  });
  if (!counts.some(({ count }) => count.played >= MIN_CLUTCH)) return null;
  return () =>
    infoPanel("Clutch", [
      el("p", { className: "pl-lead", text: "How this player does when it matters most." }),
      compareCards(counts.map(({ info, count }) => card(info, count, playerSk, openMatches))),
      infoHint(
        "Expected (the thin line in the bar) is the average for players with the same win chances before these matches. " +
          "Finals are against strong opponents, and close matches are mostly between equals, so most good players win fewer of these than of their others. " +
          "Few players are so far from expected that luck does not explain it.",
      ),
    ]);
}
