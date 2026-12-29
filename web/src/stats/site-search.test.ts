import { describe, expect, it } from "vitest";
import type { AboutEvent, PlayerEntry } from "@/data/types";
import {
  countryDetail,
  countryName,
  findPlayers,
  indexCountries,
  indexEvents,
  indexLeagues,
  indexPlayers,
  type SiteGroup,
  searchSite,
} from "./site-search";

function player(name: string, org: string, country: string, over: Partial<PlayerEntry> = {}): PlayerEntry {
  return { name, org, country, gender: "men", rating: 2000, defaultRank: 1, flag_url: null, ...over } as PlayerEntry;
}

function event(name: string, over: Partial<AboutEvent> = {}): AboutEvent {
  return {
    event_sk: name,
    name,
    league: "wtt",
    competition: "WTT Champions",
    start: "2024-09-09",
    end: "2024-09-15",
    city: null,
    country: null,
    iso: null,
    men: 10,
    women: 10,
    ...over,
  };
}

const PLAYERS = [
  player("Anna GERBER", "AUT", "AUSTRIA", { gender: "women", rating: 2300 }),
  player("Gerd MÖLLER", "GER", "GERMANY", { rating: 2100 }),
  player("Roger ALPHA", "GER", "GERMANY", { rating: 2500 }),
  player("Bo CHINAWA", "JPN", "JAPAN", { rating: 1900, defaultRank: null }),
  player("Li ONE", "CHN", "CHINA", { rating: 2900 }),
];

const SEASON = { league: "ttbl", competition: "Bundesliga", country: "Germany", iso: "de", women: 0 };
const EVENTS = [
  event("WTT Champions Macao 2023", { start: "2023-04-17", end: "2023-04-23", city: "Macao" }),
  event("WTT Champions Macao 2024", { city: "Macao" }),
  event("European Championships 2025", { league: "ettu", competition: "European Championships", start: "2025-10-01" }),
  event("TTBL 2023-2024", { ...SEASON, start: "2023-08-20", end: "2024-06-01" }),
  event("TTBL 2024-2025", { ...SEASON, start: "2024-08-20", end: "2025-06-01" }),
  event("1. Bundesliga Damen 2024-2025", {
    ...SEASON,
    league: "ttbl_damen",
    start: "2024-09-01",
    end: "2025-05-01",
    men: 0,
    women: 9,
  }),
];

const INDEX = {
  players: indexPlayers(PLAYERS),
  countries: indexCountries(PLAYERS),
  leagues: indexLeagues(EVENTS),
  events: indexEvents(EVENTS),
};

const kinds = (groups: SiteGroup[]): string[] => groups.map(({ kind }) => kind);

function eventNames(text: string): string[] {
  const group = searchSite({ events: INDEX.events }, text)[0];
  return group?.kind === "events" ? group.items.map(({ name }) => name) : [];
}

describe("findPlayers", () => {
  const names = (text: string, gender: "men" | "women" | null = null): string[] =>
    findPlayers(INDEX.players, text, 8, gender).map(({ name }) => name);

  it("puts the start of the name first, then the start of a word, then the rest by rating", () => {
    expect(names("ger")).toEqual(["Gerd MÖLLER", "Anna GERBER", "Roger ALPHA"]);
  });

  it("ignores accents and the order of the words, and searches the country too", () => {
    expect(names("moller gerd")).toEqual(["Gerd MÖLLER"]);
    expect(names("germany alpha")).toEqual(["Roger ALPHA"]);
  });

  it("can keep to one gender, and finds nothing for an empty text", () => {
    expect(names("ger", "women")).toEqual(["Anna GERBER"]);
    expect(names("  ")).toEqual([]);
  });
});

describe("indexCountries", () => {
  it("counts the active players, and takes the name most of them have", () => {
    const [india] = indexCountries([
      player("A", "IND", "Some Team"),
      player("B", "IND", "INDIA"),
      player("C", "IND", "INDIA", { defaultRank: null }),
    ]);
    expect(india && countryName(india.item)).toBe("India");
    expect(india && countryDetail(india.item)).toBe("2 active players");
  });

  it("says when nobody is active", () => {
    const [japan] = indexCountries([player("A", "JPN", "JAPAN", { defaultRank: null })]);
    expect(japan && countryDetail(japan.item)).toBe("1 player, none active");
  });

  it("finds a country by another name", () => {
    const korea = indexCountries([player("A", "KOR", "KOREA REPUBLIC")]);
    expect(kinds(searchSite({ countries: korea }, "south korea"))).toEqual(["countries"]);
    // As good as its own name, so it comes before the players from Ukraine.
    const both = [player("Uki A", "UKR", "UKRAINE"), player("B", "GBR", "GREAT BRITAIN")];
    const index = { players: indexPlayers(both), countries: indexCountries(both) };
    expect(kinds(searchSite(index, "uk"))).toEqual(["countries", "players"]);
  });
});

describe("indexLeagues", () => {
  it("has each competition once, also with several sources", () => {
    const names = INDEX.leagues.map(({ item }) => item.name);
    expect(names.filter((name) => name === "Bundesliga")).toHaveLength(1);
  });

  it("has a league with several competitions as a line of its own, with no competition", () => {
    const leagues = indexLeagues([event("A"), event("B", { competition: "WTT Feeder" })]);
    expect(leagues.map(({ item }) => item.competition)).toContain(undefined);
    expect(leagues).toHaveLength(3);
  });
});

describe("leagues", () => {
  const names = (events: AboutEvent[], text: string): string[] => {
    const group = searchSite({ leagues: indexLeagues(events) }, text)[0];
    return group?.kind === "leagues" ? group.items.map(({ name }) => name) : [];
  };

  it("with the word in their name come before those that only describe it", () => {
    const polish = { league: "pl_superliga", men: 5 };
    const events = [
      event("Men", { ...polish, competition: "LOTTO Superliga" }),
      event("Women", { ...polish, competition: "Ekstraklasa" }),
    ];
    expect(names(events, "superliga")).toEqual(["LOTTO Superliga", "Polish leagues"]);
  });

  it("are found without the dot, and with an s at the end", () => {
    expect(names([event("A", { league: "tleague", competition: "T.League" })], "tleague")).toEqual(["T.League"]);
    expect(names([event("A", { competition: "Olympic Games" })], "olympics")[0]).toBe("Olympic Games");
  });
});

describe("events", () => {
  it("are found by words from several fields, in any order", () => {
    expect(eventNames("champions 2024 macao")).toEqual(["WTT Champions Macao 2024"]);
    expect(eventNames("macao wtt")).toEqual(["WTT Champions Macao 2024", "WTT Champions Macao 2023"]);
  });

  it("are found by the short year of a season, newest first", () => {
    expect(eventNames("bundesliga 24")).toEqual(["1. Bundesliga Damen 2024-2025", "TTBL 2024-2025", "TTBL 2023-2024"]);
    expect(eventNames("bundesliga women")).toEqual(["1. Bundesliga Damen 2024-2025"]);
  });

  it("with the whole word come before longer words, also when they are older", () => {
    expect(eventNames("champions")).toEqual([
      "WTT Champions Macao 2024",
      "WTT Champions Macao 2023",
      "European Championships 2025",
    ]);
  });

  it("say what the name does not", () => {
    const details = INDEX.events.map(({ item }) => [item.name, item.detail]);
    expect(Object.fromEntries(details)["TTBL 2024-2025"]).toMatch(/^Bundesliga · Men · .*2024.*2025$/);
    expect(Object.fromEntries(details)["WTT Champions Macao 2024"]).toMatch(/2024 · Macao$/);
  });

  it("are found without the apostrophe", () => {
    const cup = indexEvents([event("Men's World Cup 2024")]);
    for (const text of ["mens", "men's", "men’s", "men"]) {
      expect(searchSite({ events: cup }, text), text).toHaveLength(1);
    }
  });
});

describe("searchSite", () => {
  it("shows only groups with a hit, players first", () => {
    expect(kinds(searchSite(INDEX, "ger"))[0]).toBe("countries"); // The code of Germany.
    expect(kinds(searchSite(INDEX, "gerb"))).toEqual(["players"]);
    expect(kinds(searchSite(INDEX, "zzz"))).toEqual([]);
    expect(kinds(searchSite(INDEX, " "))).toEqual([]);
  });

  it("puts a country first for its whole name, and players for the start of a name", () => {
    expect(kinds(searchSite(INDEX, "china"))).toEqual(["countries", "players"]);
    expect(kinds(searchSite(INDEX, "li"))[0]).toBe("players");
  });

  it("puts leagues before events when the text starts the name of a league", () => {
    expect(kinds(searchSite(INDEX, "bundes"))).toEqual(["leagues", "events"]);
  });

  it("limits each group, and shows more of one that is alone", () => {
    const many = indexPlayers(Array.from({ length: 20 }, (_, i) => player(`Bundy ${i}`, "", "")));
    expect(searchSite({ players: many }, "bund")[0]?.items).toHaveLength(8);
    const both = searchSite({ players: many, leagues: INDEX.leagues }, "bund");
    expect(both.map(({ items }) => items.length)).toEqual([5, 1]);
  });
});
