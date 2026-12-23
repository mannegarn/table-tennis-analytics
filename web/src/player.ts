// Player details page (player.html?player=<sk>): numbers, rating chart, win
// rates, stand-out match-ups, opponents and every match.
//
// Opened in a new tab from the pop-up and the head to head cards. Without a
// player in the address (the Players tab) it shows a search box and the top 10s. All sums: src/player-record.ts.

import "./styles/base.css";
import "./styles/h2h.css";
import "./styles/player.css";
import "./styles/tt-theme.css";

import type { RatingChart } from "./chart";
import { allPlayers, h2hUrl, loadHistory, loadLeaderboard, playerUrl } from "./data";
import { el } from "./dom";
import {
  byLeague,
  byRound,
  byTeam,
  highlights,
  MAX_UPSET_RD,
  MIN_MEETINGS,
  opponents,
  played,
  roundName,
  topOpponents,
  type Opponent,
  type RateRow,
} from "./player-record";
import {
  avatar,
  flag,
  formatDate,
  formatPercent,
  formatRating,
  formatRatingWhole,
  formText,
  keepPlaceholdersInTheme,
  styleBadge,
  titleCase,
  traits,
} from "./player-ui";
import { orderButton, scrollBox } from "./scroll-table";
import { createPlayerSearch } from "./search";
import { errorNotice, loadingMessage, mountShell } from "./shell";
import { onThemeChange } from "./theme";
import type { Gender, HistoryPoint, LeaderboardData, PlayerEntry } from "./types";

const TOP_OPPONENTS = 5;
/** Players per list when no player is chosen. */
const TOP_PLAYERS = 10;

type Players = Map<string, PlayerEntry>;

const oneDecimal = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

function panel(title: string, className: string, children: (Node | null)[]): HTMLElement {
  return el("section", { className: `pl-panel panel ${className}`.trim() }, [el("h2", { text: title }), ...children]);
}

// ---------- Header ----------

function tile(label: string, value: string, note: string): HTMLElement {
  return el("div", { className: "pl-tile" }, [
    el("span", { className: "pl-tile-label", text: label }),
    el("strong", { className: "num", text: value }),
    el("span", { className: "pl-tile-note", text: note }),
  ]);
}

function hero(player: PlayerEntry, trendDays: number): HTMLElement {
  const country = titleCase(player.country);
  const where = [player.org && player.org !== player.country ? `${country} · ${player.org}` : country];
  if (player.age !== null) where.push(`Age ${player.age}`);
  const traitText = traits(player);
  const list = player.gender === "men" ? "Men" : "Women";
  const ranked = player.defaultRank != null;

  return el("section", { className: "table-hero" }, [
    el("div", { className: "pl-id" }, [
      avatar(player, player.gender, 112),
      el("div", { className: "pl-who" }, [
        el("h1", {}, [document.createTextNode(player.name), styleBadge(player)]),
        el("p", { className: "pl-where" }, [flag(player), el("span", { text: where.join(" · ") })]),
        traitText ? el("p", { className: "pl-traits", text: traitText }) : null,
        el("p", { className: "pl-links" }, [
          el("a", { text: "Head to head", attrs: { href: h2hUrl(player.player_sk) } }),
          el("a", { text: "Find a player", attrs: { href: playerUrl() } }),
        ]),
      ]),
    ]),
    el("div", { className: "controls pl-score" }, [
      tile("Rating", formatRating(player.rating), `±${Math.round(player.rd)}`),
      tile("Rank", ranked ? `#${player.defaultRank}` : "None", ranked ? `${list}, active players` : "Inactive or under 5 matches"),
      tile("Peak", formatRating(player.peak_rating), formatDate(player.peak_date)),
      tile("Win %", `${formatPercent(player.win_pct)}%`, `${player.wins} W / ${player.losses} L`),
      tile("Matches", player.matches.toLocaleString("en-GB"), `Latest ${formatDate(player.last_match_date)}`),
      tile("Form", formText(player.trend).text, `Last ${trendDays} days`),
    ]),
  ]);
}

// ---------- Win rates ----------

function rateList(rows: RateRow[]): HTMLElement {
  return el(
    "ul",
    { className: "rate-list" },
    rows.map((row) => {
      const total = played(row);
      const percent = total > 0 ? (100 * row.wins) / total : 0;
      const fill = el("i");
      fill.style.width = `${percent}%`;
      return el("li", {}, [
        el("span", { className: "rate-label", text: row.label }),
        el("span", { className: "rate-pct num", text: total > 0 ? `${formatPercent(percent)}%` : "–" }),
        el("span", { className: "rate-bar", attrs: { "aria-hidden": "true" } }, [fill]),
        el("span", {
          className: "rate-note",
          text: [`${row.wins} W`, row.draws > 0 ? `${row.draws} D` : null, `${row.losses} L`].filter(Boolean).join(" / "),
        }),
      ]);
    }),
  );
}

/** Only this player's own singles matches. */
function singlesRates(points: HistoryPoint[]): HTMLElement | null {
  const leagues = byLeague(points);
  const rounds = byRound(points);
  if (leagues.length === 0) return null;
  const inTeams = points.some((p) => p.team);
  const lead = "This player's own singles matches.";
  return panel("Singles win rate", "", [
    el("p", { className: "pl-lead", text: inTeams ? `${lead} Those played in team events count too.` : lead }),
    el("div", { className: "pl-pair" }, [
      el("div", {}, [el("h3", { text: "By competition" }), rateList(leagues)]),
      rounds.length > 0
        ? el("div", {}, [el("h3", { text: inTeams ? "By round, without team events" : "By round" }), rateList(rounds)])
        : null,
    ]),
  ]);
}

/** Own singles in team events (purple) next to the team's result (orange). */
function teamRates(points: HistoryPoint[]): HTMLElement | null {
  const { own, team, unknown } = byTeam(points);
  if (own.length === 0) return null;
  const column = (kind: "own" | "team", title: string, note: string, rows: RateRow[]): HTMLElement =>
    el("div", { className: `rates-${kind}` }, [
      el("h3", { className: "rate-key", text: title }),
      el("p", { className: "rate-about", text: note }),
      rateList(rows),
    ]);
  const notes = [
    "A player can win their own match while the team loses. Team result only covers team matches this player played singles in, and counts each one once.",
    team.some((row) => row.draws > 0) ? "A draw (D) does not count as a win." : null,
    unknown > 0 ? `The team result is not known for ${unknown} team ${unknown === 1 ? "match" : "matches"}.` : null,
  ];
  return panel("Win rate in team events", "team-rates", [
    el("div", { className: "pl-pair" }, [
      column("own", "Own singles matches", "Did this player win their match?", own),
      column("team", "Team result", "Did the team win the whole match?", team),
    ]),
    el("p", { className: "pl-hint", text: notes.filter(Boolean).join(" ") }),
  ]);
}

// ---------- Opponents ----------

function nameWithFlag(players: Players, sk: string, name: string): HTMLElement {
  const player = players.get(sk);
  return el("span", { className: "pl-name" }, [player ? flag(player) : null, el("span", { text: name })]);
}

/** "3-1" with the winner's sets first, e.g. "3–1". The history has the player's own first. */
function sets(point: HistoryPoint): string {
  const [own, other] = (point.score ?? "").split("-");
  if (!own || !other) return "";
  return point.result === "L" ? `${other}–${own}` : `${own}–${other}`;
}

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
    nameWithFlag(players, sk, name),
    el("strong", { className: "num", text: score }),
    el("span", { className: "matchup-detail", text: detail }),
    event ? el("span", { className: "matchup-detail", text: event }) : null,
  ]);
}

function matchups(players: Players, player: PlayerEntry, points: HistoryPoint[], list: Opponent[]): HTMLElement | null {
  const found = highlights(points, list);
  const record = (kind: "good" | "bad", title: string, o: Opponent | null): HTMLElement | null => {
    if (!o) return null;
    const expected =
      o.expected === null
        ? ""
        : `Glicko-2 expected ${oneDecimal.format(o.expected)}–${oneDecimal.format(o.wins + o.losses - o.expected)}`;
    return matchupCard(players, player, kind, title, o.sk, o.name, `${o.wins}–${o.losses}`, expected);
  };
  const single = (kind: "good" | "bad", title: string, p: HistoryPoint | null): HTMLElement | null => {
    if (!p) return null;
    const chance = `${Math.round((p.expected_win ?? 0) * 100)}% chance to win`;
    // Seen from this player's side, so their own sets come first here.
    const score = `${kind === "good" ? "Won" : "Lost"} ${(p.score ?? "").replace("-", "–")}`.trim();
    const detail = `${chance}, ${formatDate(p.date)}`;
    return matchupCard(players, player, kind, title, p.opponent_sk, p.opponent, score, detail, p.event);
  };
  const row = (cards: (HTMLElement | null)[]): HTMLElement | null =>
    cards.some((card) => card) ? el("div", { className: "matchup-row" }, cards) : null;

  const good = row([
    record("good", "Most dominant against", found.dominant),
    record("good", "Better than expected against", found.better),
    single("good", "Most surprising win", found.upsetWin),
  ]);
  const bad = row([
    record("bad", "Toughest opponent", found.toughest),
    record("bad", "Worse than expected against", found.worse),
    single("bad", "Most surprising loss", found.upsetLoss),
  ]);
  if (!good && !bad) return null;
  return panel("Stand-out match-ups", "", [
    good,
    bad,
    el("p", {
      className: "pl-hint",
      text: `Records are against opponents met ${MIN_MEETINGS} or more times. The surprising win and loss have a maximum RD of ${MAX_UPSET_RD} for both players.`,
    }),
  ]);
}

function opponentLists(players: Players, player: PlayerEntry, list: Opponent[]): HTMLElement | null {
  const column = (title: string, by: "matches" | "wins" | "losses"): HTMLElement | null => {
    const top = topOpponents(list, by, TOP_OPPONENTS);
    if (top.length === 0) return null;
    return el("div", {}, [
      el("h3", { text: title }),
      el(
        "ol",
        { className: "rival-list" },
        top.map((o) =>
          el("li", {}, [
            el("a", { attrs: { href: h2hUrl(player.player_sk, o.sk) } }, [
              nameWithFlag(players, o.sk, o.name),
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
  if (columns.length === 0) return null;
  return panel("Opponents", "", [
    el("div", { className: "rival-columns" }, columns),
    el("p", { className: "pl-hint", text: "Opponents met at least twice. Open one to see their matches." }),
  ]);
}

// ---------- All matches ----------

function matchRow(players: Players, player: PlayerEntry, point: HistoryPoint): HTMLElement {
  const own = el("b", { text: player.name });
  const other = el("a", { attrs: { href: playerUrl(point.opponent_sk) } }, [
    nameWithFlag(players, point.opponent_sk, point.opponent),
  ]);
  const [winner, loser] = point.result === "L" ? [other, own] : [own, other];
  const outcome = { W: "Won", L: "Lost", D: "No winner recorded" }[point.result];
  // Without a winner the two name columns say nothing about who won, so say it here.
  const note = [roundName(point.round), point.result === "D" ? outcome : null].filter(Boolean).join(" · ");
  return el("tr", {}, [
    el("td", { className: "m-result" }, [
      el("span", {
        className: `m-badge result-${point.result}`,
        text: point.result === "D" ? "–" : point.result,
        attrs: { role: "img", "aria-label": outcome, title: outcome },
      }),
    ]),
    el("td", { className: "m-date", text: formatDate(point.date) }),
    el("td", { className: "m-winner" }, [winner]),
    el("td", { className: "m-loser" }, [loser]),
    el("td", { className: "m-sets num", text: sets(point) }),
    el("td", { className: "m-event" }, [
      el("span", { text: point.event }),
      note ? el("small", { text: note }) : null,
    ]),
  ]);
}

function allMatches(players: Players, player: PlayerEntry, points: HistoryPoint[]): HTMLElement {
  const count = points.length;
  // The history is oldest first. The newest match goes on top, unless the
  // address asks for first to last.
  const address = new URL(location.href);
  const firstToLast = address.searchParams.get("order") === "first";
  const body = el(
    "tbody",
    {},
    (firstToLast ? points : [...points].reverse()).map((p) => matchRow(players, player, p)),
  );
  const heading = (text: string): HTMLElement => el("th", { text, attrs: { scope: "col" } });
  const table = el("table", {}, [
    el("thead", {}, [
      el("tr", {}, [heading("Result"), heading("Date"), heading("Winner"), heading("Loser"), heading("Sets"), heading("Event")]),
    ]),
    body,
  ]);
  const box = scrollBox(table, "All rated matches");
  const order = orderButton(firstToLast, (first) => {
    body.append(...[...body.children].reverse()); // Moves the rows, so nothing loads again.
    box.scrollTop = 0;
    if (first) address.searchParams.set("order", "first");
    else address.searchParams.delete("order");
    history.replaceState(history.state, "", address);
  });
  return el("section", { className: "pl-panel panel pl-matches" }, [
    el("div", { className: "pl-matches-head" }, [
      el("h2", { text: count === 1 ? "1 rated match" : `All ${count} rated matches` }),
      count > 1 ? order : null,
    ]),
    box,
  ]);
}

// ---------- Page ----------

function details(players: Players, player: PlayerEntry, points: HistoryPoint[]): HTMLElement[] {
  const list = opponents(points);
  return [
    singlesRates(points),
    teamRates(points),
    matchups(players, player, points, list),
    opponentLists(players, player, list),
    allMatches(players, player, points),
  ].filter((part) => part !== null);
}

function showPlayer(app: HTMLElement, data: LeaderboardData, players: Players, player: PlayerEntry): void {
  document.title = `${player.name} · PingPongStats`;
  const canvas = el("div", { className: "chart" });
  const status = el("div", { className: "status", attrs: { "aria-live": "polite" } });
  const chartPanel = el("section", { className: "chart-panel panel", attrs: { "aria-label": "Rating after every match" } }, [
    canvas,
    status,
    el("p", { className: "chart-hint", text: "To zoom, drag the slider under the chart or hold Ctrl and scroll." }),
  ]);
  const rest = el("div");
  app.replaceChildren(hero(player, data.trend_days), chartPanel, rest);

  let chart: RatingChart | null = null;
  async function load(): Promise<void> {
    status.replaceChildren(el("span", { text: "Loading matches…" }));
    try {
      const chartModule = import("./chart");
      chartModule.catch(() => undefined); // Handled below, once the matches are in.
      const { points } = await loadHistory(player.player_sk);
      // The lists do not wait for the chart code, which is the largest download.
      rest.replaceChildren(...details(players, player, points));
      const { RatingChart } = await chartModule;
      if (!chart) {
        chart = new RatingChart(canvas);
        onThemeChange(() => chart?.refreshTheme());
      }
      chart.show([{ player, points }]);
      status.replaceChildren();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      const retry = el("button", { className: "btn", text: "Try again", attrs: { type: "button" } });
      retry.addEventListener("click", () => void load());
      status.replaceChildren(el("span", { text: message }), retry);
    }
  }
  void load();
}

function topPlayers(entries: PlayerEntry[], gender: Gender): HTMLElement {
  const top = entries.filter((p) => p.gender === gender && p.defaultRank != null).slice(0, TOP_PLAYERS);
  return el("div", {}, [
    el("h3", { text: gender === "men" ? "Top men" : "Top women" }),
    el(
      "ol",
      { className: "rival-list" },
      top.map((p) =>
        el("li", {}, [
          el("a", { className: "top-player", attrs: { href: playerUrl(p.player_sk) } }, [
            el("span", { className: "num", text: String(p.defaultRank) }),
            avatar(p, p.gender, 36),
            el("span", { className: "pl-name" }, [flag(p), el("span", { text: p.name })]),
            el("strong", { className: "num", text: formatRatingWhole(p.rating) }),
          ]),
        ]),
      ),
    ),
  ]);
}

/** No player in the address, or one that is not listed. */
function showSearch(app: HTMLElement, entries: PlayerEntry[], unknown: boolean): void {
  const search = createPlayerSearch(entries, (player) => location.assign(playerUrl(player.player_sk)));
  app.replaceChildren(
    el("section", { className: "table-hero" }, [
      el("h1", { text: "Players" }),
      el("p", {
        className: "lead",
        text: unknown ? "That player is not on the list. Search for another one." : "Search for a player to see their matches.",
      }),
      search.element,
    ]),
    panel("Top rated players", "", [
      el("div", { className: "pl-pair" }, [topPlayers(entries, "men"), topPlayers(entries, "women")]),
    ]),
  );
}

function start(): void {
  mountShell("players");
  const app = document.querySelector<HTMLElement>("#app");
  if (!app) return;
  keepPlaceholdersInTheme(app);

  async function load(): Promise<void> {
    if (!app) return;
    app.replaceChildren(loadingMessage("Loading player…"));
    const sk = new URLSearchParams(location.search).get("player");
    // The largest download. Started now, it arrives together with the data.
    if (sk) import("./chart").catch(() => undefined);
    try {
      const data = await loadLeaderboard();
      const entries = allPlayers(data);
      const players: Players = new Map(entries.map((p) => [p.player_sk, p]));
      const player = sk ? players.get(sk) : undefined;
      app.classList.toggle("player-page", player !== undefined);
      if (player) showPlayer(app, data, players, player);
      else showSearch(app, entries, sk !== null);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      app.replaceChildren(errorNotice(message, () => void load()));
    }
  }

  void load();
}

start();
