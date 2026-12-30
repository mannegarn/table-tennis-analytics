// The longest winning streaks. Each one opens to show its matches under the name of the event, from
// the first win to the match that ended it. Those come from the player's history, so records.json
// does not have to bring thousands of matches along.

import { factLines, factParts } from "@/components/fact-rows";
import type { PageList } from "@/components/list-tabs";
import { showErrorIn } from "@/components/notice";
import { matchLines, openLine } from "@/components/open-line";
import { detailsLink } from "@/components/player-ui";
import { preloadOnHover } from "@/components/preload-player";
import { scrollBox } from "@/components/scroll-table";
import { thinLink } from "@/components/thin-link";
import { loadHistory, peekHistory } from "@/data/load";
import type { Gender, HistoryPoint, RecordStreak, RecordsData } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDates, formatDay } from "@/lib/format";
import { eventUrl, playerUrl } from "@/lib/links";

interface EventGroup<T> {
  event: string;
  event_sk: string;
  matches: T[];
}

/** Matches after each other at the same event go together. An event can come back later. */
export function byEvent<T extends Pick<HistoryPoint, "event" | "event_sk">>(matches: readonly T[]): EventGroup<T>[] {
  const groups: EventGroup<T>[] = [];
  for (const match of matches) {
    const { event, event_sk } = match;
    const last = groups.at(-1);
    if (last?.event_sk === event_sk) last.matches.push(match);
    else groups.push({ event, event_sk, matches: [match] });
  }
  return groups;
}

/**
 * The longest run of wins, and the match that ended it (null while it still runs). Of two as long,
 * the first one: the same rule as winning_streaks() in app/lib/records.py.
 */
export function longestStreak<T extends Pick<HistoryPoint, "result">>(
  points: readonly T[],
): { wins: T[]; end: T | null } {
  let [bestFrom, bestLength, from] = [0, 0, 0];
  points.forEach(({ result }, i) => {
    if (result !== "W") from = i + 1;
    else if (i + 1 - from > bestLength) [bestFrom, bestLength] = [from, i + 1 - from];
  });
  const after = bestFrom + bestLength;
  return { wins: points.slice(bestFrom, after), end: points[after] ?? null };
}

function streakMatches(playerSk: string, points: readonly HistoryPoint[]): HTMLElement {
  const { wins, end } = longestStreak(points);
  const endWords = end?.result === "D" ? "Draw with" : "Lost to";
  // The first win first, as the titles on this page run to the final: it reads as a story.
  const events = byEvent(end ? [...wins, end] : wins).map((group) =>
    el("section", {}, [
      el("h4", {}, [thinLink(group.event, eventUrl(group.event_sk))]),
      matchLines(
        group.matches.map((match) => ({
          player_sk: playerSk,
          opponent_sk: match.opponent_sk,
          label: match.date ? formatDay(match.date) : "",
          text: match === end ? `${endWords} ${match.opponent}` : match.opponent,
          score: match.score,
          chance: match.expected_win,
          className: match === end ? "is-end" : "",
        })),
      ),
    ]),
  );
  return el("div", { className: "streak-events" }, events);
}

/** What is in an open streak. The matches are there at once if the history is, else a moment later. */
function streakInside({ player }: RecordStreak): HTMLElement[] {
  const { player_sk: sk, name } = player;
  const box = el("div", { className: "streak-matches", attrs: { "aria-live": "polite" } });
  const draw = (points: readonly HistoryPoint[]): void =>
    box.replaceChildren(scrollBox(streakMatches(sk, points), `Matches in the winning streak of ${name}`));
  const load = async (): Promise<void> => {
    box.replaceChildren(el("p", { className: "info-hint", text: "Loading the matches…" }));
    try {
      draw((await loadHistory(sk)).points);
    } catch (error) {
      showErrorIn(box, error, () => void load());
    }
  };
  const ready = peekHistory(sk);
  if (ready) draw(ready.points);
  else void load();
  return [
    el("div", { className: "streak-top" }, [
      el("span", { text: "First win at the top" }),
      detailsLink(name, playerUrl(sk)),
    ]),
    box,
  ];
}

function streakLine(streak: RecordStreak, gender: Gender, place?: number): HTMLElement {
  const { player, wins, from, to, ended_by } = streak;
  const line = openLine(
    factParts({
      player,
      gender,
      place,
      value: String(wins),
      valueNote: "wins",
      notes: [formatDates(from, to), ended_by ? `Ended by ${ended_by.name}` : "Not ended yet"],
    }),
    () => streakInside(streak),
  );
  preloadOnHover(line, player.player_sk, { chart: false });
  return line;
}

export const streaks = (data: RecordsData): PageList =>
  factLines({
    id: "streaks",
    explained: "win-chance",
    tab: "Streaks",
    intro: `${data.min_streak} or more rated singles wins in a row.`,
    of: ["player", "players"],
    order: "longest streak first",
    hints: [
      "Over all events and leagues together. Each player is on the list once, with their longest streak. Open a streak to see its matches, with the player's win chance before each one.",
    ],
    pick: (gender) => data[gender].streaks,
    row: streakLine,
  });
