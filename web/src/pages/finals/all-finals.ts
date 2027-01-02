// The page Winners, a tab each: who won the most finals, who lost the most, and the newest ones.

import { beat, factLines, factRow } from "@/components/fact-rows";
import { genderSwitch } from "@/components/gender-columns";
import { listTabs, type PageList } from "@/components/list-tabs";
import { oddsText } from "@/components/match-odds";
import type { FinalsData } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatMonth, formatPercent, formatWhole } from "@/lib/format";
import { finalsUrl, h2hUrl } from "@/lib/links";
import { mostLost, mostWon } from "./tally";

const NOT_COUNTED = "Singles matches inside a team final do not count, nor do walkovers and unfinished finals.";

/** Who won, or lost, the most finals. */
const counted = (data: FinalsData, side: "won" | "lost"): PageList =>
  factLines({
    id: side === "won" ? "most-won" : "runners-up",
    tab: side === "won" ? "Most won" : "Runners-up",
    intro: `Who ${side} the most singles finals.`,
    plainIntro: true,
    of: ["player", "players"],
    order: `most finals ${side} first`,
    hints: [`Open a player to see their finals. ${NOT_COUNTED}`],
    pick(gender) {
      const finals = data.finals.filter((final) => final.gender === gender);
      return side === "won" ? mostWon(finals) : mostLost(finals);
    },
    playersOf: ({ player_sk }) => player_sk,
    row({ player_sk, won, played }, gender, place) {
      const player = data.players[player_sk];
      if (!player) return el("span"); // The export has everyone in a final.
      const value = formatWhole(side === "won" ? won : played - won);
      const notes = [`${countOf(played, "final", "finals")}, ${formatPercent((100 * won) / played)} won`];
      return factRow({ player, gender, place, value, notes }, finalsUrl(player_sk));
    },
  });

const newest = (data: FinalsData): PageList =>
  factLines({
    id: "newest",
    tab: "Newest",
    intro: "Every singles final, with its winner.",
    plainIntro: true,
    of: ["final", "finals"],
    order: "newest first",
    places: false,
    hints: [`Open a final to compare the two players. ${NOT_COUNTED}`],
    pick: (gender) => data.finals.filter((final) => final.gender === gender),
    playersOf: ({ winner }) => winner,
    row({ winner, loser, score, event, date, before, chance }, gender) {
      const player = data.players[winner];
      if (!player) return el("span");
      const line = beat(data.players[loser]?.name ?? "", score);
      return factRow(
        { player, gender, medal: "gold", line, notes: [oddsText({ before, chance }), `${formatDate(date)}, ${event}`] },
        h2hUrl(winner, loser),
      );
    },
  });

/** unknown: the address has a player without a final. */
export function allFinals(data: FinalsData, unknown: boolean): HTMLElement[] {
  const lead = `${countOf(data.finals.length, "singles final", "singles finals")} since ${formatMonth(data.from)}.`;
  const head = el("section", { className: "page-head" }, [
    el("h1", { text: "Winners" }),
    el("p", { className: "lead", text: unknown ? `That player has no singles final. Here are all ${lead}` : lead }),
  ]);
  return [
    head,
    listTabs(genderSwitch(), [counted(data, "won"), counted(data, "lost"), newest(data)], { head }).element,
  ];
}
