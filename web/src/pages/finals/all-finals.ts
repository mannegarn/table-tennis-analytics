// The finals of everyone: who won the most, and the newest ones.

import { beat, factRow } from "@/components/fact-rows";
import { type GenderSwitch, genderSwitch } from "@/components/gender-columns";
import { infoHint, infoPanel } from "@/components/info-panel";
import { longLists } from "@/components/long-lists";
import { slidingLists, slidingPair } from "@/components/sliding-lists";
import type { Final, FinalsData, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatMonth, formatPercent, formatWhole } from "@/lib/format";
import { finalsUrl, h2hUrl } from "@/lib/links";
import { mostWon, type Tally } from "./tally";

/** Players per list. */
const TOP_PLAYERS = 10;
/** Newest finals per list, before "Show more". */
const FIRST_FINALS = 10;

const NOT_COUNTED = "Singles matches inside a team final do not count, nor do walkovers and unfinished finals.";

function winners(data: FinalsData, columns: GenderSwitch): HTMLElement {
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
      slidingLists(
        columns,
        (gender) => mostWon(data.finals.filter((final) => final.gender === gender)).slice(0, TOP_PLAYERS),
        row,
        "None yet.",
      ),
      infoHint(`Open a player to see their finals. ${NOT_COUNTED}`),
    ],
    { id: "most-won" },
  );
}

function newest(data: FinalsData, columns: GenderSwitch): HTMLElement {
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
  const finals = (gender: Gender): Final[] => data.finals.filter((final) => final.gender === gender);
  const all = { men: finals("men"), women: finals("women") };
  const lists = {
    men: el("ol", { className: "link-list rows" }),
    women: el("ol", { className: "link-list rows" }),
  };
  const rows = longLists(columns, {
    first: FIRST_FINALS,
    lists,
    all: (gender) => all[gender],
    row: (gender, index) => el("li", {}, [row(all[gender][index] as Final, gender)]),
  });
  rows.draw();
  return infoPanel("Newest finals", [slidingPair(columns, (gender) => lists[gender]), rows.button], { id: "newest" });
}

/** unknown: the address has a player without a final. */
export function allFinals(data: FinalsData, unknown: boolean, bar: HTMLElement): HTMLElement[] {
  const columns = genderSwitch(bar);
  const lead = `${countOf(data.finals.length, "singles final", "singles finals")} since ${formatMonth(data.from)}.`;
  return [
    el("section", { className: "table-hero" }, [
      el("h1", { text: "Finals" }),
      el("p", { className: "lead", text: unknown ? `That player has no singles final. Here are all ${lead}` : lead }),
    ]),
    winners(data, columns),
    newest(data, columns),
  ];
}
