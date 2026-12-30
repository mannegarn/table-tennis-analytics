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
    intro: "One player wins more than the ratings say.",
    order: "biggest surprise first",
    line: (pair) => `Expected ${formatExpected(pair.expected_a, pair.expected_b)}, ${chanceText(pair.chance ?? 1)}`,
    note:
      "“Expected” is the score you would get from the ratings before each match. “About 1 in 100” means: " +
      "if those ratings were right, a score like this comes up once in 100 such pairs. " +
      "With so many pairs, a few are on this list by luck.",
  },
  "one-sided": {
    label: "One-sided",
    intro: "The same player wins nearly every time.",
    order: "most one-sided first",
    line: (pair) => `${matches(pair)}, ${chanceText(pair.chance ?? 1)}`,
    note:
      "“About 1 in 1,000” means: if both players were equally good, the first one would do this well once in " +
      "1,000 such pairs. Many matches say more than a few, so 14–3 stands above 7–0.",
  },
};

function pairItem(pair: MatchUp, line: string, gender: Gender, players: Players): RankedItem {
  const [a, b] = [players.get(pair.a_sk), players.get(pair.b_sk)];
  return {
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

export function matchUpLists(data: SurprisesData, players: Players): HTMLElement {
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
      hints: [`${note} Only pairs with ${data.min_meetings} or more matches are counted.`],
      pick: (gender) => matchUps(id, data[gender]).map((pair) => pairItem(pair, line(pair), gender, players)),
    });
  });
  return el("div", { className: "match-ups" }, [listTabs(genderSwitch(), lists).element]);
}
