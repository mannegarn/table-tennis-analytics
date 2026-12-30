// Adds up, lists and searches the events in about.json, for the About and the Events page.
// Pure functions with no page code, so they can be tested (events-view.test.ts).

import type { AboutEvent } from "@/data/types";
import { countOf, formatPlace, plainText } from "@/lib/format";
import { type League, leagueOf } from "./leagues";
import { SHOWS, type Show } from "./players";

/** One line of the table: a league, or one competition inside it. */
export interface Coverage {
  /** "2021 to 2026", or "2021/22 to 2026/27" for a league. */
  covers: string;
  /** "men from 2022/23" when men and women do not start together, else null. */
  laterStart: string | null;
  seasons: number;
  events: number;
  men: number;
  women: number;
  total: number;
}

export interface LeagueCoverage extends Coverage {
  league: League;
  /** Most matches first. */
  competitions: (Coverage & { name: string })[];
}

/** The season a date falls in, e.g. "2021/22". A season starts in July. */
export function seasonOf(date: string): string {
  const year = Number(date.slice(0, 4));
  const first = Number(date.slice(5, 7)) >= 7 ? year : year - 1;
  return `${first}/${String((first + 1) % 100).padStart(2, "0")}`;
}

function isSplitGenderEvent(e: AboutEvent, league: League): boolean {
  if (!league.gendersApart) return false;
  if (league.combinedSources?.includes(e.league)) return false;
  return e.men === 0 || e.women === 0;
}

function coverageOf(events: readonly AboutEvent[], league: League): Coverage {
  const period = (e: AboutEvent): string => (league.seasons.length > 0 ? seasonOf(e.start) : e.start.slice(0, 4));
  const first = (list: readonly AboutEvent[]): string | undefined => list.map(period).sort()[0];
  /** Men's and women's Bundesliga 2025/26 are two events in the data, but one season.
   *  Combined-gender events inside a gendersApart league (e.g. German National Championships)
   *  already hold both genders in one event, so each stays distinct even if two editions fall in the same season
   *  or only one gender has finished matches while an edition is live. */
  const count = (list: readonly AboutEvent[]): number => {
    if (!league.gendersApart) return list.length;
    const keys = new Set<string>();
    let combined = 0;
    for (const e of list) {
      if (isSplitGenderEvent(e, league)) keys.add(`${e.competition} ${seasonOf(e.start)}`);
      else combined += 1;
    }
    return keys.size + combined;
  };

  const periods = events.map(period).sort();
  const from = periods[0] ?? "";
  const to = periods.at(-1) ?? "";
  const men = first(events.filter((e) => e.men > 0));
  const women = first(events.filter((e) => e.women > 0));
  let laterStart: string | null = null;
  if (men && women && men !== women) laterStart = men > women ? `men from ${men}` : `women from ${women}`;

  const menMatches = events.reduce((sum, e) => sum + e.men, 0);
  const womenMatches = events.reduce((sum, e) => sum + e.women, 0);
  return {
    covers: from === to ? from : `${from} to ${to}`,
    laterStart,
    seasons: count(events.filter((e) => league.seasons.includes(e.competition))),
    events: count(events.filter((e) => !league.seasons.includes(e.competition))),
    men: menMatches,
    women: womenMatches,
    total: menMatches + womenMatches,
  };
}

function groupBy<K>(events: readonly AboutEvent[], key: (e: AboutEvent) => K): Map<K, AboutEvent[]> {
  const groups = new Map<K, AboutEvent[]>();
  for (const e of events) {
    const group = groups.get(key(e));
    if (group) group.push(e);
    else groups.set(key(e), [e]);
  }
  return groups;
}

/** One entry per league, most matches first. */
export function leagueCoverage(events: readonly AboutEvent[]): LeagueCoverage[] {
  return [...groupBy(events, (e) => leagueOf(e.league).name).values()]
    .flatMap((group) => {
      const league = leagueOf(group[0]?.league ?? "");
      const competitions = [...groupBy(group, (e) => e.competition)]
        .map(([name, list]) => ({ name, ...coverageOf(list, league) }))
        .sort((a, b) => b.total - a.total || a.name.localeCompare(b.name));
      return [{ league, competitions, ...coverageOf(group, league) }];
    })
    .sort((a, b) => b.total - a.total);
}

/** "250 events", "6 seasons" or "6 seasons, 6 events". */
export function countText(c: Pick<Coverage, "seasons" | "events">): string {
  const part = (n: number, word: string): string[] => (n === 0 ? [] : [countOf(n, word, `${word}s`)]);
  return [...part(c.seasons, "season"), ...part(c.events, "event")].join(", ");
}

// ---------- The searchable list ----------

export type ListingType = "event" | "season";

/** One line of the list. Men's and women's Bundesliga of one year are one line. */
export interface Listing {
  /** The event behind this line, or the men's and the women's one. */
  events: { event_sk: string; label: string }[];
  type: ListingType;
  name: string;
  league: string;
  competition: string;
  start: string;
  end: string;
  place: string;
  /** flagcdn code of the host country, or else of the league. */
  flag: string | null;
  men: number;
  women: number;
  /** Everything the search looks through, in plain letters. */
  searchText: string;
}

/** Every event and league season, newest first. */
export function listEvents(events: readonly AboutEvent[]): Listing[] {
  const competitionsByLeague = new Map<string, Set<string>>();
  for (const e of events) {
    const name = leagueOf(e.league).name;
    let set = competitionsByLeague.get(name);
    if (!set) {
      set = new Set();
      competitionsByLeague.set(name, set);
    }
    set.add(e.competition);
  }
  let single = 0;
  const groups = groupBy(events, (e) => {
    const league = leagueOf(e.league);
    // Single-gender splits collapse into one line per season; combined-gender events stand alone.
    return isSplitGenderEvent(e, league) ? `${league.name} ${e.competition} ${seasonOf(e.start)}` : `#${single++}`;
  });
  return [...groups.values()]
    .flatMap((group): Listing[] => {
      const [e] = group;
      if (!e) return [];
      const league = leagueOf(e.league);
      const type = league.seasons.includes(e.competition) ? "season" : "event";
      const oneGender = group.every((g) => isSplitGenderEvent(g, league));
      const name = type === "season" || oneGender ? `${e.competition} ${seasonOf(e.start)}` : e.name;
      const start = group.map((g) => g.start).sort()[0] ?? e.start;
      const end =
        group
          .map((g) => g.end)
          .sort()
          .at(-1) ?? e.end;
      const place = formatPlace(e.city, e.country);
      // A text that names several competitions would make a search for one find them all.
      const multiComp = (competitionsByLeague.get(league.name)?.size ?? 0) > 1 || league.seasons.length > 1;
      const about = multiComp ? "" : league.about;
      const words = [name, ...group.map((g) => g.name), e.competition, league.name, about, place];
      return [
        {
          // Men first, as everywhere.
          events: [...group]
            .sort((a, b) => b.men - a.men)
            .map((g) => ({ event_sk: g.event_sk, label: g.men > 0 ? "Men" : "Women" })),
          type,
          name,
          league: league.name,
          competition: e.competition,
          start,
          end,
          place,
          flag: e.iso ?? league.flag,
          men: group.reduce((sum, g) => sum + g.men, 0),
          women: group.reduce((sum, g) => sum + g.women, 0),
          searchText: plainText([...words, start.slice(0, 4), end.slice(0, 4)].join(" ")),
        },
      ];
    })
    .sort((a, b) => b.start.localeCompare(a.start) || a.name.localeCompare(b.name));
}

/** The first event to start and the last one to finish. League seasons do not count. */
export function firstAndLatest(list: readonly Listing[], latestMatch: string | null): [Listing, Listing] | null {
  const done = list.filter((l) => l.type === "event" && (latestMatch === null || l.end <= latestMatch));
  const first = [...done].sort((a, b) => a.start.localeCompare(b.start))[0];
  const latest = [...done].sort((a, b) => a.end.localeCompare(b.end)).at(-1);
  return first && latest ? [first, latest] : null;
}

export interface ListView {
  /** Only events with matches of the men, or of the women. */
  show: Show;
  query: string;
  type: ListingType | null;
  league: string | null;
  /** Only used together with a league. */
  competition: string | null;
  /** Oldest on top. Normally the newest is. */
  firstToLast: boolean;
}

/** The chosen tournament series. A league with one competition is a series of its own. */
export function seriesOf({ league, competition }: ListView, list: readonly Listing[]): string | null {
  if (competition !== null || league === null) return competition;
  const [only, ...more] = new Set(list.filter((l) => l.league === league).map((l) => l.competition));
  return more.length === 0 ? (only ?? null) : null;
}

/** Lines that match every word of the search and all the choices. The list comes in newest first. */
export function filterList(list: readonly Listing[], view: ListView): Listing[] {
  const words = plainText(view.query).split(/\s+/).filter(Boolean);
  const found = list.filter(
    (l) =>
      (view.show === "both" || l[view.show] > 0) &&
      (view.type === null || l.type === view.type) &&
      (view.league === null || l.league === view.league) &&
      (view.competition === null || l.competition === view.competition) &&
      words.every((w) => l.searchText.includes(w)),
  );
  return view.firstToLast ? found.reverse() : found;
}

/** With an end after the newest match in the data, more matches can come. */
export const inProgress = ({ end }: Pick<Listing, "end">, latestMatch: string | null): boolean =>
  latestMatch !== null && end > latestMatch;

/** What is still on comes first. The rest keeps its order. */
export function currentFirst(list: readonly Listing[], latestMatch: string | null): Listing[] {
  const isOn = (l: Listing): boolean => inProgress(l, latestMatch);
  return [...list.filter(isOn), ...list.filter((l) => !isOn(l))];
}

/** The view from the address bar. Values that are not in the data are dropped. */
export function viewFromQuery(search: string, list: readonly Listing[]): ListView {
  const params = new URLSearchParams(search);
  const type = params.get("type");
  const league = params.get("league");
  const wanted = params.get("in");
  const inLeague = list.filter((l) => l.league === league);
  // Until 2026-12-30 the WTT series were called "Feeder" and so on, without WTT. Those links still work.
  const competition = [wanted, `WTT ${wanted}`].find((name) => inLeague.some((l) => l.competition === name));
  return {
    show: SHOWS.find((show) => show === params.get("show")) ?? "both",
    query: params.get("q") ?? "",
    type: type === "event" || type === "season" ? type : null,
    league: inLeague.length > 0 ? league : null,
    competition: competition ?? null,
    firstToLast: params.get("order") === "first",
  };
}

/** The view as a query string without "?", empty for the default view. */
export function viewToQuery(view: ListView): string {
  const params = new URLSearchParams();
  if (view.show !== "both") params.set("show", view.show);
  if (view.query.trim()) params.set("q", view.query.trim());
  if (view.type) params.set("type", view.type);
  if (view.league) params.set("league", view.league);
  if (view.league && view.competition) params.set("in", view.competition);
  if (view.firstToLast) params.set("order", "first");
  return params.toString();
}
