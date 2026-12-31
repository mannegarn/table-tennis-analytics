// Whose rating rose and fell the most at an event, a tab each.

import { changeLists } from "@/components/change-lists";
import { factRow } from "@/components/fact-rows";
import type { PageList } from "@/components/list-tabs";
import type { Gender } from "@/data/types";
import { countOf, formatWhole } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { GAINED, MIN_GAIN_MATCHES, type PlayerTally, withChange } from "./event-matches";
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

export const ratingChanges = (sideOf: SideOf, maxRd: number): PageList[] =>
  changeLists({
    when: "at this event",
    pick: (gender) => withChange(sideOf(gender).players),
    playersOf: ({ player }) => player.player_sk,
    change: GAINED,
    row: changeRow,
    hint: `The number is the change in rating over the whole event. Players with ${MIN_GAIN_MATCHES} or more matches here, and a ± of ${maxRd} or less before the first one.`,
    empty: "None at this event.",
  });
