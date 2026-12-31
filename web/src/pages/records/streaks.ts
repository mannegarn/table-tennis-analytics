// The longest streaks of wins, or of losses (?streaks=losses). Each one opens to show its matches under
// the name of the event, from the first match to the one that ended it. Those come from the player's
// history, so records.json does not have to bring thousands of matches along.

import { choiceGroup } from "@/components/choice-group";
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
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { capitalise, formatDates, formatDay } from "@/lib/format";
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

type StreakKind = "wins" | "losses";

/** The two kinds of streaks, and their words. */
const KINDS = {
  wins: { result: "W", list: "streaks", one: "win", ends: { L: "Lost to", D: "Draw with" } },
  losses: { result: "L", list: "losing_streaks", one: "loss", ends: { W: "Beat", D: "Draw with" } },
} as const satisfies Record<StreakKind, { result: HistoryPoint["result"]; [words: string]: unknown }>;

/**
 * The longest run of wins or of losses, and the match that ended it (null while it still runs). Of two as
 * long, the first one: the same rule as longest_streaks() in app/lib/records.py.
 */
export function longestStreak<T extends Pick<HistoryPoint, "result">>(
  points: readonly T[],
  kind: StreakKind = "wins",
): { matches: T[]; end: T | null } {
  let [bestFrom, bestLength, from] = [0, 0, 0];
  points.forEach(({ result }, i) => {
    if (result !== KINDS[kind].result) from = i + 1;
    else if (i + 1 - from > bestLength) [bestFrom, bestLength] = [from, i + 1 - from];
  });
  const after = bestFrom + bestLength;
  return { matches: points.slice(bestFrom, after), end: points[after] ?? null };
}

function streakMatches(playerSk: string, points: readonly HistoryPoint[], kind: StreakKind): HTMLElement {
  const { matches, end } = longestStreak(points, kind);
  const words: Partial<Record<HistoryPoint["result"], string>> = KINDS[kind].ends;
  const endWords = end ? words[end.result] : "";
  // The first match first, as the titles on this page run to the final: it reads as a story.
  const events = byEvent(end ? [...matches, end] : matches).map((group) =>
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
          before: match.before,
          className: match === end ? `is-end ${end.result === "W" ? "is-win" : ""}`.trim() : "",
        })),
      ),
    ]),
  );
  return el("div", { className: "streak-events" }, events);
}

/** What is in an open streak. The matches are there at once if the history is, else a moment later. */
function streakInside({ player }: RecordStreak, kind: StreakKind): HTMLElement[] {
  const { player_sk: sk, name } = player;
  const box = el("div", { className: "streak-matches", attrs: { "aria-live": "polite" } });
  const draw = (points: readonly HistoryPoint[]): void =>
    box.replaceChildren(scrollBox(streakMatches(sk, points, kind), `Matches in the streak of ${name}`));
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
      el("span", { text: `First ${KINDS[kind].one} at the top` }),
      detailsLink(name, playerUrl(sk)),
    ]),
    box,
  ];
}

const streakLine =
  (kind: StreakKind) =>
  (streak: RecordStreak, gender: Gender, place?: number): HTMLElement => {
    const { player, length, from, to, ended_by } = streak;
    const line = openLine(
      factParts({
        player,
        gender,
        place,
        value: String(length),
        valueNote: kind,
        notes: [
          formatDates(from, to),
          ended_by ? `Ended ${kind === "wins" ? "by" : "against"} ${ended_by.name}` : "Not ended yet",
        ],
      }),
      () => streakInside(streak, kind),
    );
    preloadOnHover(line, player.player_sk, { chart: false });
    return line;
  };

const STREAK_KINDS: readonly StreakKind[] = ["wins", "losses"];
export const streakInAddress = (): StreakKind => readChoice("streaks", STREAK_KINDS, "wins");

/** The buttons for wins or losses. */
export function streakChoice(onPick: (kind: StreakKind) => void): HTMLElement {
  const choices = STREAK_KINDS.map((value) => ({ value, label: capitalise(value) }));
  return choiceGroup("Which streaks", choices, streakInAddress(), (kind) => {
    saveChoice("streaks", kind, "wins");
    onPick(kind);
  }).element;
}

export const streaks = (data: RecordsData, kind: StreakKind, tools: HTMLElement): PageList =>
  factLines({
    id: "streaks",
    explained: "win-chance",
    tab: "Streaks",
    intro: `${data.min_streak} or more rated singles ${kind} in a row.`,
    plainIntro: true,
    tools,
    of: ["player", "players"],
    order: "longest streak first",
    hints: [
      `Streaks of ${data.min_streak} or more, over all events and leagues together. Each player is on the list once, with their longest streak of ${kind}. Open a streak to see its matches, with the player's win chance before each one.`,
    ],
    pick: (gender) => data[gender][KINDS[kind].list],
    playersOf: ({ player }) => player.player_sk,
    row: streakLine(kind),
  });
