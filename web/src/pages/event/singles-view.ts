// The first tab of an event: the podium of the men and of the women, how likely each title was, and
// the final rounds behind a tap. Without one final there is no podium, such as while the event is
// still on. Then only the final rounds are there.

import { beat, factRow } from "@/components/fact-rows";
import { infoHint } from "@/components/info-panel";
import { ownList, type PageList } from "@/components/list-tabs";
import type { Medal } from "@/components/medal";
import { openLine, smallChance, titleWins } from "@/components/open-line";
import type { EventData, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, countOf } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { type EventMatch, finalRounds } from "./event-matches";
import { type Finisher, podium, type Title } from "./podium";
import { roundLists } from "./rounds-view";
import type { Side, SideOf } from "./sides";
import { oneIn, titleChance } from "./title-chance";

/** Both losing semi-finalists get bronze, as table tennis usually does without a match for third place. */
const MEDALS: Record<Finisher["place"], Medal | undefined> = {
  Winner: "gold",
  "Runner-up": "silver",
  "Third place": "bronze",
  "Semi-finalist": "bronze",
  "Fourth place": undefined,
};

function finisherRow({ player, place }: Finisher, title: Title, loser: string, gender: Gender): HTMLElement {
  const url = playerUrl(player.player_sk);
  const medal = MEDALS[place];
  if (place !== "Winner") return factRow({ player, gender, medal, notes: [place] }, url);
  const line = title.score ? capitalise(beat(loser, title.score)) : `${loser} could not play or finish the final`;
  return factRow({ player, gender, medal, line, notes: ["Winner"] }, url, "is-winner");
}

/** Text, a number and the arrow, for a line that opens. */
function lineParts(text: string, note: string | null, value: string): HTMLElement[] {
  return [
    el("span", { className: "fact-who" }, [el("span", { text }), note ? el("small", { text: note }) : null]),
    el("strong", { className: "num", text: value }),
  ];
}

function chanceLine(event: EventData, title: Title, matches: EventMatch[]): HTMLElement | null {
  const result = titleChance(event.players, title, matches);
  const winner = event.players[title.winner];
  if (!winner) return null;
  if ("missing" in result) {
    const reason =
      result.missing === "match" ? "a match on the way was not rated" : `a ± on the way was above ${event.max_rd}`;
    return el("p", { className: "no-chance", text: `The chance of winning this title is not known: ${reason}.` });
  }
  const { chance, wins } = result;
  const odds = oneIn(chance);
  return openLine(
    lineParts("Chance of winning this title", odds && capitalise(odds), smallChance(chance)),
    () => [
      titleWins(winner.player_sk, wins),
      el("p", {
        className: "info-hint",
        text: "The chance of winning all of these: the win chances before each match, multiplied. Group matches do not count.",
      }),
    ],
    "text-line",
  );
}

/** The podium with the two lines under it. */
function podiumPart(event: EventData, { gender, matches }: Side, title: Title): HTMLElement {
  const finishers = podium(event.players, title, matches);
  const loser = event.players[title.loser]?.name ?? "";
  const rounds = finalRounds(matches);
  const count = rounds.reduce((sum, round) => sum + round.matches.length, 0);
  return el("div", {}, [
    el(
      "ol",
      { className: "link-list finishers" },
      finishers.map((finisher) => el("li", {}, [finisherRow(finisher, title, loser, gender)])),
    ),
    finishers.filter(({ place }) => place === "Semi-finalist").length === 1
      ? infoHint("The other semi-final was not rated.")
      : null,
    el("div", { className: "link-list podium-more" }, [
      chanceLine(event, title, matches),
      count > 0
        ? openLine(
            lineParts("Final rounds", null, countOf(count, "match", "matches")),
            () => roundLists(rounds),
            "text-line",
          )
        : null,
    ]),
  ]);
}

function roundsPart(event: EventData, { matches }: Side): HTMLElement {
  const rounds = finalRounds(matches);
  if (rounds.length > 0) return el("div", {}, roundLists(rounds));
  return infoHint(event.in_progress ? "No final rounds yet." : "The final rounds are not in the data.");
}

/** Null for an event without final rounds, such as a league season. */
export function singlesList(event: EventData, genders: readonly Gender[], sideOf: SideOf): PageList | null {
  const hasTitle = genders.some((gender) => event.titles[gender]);
  if (!hasTitle && genders.every((gender) => finalRounds(sideOf(gender).matches).length === 0)) return null;
  return ownList({
    ...(hasTitle ? { id: "singles", tab: "Singles" } : { id: "rounds", tab: "Rounds" }),
    content(gender) {
      const title = event.titles[gender];
      return title ? podiumPart(event, sideOf(gender), title) : roundsPart(event, sideOf(gender));
    },
  });
}
