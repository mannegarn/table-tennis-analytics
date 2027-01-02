// Nobody picked: three lists of match-ups, a tab each.
// Each line is a link to that pair. The chosen list is in the address (?list=surprising).

import { genderSwitch } from "@/components/gender-columns";
import { listTabs } from "@/components/list-tabs";
import { avatar, nameWithFlag } from "@/components/player-ui";
import { type RankedItem, rankedList } from "@/components/ranked-lists";
import type { Gender, Players, SurprisesData } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatExpected } from "@/lib/format";
import { h2hUrl } from "@/lib/links";
import { chanceText, MATCH_UP_LISTS, type MatchUp, type MatchUpList, matchUps } from "@/stats/surprises";

interface ListText {
  label: string;
  /** One sentence on what the list is. */
  intro: string;
  plainIntro?: boolean;
  /** "Top 20 of 784 pairs, most matches first". */
  order: string;
  /** Under the two names. */
  line: (pair: MatchUp) => string;
  /** The longer story, under the lists. */
  note: string;
}

const matches = (pair: MatchUp): string => countOf(pair.meetings, "match", "matches");

const LISTS: Record<MatchUpList, ListText> = {
  played: {
    label: "Most played",
    intro: "The pairs with the most matches.",
    plainIntro: true,
    order: "most matches first",
    line: (pair) => `${matches(pair)}, last on ${formatDate(pair.last_meeting)}`,
    note: "With as many matches, the pair who met last stands first.",
  },
  surprising: {
    label: "Surprises",
    intro: "The scores furthest from what the ratings predicted.",
    order: "biggest surprise first",
    line: (pair) => `Expected ${formatExpected(pair.expected_a, pair.expected_b)}, ${chanceText(pair.chance ?? 1)}`,
    note:
      "“Expected” is the score the ratings predicted. “About 1 in 100” is the chance of a score this surprising " +
      "if the ratings are right. With so many pairs, a few near the top are there by luck.",
  },
  "one-sided": {
    label: "One-sided",
    intro: "The scores furthest from even.",
    order: "most one-sided first",
    line: (pair) => `${matches(pair)}, ${chanceText(pair.chance ?? 1)}`,
    note:
      "“About 1 in 1,000” is the chance of winning this often against an equal player. " +
      "The number of matches counts too, so 14–3 ranks above 7–0.",
  },
};

function pairItem(pair: MatchUp, line: string, gender: Gender, players: Players): RankedItem {
  const [a, b] = [players.get(pair.a_sk), players.get(pair.b_sk)];
  return {
    players: [pair.a_sk, pair.b_sk],
    picture: () =>
      el(
        "span",
        { className: "pair-photos" },
        [a, b].map((player) => avatar(player ?? { photo_url: null }, gender, 44)),
      ),
    name: el("span", { className: "pair-names" }, [
      nameWithFlag(pair.a_name, a),
      el("span", { className: "sr-only", text: " against " }),
      nameWithFlag(pair.b_name, b),
    ]),
    href: h2hUrl(pair.a_sk, pair.b_sk),
    line,
    value: `${pair.wins_a}–${pair.wins_b}`,
  };
}

export function matchUpLists(data: SurprisesData, players: Players, head: HTMLElement): HTMLElement {
  const lists = MATCH_UP_LISTS.map((id) => {
    const { label, intro, plainIntro = false, line, order, note } = LISTS[id];
    return rankedList({
      id,
      tab: label,
      explained: "win-chance",
      intro,
      plainIntro,
      of: ["pair", "pairs"],
      order,
      hints: [
        `${note} Pairs need ${data.min_meetings} or more matches. With filters on, one player who fits is enough.`,
      ],
      playersOf: ({ players: pair = [] }) => pair,
      pick: (gender) => matchUps(id, data[gender]).map((pair) => pairItem(pair, line(pair), gender, players)),
    });
  });
  return el("div", { className: "match-ups" }, [listTabs(genderSwitch(), lists, { head }).element]);
}
