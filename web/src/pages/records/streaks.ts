// The longest winning streaks. Each one opens to show its matches under the name of the
// event, from the first win to the match that ended it.

import { factParts } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { infoHint, infoPanel } from "@/components/info-panel";
import { matchLines, openLine } from "@/components/open-line";
import { detailsLink } from "@/components/player-ui";
import { scrollBox } from "@/components/scroll-table";
import { slidingLists } from "@/components/sliding-lists";
import { thinLink } from "@/components/thin-link";
import type { Gender, RecordStreak, RecordsData, StreakMatch } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDates, formatDay } from "@/lib/format";
import { eventUrl, playerUrl } from "@/lib/links";

interface EventGroup<T> {
  event: string;
  event_sk: string;
  matches: T[];
}

/** Matches after each other at the same event go together. An event can come back later. */
export function byEvent<T extends Pick<StreakMatch, "event" | "event_sk">>(matches: T[]): EventGroup<T>[] {
  const groups: EventGroup<T>[] = [];
  for (const match of matches) {
    const { event, event_sk } = match;
    const last = groups.at(-1);
    if (last?.event_sk === event_sk) last.matches.push(match);
    else groups.push({ event, event_sk, matches: [match] });
  }
  return groups;
}

function streakLine({ player, wins, from, to, matches, ended_by }: RecordStreak, gender: Gender): HTMLElement {
  const endWords = ended_by?.result === "D" ? "Draw with" : "Lost to";
  // The first win first, as the titles on this page run to the final: it reads as a story.
  const events = byEvent<StreakMatch>(ended_by ? [...matches, ended_by] : matches).map((group) =>
    el("section", {}, [
      el("h4", {}, [thinLink(group.event, eventUrl(group.event_sk))]),
      matchLines(
        group.matches.map((match) => ({
          player_sk: player.player_sk,
          opponent_sk: match.opponent.player_sk,
          label: formatDay(match.date),
          text: match === ended_by ? `${endWords} ${match.opponent.name}` : match.opponent.name,
          score: match.score,
          chance: match.chance,
          className: match === ended_by ? "is-end" : "",
        })),
      ),
    ]),
  );
  return openLine(
    factParts({
      player,
      gender,
      value: countOf(wins, "win", "wins"),
      notes: [formatDates(from, to), ended_by ? `Ended by ${ended_by.opponent.name}` : "Not ended yet"],
    }),
    [
      el("div", { className: "streak-top" }, [
        el("span", { text: "First win at the top" }),
        detailsLink(player.name, playerUrl(player.player_sk)),
      ]),
      scrollBox(el("div", { className: "streak-events" }, events), `Matches in the winning streak of ${player.name}`),
    ],
  );
}

export function streaks(data: RecordsData, columns: GenderSwitch): HTMLElement {
  return infoPanel(
    "Longest winning streaks",
    [
      slidingLists(columns, (gender) => data[gender].streaks, streakLine, "None yet."),
      infoHint(
        "Rated singles matches won in a row, over all events and leagues together. Each player is on the list once, with their longest streak. Open a streak to see its matches, with the player's win chance before each one.",
      ),
    ],
    { id: "streaks" },
  );
}
