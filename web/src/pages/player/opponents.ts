// Who a player met: the stand-out match-ups, and the most met opponents.

import { infoHint, infoPanel } from "@/components/info-panel";
import { oddsText } from "@/components/match-odds";
import type { Panel } from "@/components/page-tabs";
import { nameWithFlag } from "@/components/player-ui";
import type { HistoryPoint, PlayerEntry, Players } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatExpected, formatScore } from "@/lib/format";
import { h2hUrl } from "@/lib/links";
import { type Opponent, topOpponents } from "@/stats/opponents";
import { MAX_SURE_RD } from "@/stats/players";
import { highlights, MIN_MEETINGS } from "./player-record";

const TOP_OPPONENTS = 5;

function matchupCard(
  players: Players,
  player: PlayerEntry,
  kind: "good" | "bad",
  title: string,
  sk: string,
  name: string,
  score: string,
  detail: string,
  event = "",
): HTMLElement {
  return el("a", { className: `matchup ${kind}`, attrs: { href: h2hUrl(player.player_sk, sk) } }, [
    el("span", { className: "matchup-title", text: title }),
    nameWithFlag(name, players.get(sk)),
    el("strong", { className: "num", text: score }),
    el("span", { className: "matchup-detail", text: detail }),
    event ? el("span", { className: "matchup-detail", text: event }) : null,
  ]);
}

/** Six cards: the good ones on top, the bad ones below. */
export function matchups(players: Players, player: PlayerEntry, points: HistoryPoint[], list: Opponent[]): Panel {
  const found = highlights(points, list);
  if (!Object.values(found).some((one) => one)) return null;
  return () => {
    const record = (kind: "good" | "bad", title: string, o: Opponent | null): HTMLElement | null => {
      if (!o) return null;
      const expected =
        o.expected === null ? "" : `Expected ${formatExpected(o.expected, o.wins + o.losses - o.expected)}`;
      return matchupCard(players, player, kind, title, o.sk, o.name, `${o.wins}–${o.losses}`, expected);
    };
    const single = (kind: "good" | "bad", title: string, p: HistoryPoint | null): HTMLElement | null => {
      if (!p) return null;
      const odds = oddsText({ before: p.before, chance: p.expected_win });
      // Seen from this player's side, so their own sets come first here.
      const score = `${kind === "good" ? "Won" : "Lost"} ${formatScore(p.score)}`.trim();
      const when = `${formatDate(p.date)}, ${p.event}`;
      return matchupCard(players, player, kind, title, p.opponent_sk, p.opponent, score, odds, when);
    };
    const row = (cards: (HTMLElement | null)[]): HTMLElement | null =>
      cards.some((card) => card) ? el("div", { className: "matchup-row" }, cards) : null;

    const good = row([
      record("good", "Most one-sided match-up", found.dominant),
      record("good", "Better than expected against", found.better),
      single("good", "Most surprising win", found.upsetWin),
    ]);
    const bad = row([
      record("bad", "Toughest opponent", found.toughest),
      record("bad", "Worse than expected against", found.worse),
      single("bad", "Most surprising loss", found.upsetLoss),
    ]);
    return infoPanel("Stand-out match-ups", [
      good,
      bad,
      infoHint(
        `Records are against opponents met ${MIN_MEETINGS} or more times. Expected is from the win chances before each match. For the surprising win and loss, both ratings had a ± of ${MAX_SURE_RD} or less.`,
      ),
    ]);
  };
}

/** Who they met, beat and lost to most. */
export function opponentLists(players: Players, player: PlayerEntry, list: Opponent[]): Panel {
  if (topOpponents(list, "matches", 1).length === 0) return null;
  return () => {
    const column = (title: string, by: "matches" | "wins" | "losses"): HTMLElement | null => {
      const top = topOpponents(list, by, TOP_OPPONENTS);
      if (top.length === 0) return null;
      return el("div", {}, [
        el("h3", { text: title }),
        el(
          "ol",
          { className: "link-list" },
          top.map((o) =>
            el("li", {}, [
              el("a", { attrs: { href: h2hUrl(player.player_sk, o.sk) } }, [
                nameWithFlag(o.name, players.get(o.sk)),
                el("strong", { className: "num", text: String(o[by]) }),
                el("span", { className: "rival-record", text: `${o.wins} W / ${o.losses} L` }),
              ]),
            ]),
          ),
        ),
      ]);
    };
    const columns = [
      column("Most matches", "matches"),
      column("Most wins", "wins"),
      column("Most losses", "losses"),
    ].filter((c) => c !== null);
    return infoPanel("Opponents", [
      el("div", { className: "rival-columns" }, columns),
      infoHint("Opponents met at least twice. Open one to see their matches."),
    ]);
  };
}
