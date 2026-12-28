// What the search boxes find, and in what order: players, countries, leagues and events.
// Pure functions with no page code, so they can be tested (site-search.test.ts).
//
// Every name is made plain once ("Truls MÖREGÅRDH" -> "truls moregardh"). A search then only
// compares texts, which is quick enough to do for all of them at every letter.

import type { AboutEvent, Gender, PlayerEntry } from "@/data/types";
import { countOf, formatDates, formatPlace, plainText, titleCase } from "@/lib/format";
import { leagueOf } from "./leagues";

/** How well the best hit of a group fits. Lower is better. It decides which group comes first. */
const EXACT = 0;
const START = 1;
const ELSEWHERE = 2;

/** Everything found, best first, and how well the best one fits. */
interface Hits<T> {
  fit: number;
  items: T[];
}

const NO_HITS: Hits<never> = { fit: ELSEWHERE, items: [] };

/** "Men's World Cup" -> "mens", "world", "cup". */
const wordsOf = (text: string): string[] =>
  plainText(text)
    .replace(/['’]/g, "")
    .split(/[^\p{L}\p{N}]+/u)
    .filter(Boolean);

// ---------- Players ----------

interface IndexedPlayer {
  player: PlayerEntry;
  name: string;
  haystack: string;
}
type PlayerIndex = readonly IndexedPlayer[];

export const indexPlayers = (players: readonly PlayerEntry[]): PlayerIndex =>
  players.map((player) => ({
    player,
    name: plainText(player.name),
    haystack: plainText(`${player.name} ${player.org ?? ""} ${player.country}`),
  }));

/**
 * Every word is in the name or the country. First the names that start with the text, then
 * those with a word that does, then the rest. Equal ones by rating.
 */
function playerHits(index: PlayerIndex, text: string, gender: Gender | null): Hits<PlayerEntry> {
  const words = plainText(text).split(/\s+/).filter(Boolean);
  if (words.length === 0) return NO_HITS;
  const query = words.join(" ");
  const placeOf = (name: string): number => {
    if (name.startsWith(query)) return 0;
    return name.includes(` ${query}`) ? 1 : 2;
  };
  const found = index
    .filter(({ player, haystack }) => {
      if (gender !== null && player.gender !== gender) return false;
      return words.every((word) => haystack.includes(word));
    })
    .map(({ player, name }) => ({ player, name, place: placeOf(name) }))
    .sort((a, b) => a.place - b.place || b.player.rating - a.player.rating);
  const [best] = found;
  if (!best) return NO_HITS;
  const start = best.place < 2 ? START : ELSEWHERE;
  return {
    fit: found.some(({ name }) => name === query) ? EXACT : start,
    items: found.map(({ player }) => player),
  };
}

export function findPlayers(
  index: PlayerIndex,
  text: string,
  most: number,
  gender: Gender | null = null,
): PlayerEntry[] {
  return playerHits(index, text, gender).items.slice(0, most);
}

// ---------- Countries, leagues and events ----------

/** Something with a name, and more words that find it. */
interface Entry<T> {
  item: T;
  /** The whole search is one of these: an exact hit. */
  names: string[];
  /** The words of the names and the like, with a space before and after each, so " mac" is the start of a word. */
  text: string;
  /** The words of a description, in the same way. A hit only there comes last. */
  about: string;
}

const spaced = (words: string[]): string => ` ${words.join(" ")} `;

function entryOf<T>(item: T, names: string[], more: (string | null)[] = [], about = ""): Entry<T> {
  const words = wordsOf([...names, ...more].join(" "));
  // "24" finds 2024.
  const shortYears = words.filter((word) => /^20\d\d$/.test(word)).map((year) => year.slice(2));
  return {
    item,
    names: names.map((name) => wordsOf(name).join(" ")),
    text: spaced([...words, ...shortYears]),
    about: spaced(wordsOf(about)),
  };
}

/** The start of a word. "olympics" also finds "Olympic Games". */
const startOf = (word: string): string => ` ${word.length > 4 ? word.replace(/s$/, "") : word}`;

/**
 * Every word of the search starts a word of the entry, in any order. Whole words come before
 * the start of longer ones: "champions" finds the Champions before the Championships. Equal
 * hits stay in the order of the index.
 */
function entryHits<T>(index: readonly Entry<T>[], text: string): Hits<T> {
  const words = wordsOf(text);
  if (words.length === 0) return NO_HITS;
  const query = words.join(" ");
  const starts = words.map(startOf);
  const fitOf = (names: string[]): number => {
    if (names.includes(query)) return EXACT;
    return names.some((name) => name.startsWith(query)) ? START : ELSEWHERE;
  };
  const placeOf = (entry: Entry<T>): number => {
    if (entry.names.includes(query)) return 0;
    if (words.every((word) => entry.text.includes(` ${word} `))) return 1;
    return starts.every((start) => entry.text.includes(start)) ? 2 : 3;
  };
  const found = index.filter((entry) =>
    starts.every((start) => entry.text.includes(start) || entry.about.includes(start)),
  );
  return {
    fit: Math.min(ELSEWHERE, ...found.map(({ names }) => fitOf(names))),
    items: found
      .map((entry) => ({ item: entry.item, place: placeOf(entry) }))
      .sort((a, b) => a.place - b.place)
      .map(({ item }) => item),
  };
}

export interface CountryHit {
  /** Organisation code, e.g. "JPN". */
  org: string;
  /** As in the data, in capitals. */
  country: string;
  flag_url: string | null;
  /** On the usual lists of the Ratings page: active, with 5 or more matches. */
  active: number;
  /** Everyone from there. */
  all: number;
}

/** Other names people type. The data has one name per country. */
const ALSO_CALLED: Record<string, string[]> = {
  CZE: ["Czechia"],
  GBR: ["UK", "United Kingdom"],
  KOR: ["South Korea"],
  MAC: ["Macau"],
  NED: ["Holland"],
  PRK: ["North Korea"],
  TPE: ["Taiwan"],
  TUR: ["Turkey"],
};

/** The value most of them have. */
function mostCommon(values: string[]): string {
  const counts = new Map<string, number>();
  for (const value of values) counts.set(value, (counts.get(value) ?? 0) + 1);
  return [...counts].sort((a, b) => b[1] - a[1])[0]?.[0] ?? "";
}

/** Most active players first. */
export function indexCountries(players: readonly PlayerEntry[]): Entry<CountryHit>[] {
  const byOrg = new Map<string, PlayerEntry[]>();
  for (const player of players) {
    if (!player.org) continue;
    const known = byOrg.get(player.org);
    if (known) known.push(player);
    else byOrg.set(player.org, [player]);
  }
  return [...byOrg]
    .map(([org, own]) => ({
      org,
      // Now and then a player has something else there, such as the name of a team.
      country: mostCommon(own.map(({ country }) => country)),
      flag_url: own[0]?.flag_url ?? null,
      active: own.filter(({ defaultRank }) => defaultRank != null).length,
      all: own.length,
    }))
    .sort((a, b) => b.active - a.active || b.all - a.all)
    .map((hit) => entryOf(hit, [hit.country, hit.org, ...(ALSO_CALLED[hit.org] ?? [])]));
}

/** "1,620 active players", or how many there are when none is active. */
export function countryDetail({ active, all }: CountryHit): string {
  if (active > 0) return countOf(active, "active player", "active players");
  return `${countOf(all, "player", "players")}, none active`;
}

/** "tleague" finds the T.League too. */
const withoutDots = (name: string): string => name.replaceAll(".", "");

export interface LeagueHit {
  name: string;
  detail: string;
  /** As in leagues.ts: null is a globe. */
  flag: string | null;
  league: string;
  /** Without one it is the whole league. */
  competition?: string;
}

/** Every league, and every competition inside one. Most players in its events first. */
export function indexLeagues(events: readonly AboutEvent[]): Entry<LeagueHit>[] {
  const inside = new Map<string, Set<string>>();
  for (const { league: source, competition } of events) {
    const { name } = leagueOf(source);
    inside.set(name, (inside.get(name) ?? new Set()).add(competition));
  }
  const rows = new Map<string, { hit: LeagueHit; size: number }>();
  const add = (hit: LeagueHit, { men, women }: AboutEvent): void => {
    const key = `${hit.league}|${hit.competition ?? ""}`;
    const row = rows.get(key) ?? { hit, size: 0 };
    row.size += men + women;
    rows.set(key, row);
  };
  for (const event of events) {
    const { competition } = event;
    const { name: league, about, flag } = leagueOf(event.league);
    // One of the same name says what it is. The others say which league they are in.
    add({ name: competition, detail: competition === league ? about : league, flag, league, competition }, event);
    // A league with one competition, or with one of its own name, would be there twice.
    const competitions = inside.get(league);
    if (competitions && competitions.size > 1 && !competitions.has(league)) {
      add({ name: league, detail: about, flag, league }, event);
    }
  }
  return [...rows.values()]
    .sort((a, b) => b.size - a.size)
    .map(({ hit }) => entryOf(hit, [hit.name], [hit.league, withoutDots(hit.name)], hit.detail));
}

export interface EventHit {
  event_sk: string;
  name: string;
  detail: string;
  flag: string | null;
}

/** Every event and league season, newest first. */
export function indexEvents(events: readonly AboutEvent[]): Entry<EventHit>[] {
  return [...events]
    .sort((a, b) => b.start.localeCompare(a.start) || a.name.localeCompare(b.name))
    .map((event) => {
      const { event_sk, name, competition, start, end, city, country, iso, men, women } = event;
      const league = leagueOf(event.league);
      const place = formatPlace(city, country);
      const onlyOne = men > 0 ? "Men" : "Women";
      const gender = league.gendersApart && (men === 0 || women === 0) ? onlyOne : null;
      // "TTBL 2025-2026" alone does not say that it is the Bundesliga, for men.
      const kind = name.includes(competition) ? null : competition;
      // A season has no city, and its flag says the country.
      const detail = [kind, gender, formatDates(start, end), city && place].filter(Boolean).join(" · ");
      const years = `${start.slice(0, 4)} ${end.slice(0, 4)}`;
      return entryOf(
        { event_sk, name, detail, flag: iso ?? league.flag },
        [name],
        [competition, withoutDots(competition), league.name, place, gender, years],
      );
    });
}

// ---------- All together ----------

/** A part that is not there yet is left out. */
export interface SiteIndex {
  players?: PlayerIndex;
  countries?: readonly Entry<CountryHit>[];
  leagues?: readonly Entry<LeagueHit>[];
  events?: readonly Entry<EventHit>[];
}

export type SiteGroup =
  | { kind: "players"; items: PlayerEntry[] }
  | { kind: "countries"; items: CountryHit[] }
  | { kind: "leagues"; items: LeagueHit[] }
  | { kind: "events"; items: EventHit[] };

/** Lines per group, so it stays one calm list. */
const MOST = { players: 5, countries: 2, leagues: 3, events: 4 };
/** Lines of a group that is alone. */
const MOST_ALONE = 8;

/**
 * The groups with a hit. The one with the best hit comes first: a whole name (or the code of a
 * country), then the start of a name, then the rest. Equal ones keep the usual order.
 */
export function searchSite(index: SiteIndex, text: string): SiteGroup[] {
  const found = [
    { kind: "players", ...playerHits(index.players ?? [], text, null) },
    { kind: "countries", ...entryHits(index.countries ?? [], text) },
    { kind: "leagues", ...entryHits(index.leagues ?? [], text) },
    { kind: "events", ...entryHits(index.events ?? [], text) },
  ] satisfies (SiteGroup & { fit: number })[];
  const groups = found.filter(({ items }) => items.length > 0).sort((a, b) => a.fit - b.fit);
  return groups.map(
    ({ kind, items }) => ({ kind, items: items.slice(0, groups.length === 1 ? MOST_ALONE : MOST[kind]) }) as SiteGroup,
  );
}

/** The name of a country as the pages write it. */
export const countryName = ({ country }: CountryHit): string => titleCase(country);
