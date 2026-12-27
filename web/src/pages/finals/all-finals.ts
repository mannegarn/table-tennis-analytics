// The finals of everyone: who won the most, and the newest ones.

import { beat, factRow, genderLists } from "@/components/fact-rows";
import { infoHint, infoPanel } from "@/components/info-panel";
import type { Final, FinalsData, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatMonth, formatPercent, formatWhole } from "@/lib/format";
import { finalsUrl, h2hUrl } from "@/lib/links";
import { GENDERS } from "@/stats/players";
import { mostWon, type Tally } from "./tally";

/** Players per list. */
const TOP_PLAYERS = 10;
/** Newest finals per list, and how many "Show more" adds. */
const FIRST_FINALS = 10;
const MORE_FINALS = 20;

const NOT_COUNTED = "Finals inside team matches do not count, nor do finals that were not played or not finished.";

function winners(data: FinalsData): HTMLElement {
  const row = ({ player_sk, won, played }: Tally, gender: Gender): HTMLElement => {
    const player = data.players[player_sk];
    if (!player) return el("span");
    return factRow(
      {
        player,
        gender,
        value: formatWhole(won),
        notes: [`${countOf(played, "final", "finals")}, ${formatPercent((100 * won) / played)} won`],
      },
      finalsUrl(player_sk),
    );
  };
  return infoPanel(
    "Most finals won",
    [
      genderLists(
        (gender) => mostWon(data.finals.filter((final) => final.gender === gender)).slice(0, TOP_PLAYERS),
        row,
        "None yet.",
      ),
      infoHint(`Open a player to see their finals. ${NOT_COUNTED}`),
    ],
    { id: "most-won" },
  );
}

function newest(data: FinalsData): HTMLElement {
  const row = ({ winner, loser, score, event, date }: Final, gender: Gender): HTMLElement => {
    const player = data.players[winner];
    if (!player) return el("span");
    return factRow(
      {
        player,
        gender,
        line: beat(data.players[loser]?.name ?? "", score),
        notes: [`${formatDate(date)}, ${event}`],
      },
      h2hUrl(winner, loser),
    );
  };
  const lists = (shown: number): HTMLElement =>
    genderLists((gender) => data.finals.filter((final) => final.gender === gender).slice(0, shown), row, "None yet.");

  let shown = FIRST_FINALS;
  let current = lists(shown);
  const longest = Math.max(...GENDERS.map((gender) => data.finals.filter((final) => final.gender === gender).length));
  const more = el("button", { className: "more-btn", text: "Show more", attrs: { type: "button" } });
  more.addEventListener("click", () => {
    shown += MORE_FINALS;
    const next = lists(shown);
    current.replaceWith(next);
    current = next;
    more.hidden = shown >= longest;
  });
  more.hidden = shown >= longest;
  return infoPanel("Newest finals", [current, more], { id: "newest" });
}

/** unknown: the address has a player without a final. */
export function allFinals(data: FinalsData, unknown: boolean): HTMLElement[] {
  const lead = `${countOf(data.finals.length, "singles final", "singles finals")} since ${formatMonth(data.from)}.`;
  return [
    el("section", { className: "table-hero" }, [
      el("h1", { text: "Finals" }),
      el("p", { className: "lead", text: unknown ? `That player has no singles final. Here are all ${lead}` : lead }),
    ]),
    winners(data),
    newest(data),
  ];
}
