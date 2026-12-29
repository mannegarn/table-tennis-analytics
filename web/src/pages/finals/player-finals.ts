// The finals of one player, won and lost, newest first.

import { factRow } from "@/components/fact-rows";
import { heroTile, infoHint, infoPanel } from "@/components/info-panel";
import { withMedal } from "@/components/medal";
import { avatar, detailsLink } from "@/components/player-ui";
import type { Final, FinalsData } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDay, formatMonth, formatPercent, formatScore, formatWhole } from "@/lib/format";
import { finalsUrl, h2hUrl, playerUrl } from "@/lib/links";
import { byYear } from "./tally";

type Person = FinalsData["players"][string];

export function playerFinals(data: FinalsData, player: Person, finals: Final[]): HTMLElement[] {
  const sk = player.player_sk;
  const won = finals.filter((final) => final.winner === sk).length;

  const share = (count: number): string => formatPercent((100 * count) / finals.length);

  /** The opponent, the event, and the sets with this player's own first. */
  const row = ({ winner, loser, score, event, date, gender }: Final): HTMLElement | null => {
    const isWon = winner === sk;
    const opponent = data.players[isWon ? loser : winner];
    if (!opponent) return null;
    return factRow(
      {
        player: opponent,
        gender,
        value: `${isWon ? "Won" : "Lost"} ${formatScore(score, !isWon)}`.trim(),
        // Behind the event: the name on the line is the opponent.
        line: withMedal(el("span", {}, [el("span", { text: event })]), isWon ? "gold" : "silver"),
        notes: [formatDay(date)],
      },
      h2hUrl(sk, opponent.player_sk),
      isWon ? "is-won" : "is-lost",
    );
  };

  const year = ([name, list]: [string, Final[]]): HTMLElement => {
    const wins = list.filter((final) => final.winner === sk).length;
    return el("section", { className: "finals-year" }, [
      el("h3", { text: `${name}: ${wins} won, ${list.length - wins} lost` }),
      el(
        "ol",
        { className: "link-list" },
        list.map((final) => el("li", {}, [row(final)])),
      ),
    ]);
  };

  return [
    el("section", { className: "table-hero" }, [
      el("div", { className: "finals-who" }, [
        avatar(player, finals[0]?.gender ?? "men", 76),
        el("div", { className: "finals-name" }, [
          el("h1", { text: `Finals of ${player.name}` }),
          detailsLink(player.name, playerUrl(sk)),
        ]),
      ]),
      el("div", { className: "controls hero-tiles" }, [
        heroTile({
          label: "Finals",
          value: formatWhole(finals.length),
          note: `Since ${formatMonth(data.from)}`,
        }),
        heroTile({ label: "Won", value: formatWhole(won), note: share(won) }),
        heroTile({ label: "Lost", value: formatWhole(finals.length - won), note: share(finals.length - won) }),
      ]),
    ]),
    infoPanel("Every final", [
      ...byYear(finals).map(year),
      infoHint("Open a final to compare the two players. Walkovers and unfinished finals do not count."),
      el("p", { className: "finals-all" }, [
        el("a", { text: "Everyone's finals, and who won the most", attrs: { href: finalsUrl() } }),
      ]),
    ]),
  ];
}
