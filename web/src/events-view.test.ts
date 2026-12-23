import { describe, expect, it } from "vitest";
import {
  countText,
  filterList,
  firstAndLatest,
  formatDates,
  formatDay,
  leagueCoverage,
  listEvents,
  seasonOf,
  viewFromQuery,
  viewToQuery,
} from "./events-view";
import type { AboutEvent } from "./types";

function event(over: Partial<AboutEvent>): AboutEvent {
  return {
    name: "Event",
    league: "wtt",
    competition: "Feeder",
    start: "2023-02-21",
    end: "2023-02-24",
    city: null,
    country: null,
    iso: null,
    men: 10,
    women: 10,
    ...over,
  };
}

const german = [
  event({ league: "ttbl_damen", competition: "Bundesliga", start: "2021-09-05", men: 0, women: 431 }),
  event({ league: "ttbl_damen", competition: "German Cup", start: "2022-01-08", men: 0, women: 41 }),
  event({ league: "ttbl_damen", competition: "Bundesliga", start: "2022-09-11", men: 0, women: 452 }),
  event({ league: "ttbl_damen", competition: "German Cup", start: "2023-01-07", men: 0, women: 46 }),
  event({ league: "ttbl", competition: "Bundesliga", start: "2022-08-28", men: 502, women: 0 }),
  event({ league: "ttbl", competition: "German Cup", start: "2022-11-11", men: 23, women: 0 }),
];

const polish = [
  event({ league: "pl_superliga", competition: "LOTTO Superliga", start: "2021-09-03", men: 420, women: 0 }),
  event({ league: "pl_superliga", competition: "Ekstraklasa", start: "2021-09-03", men: 0, women: 250 }),
  event({ league: "pl_superliga", competition: "LOTTO Superliga", start: "2022-08-28", men: 430, women: 0 }),
];

describe("seasonOf", () => {
  it("puts January in the season that began the summer before", () => {
    expect(seasonOf("2022-01-08")).toBe("2021/22");
    expect(seasonOf("2025-07-26")).toBe("2025/26");
    expect(seasonOf("1999-09-01")).toBe("1999/00");
  });
});

describe("leagueCoverage", () => {
  it("keeps two league names in one country apart, and counts the seasons of both", () => {
    const [row] = leagueCoverage(polish);
    expect(row && countText(row)).toBe("3 seasons");
    expect(row?.competitions.map((c) => [c.name, countText(c)])).toEqual([
      ["LOTTO Superliga", "2 seasons"],
      ["Ekstraklasa", "1 season"],
    ]);
    expect(listEvents(polish).map((l) => [l.type, l.name])).toEqual([
      ["season", "LOTTO Superliga 2022/23"],
      ["season", "Ekstraklasa 2021/22"],
      ["season", "LOTTO Superliga 2021/22"],
    ]);
    const search = { query: "ekstraklasa", type: null, league: null, competition: null, firstToLast: false };
    expect(filterList(listEvents(polish), search).map((l) => l.name)).toEqual(["Ekstraklasa 2021/22"]);
    expect(filterList(listEvents(polish), { ...search, query: "polish" })).toHaveLength(3);
  });

  it("puts men's and women's Bundesliga in one row and counts each season once", () => {
    const [row, ...rest] = leagueCoverage(german);
    expect(rest).toEqual([]);
    expect(row).toMatchObject({ covers: "2021/22 to 2022/23", laterStart: "men from 2022/23", seasons: 2, events: 2 });
    expect(row).toMatchObject({ men: 525, women: 970, total: 1495 });
    expect(row && countText(row)).toBe("2 seasons, 2 events");
    expect(row?.competitions.map((c) => [c.name, countText(c)])).toEqual([
      ["Bundesliga", "2 seasons"],
      ["German Cup", "2 events"],
    ]);
  });

  it("counts every world tour event, and uses plain years", () => {
    const [row] = leagueCoverage([event({}), event({}), event({ start: "2024-05-01", competition: "Grand Smash" })]);
    expect(row).toMatchObject({ covers: "2023 to 2024", laterStart: null, seasons: 0, events: 3 });
    expect(row && countText(row)).toBe("3 events");
  });

  it("loses no match, sorts by size, and still shows a league with no entry in leagues.ts", () => {
    const rows = leagueCoverage([...german, event({}), event({ league: "new_league", men: 1, women: 0 })]);
    expect(rows.map((r) => r.league.name)).toEqual(["Bundesliga", "World Table Tennis", "new_league"]);
    expect(rows.reduce((sum, r) => sum + r.total, 0)).toBe(1495 + 20 + 1);
    expect(rows[2] && countText(rows[2])).toBe("1 event");
  });
});

describe("formatDay", () => {
  it("writes a short date", () => {
    expect(formatDay("2026-12-20")).toBe("20 Dec 2026");
  });
});

describe("the list", () => {
  const feeder = event({ name: "WTT Feeder Düsseldorf 2023", city: "Düsseldorf", country: "Germany", iso: "de" });
  const smash = event({ name: "China Smash 2026", competition: "Grand Smash", start: "2026-10-01", end: "2026-10-11" });
  const list = listEvents([...german.map((e) => ({ ...e, end: "2027-04-01" })), feeder, smash]);
  const all = { query: "", type: null, league: null, competition: null, firstToLast: false };
  const names = (view: Partial<typeof all> | object): string[] => filterList(list, { ...all, ...view }).map((l) => l.name);

  it("puts men and women of one league season on one line, newest first", () => {
    expect(list.map((l) => [l.name, l.type, l.men, l.women])).toEqual([
      ["China Smash 2026", "event", 10, 10],
      ["WTT Feeder Düsseldorf 2023", "event", 10, 10],
      ["German Cup 2022/23", "event", 23, 46],
      ["Bundesliga 2022/23", "season", 502, 452],
      ["German Cup 2021/22", "event", 0, 41],
      ["Bundesliga 2021/22", "season", 0, 431],
    ]);
  });

  it("has as many lines and matches as the coverage table", () => {
    const rows = leagueCoverage([...german, feeder, smash]);
    expect(list).toHaveLength(rows.reduce((sum, r) => sum + r.events + r.seasons, 0));
    expect(list.reduce((sum, l) => sum + l.men + l.women, 0)).toBe(rows.reduce((sum, r) => sum + r.total, 0));
  });

  it("searches without accents or word order, and tells seasons from events", () => {
    expect(names({ query: "2023 DUSSELDORF" })).toEqual(["WTT Feeder Düsseldorf 2023"]);
    expect(names({ type: "season" })).toEqual(["Bundesliga 2022/23", "Bundesliga 2021/22"]);
    expect(names({ type: "event", league: "Bundesliga" })).toEqual(["German Cup 2022/23", "German Cup 2021/22"]);
    expect(names({ query: "null" })).toEqual([]);
  });

  it("finds the first and latest finished event, never a season or one still running", () => {
    expect(firstAndLatest(list, "2026-12-20")?.map((l) => l.name)).toEqual([
      "WTT Feeder Düsseldorf 2023",
      "China Smash 2026",
    ]);
    expect(firstAndLatest([], null)).toBeNull();
  });

  it("turns the list round for first to last, without changing the original", () => {
    const names = list.map((l) => l.name);
    expect(filterList(list, { ...all, firstToLast: true }).map((l) => l.name)).toEqual([...names].reverse());
    expect(list.map((l) => l.name)).toEqual(names);
  });

  it("keeps the view in the address bar and drops unknown values", () => {
    const view = { query: "2022", type: "event" as const, league: "Bundesliga", competition: "German Cup", firstToLast: true };
    expect(viewFromQuery(`?${viewToQuery(view)}`, list)).toEqual(view);
    expect(viewToQuery(all)).toBe("");
    expect(viewFromQuery("?type=x&league=nope&in=German+Cup", list)).toEqual(all);
  });
});

describe("formatDates", () => {
  it("shortens a range inside one month", () => {
    expect(formatDates("2024-05-13", "2024-05-17")).toMatch(/^13\s?–\s?17 May 2024$/);
  });
});
