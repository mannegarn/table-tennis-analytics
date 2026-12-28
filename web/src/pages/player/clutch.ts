// "Clutch": finals, deciding sets and sets at deuce, next to what is expected there.

import { infoHint, infoPanel } from "@/components/info-panel";
import type { Panel } from "@/components/page-tabs";
import type { ClutchCount, HistoryFile } from "@/data/types";
import { el } from "@/lib/dom";
import { formatPercent } from "@/lib/format";
import { finalsLink } from "./finals-link";
import { clutchRate, MIN_CLUTCH, type Verdict } from "./player-record";

type Clutch = NonNullable<HistoryFile["clutch"]>;

const KINDS: { kind: keyof Clutch; title: string; about: string; others: string }[] = [
  { kind: "finals", title: "Finals", about: "The final of a singles event.", others: "Other rounds" },
  { kind: "deciders", title: "Deciding sets", about: "Matches that went to the last set.", others: "Other matches" },
  { kind: "deuce", title: "Sets at deuce", about: "Sets that reached 10–10.", others: "Other sets" },
];

const VERDICTS: Record<Verdict, string> = {
  better: "Better than expected",
  "maybe-better": "Better, but could be luck",
  usual: "As expected",
  "maybe-worse": "Worse, but could be luck",
  worse: "Worse than expected",
};

/** "Expected 72.4%": what it is on the left, the number on the right. */
function line(className: string, label: string, percent: number): HTMLElement {
  return el("p", { className }, [
    el("span", { text: label }),
    el("b", { className: "num", text: formatPercent(percent) }),
  ]);
}

function card(
  { kind, title, about, others }: (typeof KINDS)[number],
  count: ClutchCount,
  playerSk: string,
): HTMLElement {
  const { won, played, other_won, other_played } = count;
  const rate = clutchRate(count);
  /** Finals open the list of them. */
  const record = (text: string): Node => (kind === "finals" ? finalsLink(playerSk, text) : el("span", { text }));
  const heading = [el("h3", { text: title }), el("p", { className: "clutch-about", text: about })];
  if (!rate) {
    return el("li", {}, [
      ...heading,
      el("p", { className: "clutch-rate" }, [el("strong", { className: "num" }, [record(`${won} of ${played} won`)])]),
      el("p", { className: "clutch-few", text: "Too few to compare." }),
    ]);
  }
  const fill = el("i");
  fill.style.width = `${rate.percent}%`;
  const mark = el("i", { className: "clutch-mark" });
  mark.style.left = `${rate.expected}%`;
  return el("li", {}, [
    ...heading,
    el("p", { className: "clutch-rate" }, [
      el("strong", { className: "num", text: formatPercent(rate.percent) }),
      el("span", { className: "rate-note" }, [record(`${won} W / ${played - won} L`)]),
    ]),
    el("div", { className: "clutch-bar", attrs: { "aria-hidden": "true" } }, [
      el("span", { className: "rate-bar" }, [fill]),
      mark,
    ]),
    el("p", { className: `clutch-verdict is-${rate.verdict}`, text: VERDICTS[rate.verdict] }),
    line("clutch-line clutch-expected", "Expected", rate.expected),
    other_played > 0 ? line("clutch-line", others, (100 * other_won) / other_played) : null,
  ]);
}

/** Null for a player with too few of all three: three times "too few" says nothing. */
export function clutchPanel(playerSk: string, clutch: Clutch = {}): Panel {
  const counts = KINDS.flatMap((info) => {
    const count = clutch[info.kind];
    return count ? [{ info, count }] : [];
  });
  if (!counts.some(({ count }) => count.played >= MIN_CLUTCH)) return null;
  return () =>
    infoPanel("Clutch", [
      el("p", { className: "pl-lead", text: "How this player does when it matters most." }),
      el(
        "ul",
        { className: "clutch-list" },
        counts.map(({ info, count }) => card(info, count, playerSk)),
      ),
      infoHint(
        "Expected (the thin line in the bar) is the average for players with the same win chances before these matches. " +
          "Finals are against strong opponents, and close matches are mostly between equals, so most good players win fewer of these than of their others. " +
          "Few players are so far from expected that luck does not explain it.",
      ),
    ]);
}
