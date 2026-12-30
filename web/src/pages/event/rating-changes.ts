// Whose rating rose and fell the most at an event, a tab each.

import { factLines, factRow } from "@/components/fact-rows";
import type { PageList } from "@/components/list-tabs";
import type { Gender } from "@/data/types";
import { countOf, formatWhole } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { MIN_GAIN_MATCHES, mostGained, mostLost, type PlayerTally } from "./event-matches";
import type { SideOf } from "./sides";

const changeRow = ({ player, won, played, gained }: PlayerTally, gender: Gender, place?: number): HTMLElement =>
  factRow(
    {
      player,
      gender,
      place,
      value: `${gained > 0 ? "+" : "−"}${formatWhole(Math.abs(gained))}`,
      notes: [`${countOf(played, "match", "matches")}, ${formatWhole(won)} won`],
    },
    playerUrl(player.player_sk),
    gained > 0 ? "is-rise" : "",
  );

export function ratingChanges(sideOf: SideOf, maxRd: number): PageList[] {
  const shared = {
    of: ["player", "players"],
    row: changeRow,
    empty: "None at this event.",
    explained: "ratings",
    hints: [
      `The number is the change in rating over the whole event. Players with ${MIN_GAIN_MATCHES} or more matches here, and a sure rating (± of ${maxRd} or less) before the first one.`,
    ],
  } as const;
  return [
    factLines({
      ...shared,
      hints: [...shared.hints],
      id: "risers",
      tab: "Risers",
      intro: "Whose rating rose the most at this event.",
      plainIntro: true,
      order: "biggest rise first",
      pick: (gender) => mostGained(sideOf(gender).players),
    }),
    factLines({
      ...shared,
      hints: [...shared.hints],
      id: "fallers",
      tab: "Fallers",
      intro: "Whose rating fell the most at this event.",
      plainIntro: true,
      order: "biggest drop first",
      pick: (gender) => mostLost(sideOf(gender).players),
    }),
  ];
}
