import { describe, expect, it } from "vitest";
import type { AboutEvent } from "@/data/types";
import {
  countText,
  currentFirst,
  filterList,
  firstAndLatest,
  leagueCoverage,
  listEvents,
  seasonOf,
  seriesOf,
  viewFromQuery,
  viewToQuery,
} from "./events-view";

function event(over: Partial<AboutEvent>): AboutEvent {
  return {
    event_sk: "1",
    name: "Event",
    league: "wtt",
    competition: "WTT Feeder",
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

const mltt = [
  event({
    name: "MLTT Season 2",
    league: "mltt",
    competition: "MLTT",
    start: "2024-09-13",
    end: "2025-04-13",
    country: "USA",
    iso: "us",
    men: 216,
    women: 72,
  }),
  event({
    name: "MLTT Season 3",
    league: "mltt",
    competition: "MLTT",
    start: "2025-09-05",
    end: "2026-04-19",
    country: "USA",
    iso: "us",
    men: 282,
    women: 94,
  }),
  event({
    name: "MLTT Season 4",
    league: "mltt",
    competition: "MLTT",
    start: "2026-09-11",
    end: "2027-04-04",
    country: "USA",
    iso: "us",
    men: 148,
    women: 44,
  }),
];

const japanese = [
  event({
    name: "T.League 2025-2026",
    league: "tleague",
    competition: "T.League",
    start: "2025-07-26",
    end: "2026-03-28",
    country: "Japan",
    iso: "jp",
    men: 230,
    women: 229,
  }),
  event({
    name: "All-Japan Championships 2021",
    league: "jtta",
    competition: "All-Japan Championships",
    start: "2021-01-13",
    end: "2021-01-17",
    country: "Japan",
    iso: "jp",
    men: 245,
    women: 221,
  }),
  event({
    name: "All-Japan Championships 2026",
    league: "jtta",
    competition: "All-Japan Championships",
    start: "2026-01-20",
    end: "2026-01-25",
    country: "Japan",
    iso: "jp",
    men: 226,
    women: 210,
  }),
];

const chinese = [
  event({
    name: "2025 Chinese Super League (Men)",
    league: "china",
    competition: "Chinese Super League",
    start: "2025-06-09",
    end: "2025-12-28",
    country: "China",
    iso: "cn",
    men: 213,
    women: 0,
  }),
  event({
    name: "15th National Games of China (Adult)",
    league: "china",
    competition: "National Games of China",
    start: "2025-11-07",
    end: "2025-11-20",
    country: "Macao, China",
    iso: "mo",
    city: null,
    men: 34,
    women: 34,
  }),
  event({
    name: "2026 All-China Championships (Men's Singles)",
    league: "china",
    competition: "All-China Championships",
    start: "2026-10-12",
    end: "2026-10-20",
    country: "China",
    iso: "cn",
    city: "Fuzhou",
    men: 31,
    women: 0,
  }),
];

const uk = [
  event({
    name: "British League Premier 2024-2025",
    league: "uk",
    competition: "British League Premier",
    start: "2024-09-21",
    end: "2025-04-27",
    country: "United Kingdom",
    iso: "gb",
    men: 170,
    women: 155,
  }),
  event({
    name: "English Senior National Championships 2025",
    league: "uk",
    competition: "English Senior National Championships",
    start: "2025-03-21",
    end: "2025-03-23",
    city: "Nottingham",
    country: "England",
    iso: "gb-eng",
    men: 39,
    women: 39,
  }),
  event({
    name: "British League Premier 2025-2026",
    league: "uk",
    competition: "British League Premier",
    start: "2025-09-20",
    end: "2026-04-12",
    country: "United Kingdom",
    iso: "gb",
    men: 180,
    women: 162,
  }),
];

const swedish = [
  event({
    name: "Pingisligan 2024-2025",
    league: "sweden",
    competition: "Pingisligan",
    start: "2024-09-20",
    end: "2025-04-25",
    country: "Sweden",
    iso: "se",
    men: 410,
    women: 300,
  }),
  event({
    name: "Bordtennis-SM 2025",
    league: "sweden",
    competition: "Swedish Championships",
    start: "2025-02-27",
    end: "2025-03-02",
    country: "Sweden",
    iso: "se",
    men: 52,
    women: 47,
  }),
  event({
    name: "Pingisligan 2025-2026",
    league: "sweden",
    competition: "Pingisligan",
    start: "2025-09-18",
    end: "2026-04-28",
    country: "Sweden",
    iso: "se",
    men: 430,
    women: 320,
  }),
];

const utt = [
  event({
    name: "UTT Season 6",
    league: "utt",
    competition: "UTT",
    start: "2025-05-31",
    end: "2025-06-15",
    city: "Ahmedabad",
    country: "India",
    iso: "in",
    men: 46,
    women: 45,
  }),
  event({
    name: "UTT Season 7",
    league: "utt",
    competition: "UTT",
    start: "2026-07-09",
    end: "2026-07-26",
    city: "Goa",
    country: "India",
    iso: "in",
    men: 46,
    women: 44,
  }),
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
    const search = {
      query: "ekstraklasa",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listEvents(polish), search).map((l) => l.name)).toEqual(["Ekstraklasa 2021/22"]);
    expect(filterList(listEvents(polish), { ...search, query: "polish" })).toHaveLength(3);
  });

  it("puts men's and women's Bundesliga and German National Championships in one German competitions row", () => {
    const withDm = [
      ...german,
      event({
        name: "German National Championships 2021",
        league: "germany_dm",
        competition: "German National Championships",
        start: "2021-08-28",
        end: "2021-08-29",
        city: "Bremen",
        country: "Germany",
        iso: "de",
        men: 31,
        women: 31,
      }),
      event({
        name: "German National Championships 2022",
        league: "germany_dm",
        competition: "German National Championships",
        start: "2022-06-25",
        end: "2022-06-26",
        city: "Saarbrücken",
        country: "Germany",
        iso: "de",
        men: 31,
        women: 31,
      }),
    ];
    const [row, ...rest] = leagueCoverage(withDm);
    expect(rest).toEqual([]);
    expect(row).toMatchObject({ covers: "2021/22 to 2022/23", laterStart: null, seasons: 2, events: 4 });
    expect(row).toMatchObject({ men: 587, women: 1032, total: 1619 });
    expect(row?.league).toMatchObject({ name: "German competitions", flag: "de" });
    expect(row && countText(row)).toBe("2 seasons, 4 events");
    expect(row?.competitions.map((c) => [c.name, countText(c)])).toEqual([
      ["Bundesliga", "2 seasons"],
      ["German National Championships", "2 events"],
      ["German Cup", "2 events"],
    ]);
    // 2021 (Aug 2021) and 2022 (Jun 2022) both fall inside 2021/22 but must stay two distinct events.
    const dmListed = listEvents(withDm).filter((l) => l.competition === "German National Championships");
    expect(dmListed.map((l) => [l.type, l.name, l.place])).toEqual([
      ["event", "German National Championships 2022", "Saarbrücken, Germany"],
      ["event", "German National Championships 2021", "Bremen, Germany"],
    ]);

    // A live Germany DM edition that momentarily has only men's matches keeps its own title and count.
    const liveDm = [
      ...withDm,
      event({
        name: "German National Championships 2027",
        league: "germany_dm",
        competition: "German National Championships",
        start: "2027-06-04",
        end: "2027-06-06",
        city: "Erfurt",
        country: "Germany",
        iso: "de",
        men: 12,
        women: 0,
      }),
    ];
    const liveListed = listEvents(liveDm).filter((l) => l.competition === "German National Championships");
    expect(liveListed[0]?.name).toBe("German National Championships 2027");
  });

  it("keeps laterStart when only Bundesliga/German Cup events are present", () => {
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

  it("counts every world tour and ITTF event in WTT + ITTF, and uses plain years", () => {
    const [row] = leagueCoverage([
      event({}),
      event({ league: "results_ittf", competition: "Continental Championships", start: "2024-10-07" }),
      event({ league: "multisport", competition: "Multi-Sport Games", start: "2023-09-22" }),
      event({ start: "2024-05-01", competition: "WTT Grand Smash" }),
    ]);
    expect(row).toMatchObject({ covers: "2023 to 2024", laterStart: null, seasons: 0, events: 4 });
    expect(row?.league).toMatchObject({ name: "WTT + ITTF", flag: null });
    expect(row && countText(row)).toBe("4 events");
  });

  it("groups MLTT, US National Championships and US Open into one US competitions row", () => {
    const usAll = [
      ...mltt,
      event({
        name: "US National Championships 2025",
        league: "usa",
        competition: "US National Championships",
        start: "2025-07-02",
        end: "2025-07-07",
        city: "Ontario",
        country: "USA",
        iso: "us",
        men: 63,
        women: 31,
      }),
      event({
        name: "US Open 2025",
        league: "usa",
        competition: "US Open",
        start: "2025-12-16",
        end: "2025-12-21",
        city: "Las Vegas",
        country: "USA",
        iso: "us",
        men: 127,
        women: 63,
      }),
    ];
    const [row, ...rest] = leagueCoverage(usAll);
    expect(rest).toEqual([]);
    expect(row).toMatchObject({
      covers: "2024/25 to 2026/27",
      laterStart: null,
      seasons: 3,
      events: 2,
      men: 836,
      women: 304,
      total: 1140,
    });
    expect(row?.league).toMatchObject({ name: "US competitions", flag: "us" });
    expect(row && countText(row)).toBe("3 seasons, 2 events");
    expect(row?.competitions.map((c) => [c.name, countText(c)])).toEqual([
      ["MLTT", "3 seasons"],
      ["US Open", "1 event"],
      ["US National Championships", "1 event"],
    ]);
    const listed = listEvents(usAll);
    expect(listed.map((l) => [l.type, l.name, l.flag, l.place])).toEqual([
      ["season", "MLTT 2026/27", "us", "USA"],
      ["event", "US Open 2025", "us", "Las Vegas, USA"],
      ["season", "MLTT 2025/26", "us", "USA"],
      ["event", "US National Championships 2025", "us", "Ontario, USA"],
      ["season", "MLTT 2024/25", "us", "USA"],
    ]);
    const search = {
      query: "us open",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listed, search).map((l) => l.name)).toEqual(["US Open 2025"]);
    expect(filterList(listed, { ...search, query: "season 3" }).map((l) => l.name)).toEqual(["MLTT 2025/26"]);
    expect(filterList(listed, { ...search, query: "2024/25" }).map((l) => l.name)).toEqual(["MLTT 2024/25"]);
  });

  it("merges T.League and All-Japan Championships into one Japanese competitions row", () => {
    const [row, ...rest] = leagueCoverage(japanese);
    expect(rest).toEqual([]);
    expect(row).toMatchObject({
      covers: "2020/21 to 2025/26",
      laterStart: null,
      seasons: 1,
      events: 2,
      men: 701,
      women: 660,
      total: 1361,
    });
    expect(row?.league).toMatchObject({ name: "Japanese competitions", flag: "jp" });
    expect(row && countText(row)).toBe("1 season, 2 events");
    expect(row?.competitions.map((c) => [c.name, countText(c)])).toEqual([
      ["All-Japan Championships", "2 events"],
      ["T.League", "1 season"],
    ]);
    const listed = listEvents(japanese);
    expect(listed.map((l) => [l.type, l.name, l.flag, l.place])).toEqual([
      ["event", "All-Japan Championships 2026", "jp", "Japan"],
      ["season", "T.League 2025/26", "jp", "Japan"],
      ["event", "All-Japan Championships 2021", "jp", "Japan"],
    ]);
    const search = {
      query: "all-japan",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listed, search).map((l) => l.name)).toEqual([
      "All-Japan Championships 2026",
      "All-Japan Championships 2021",
    ]);
    expect(filterList(listed, { ...search, query: "t.league" }).map((l) => l.name)).toEqual(["T.League 2025/26"]);
    expect(filterList(listed, { ...search, query: "japanese" })).toHaveLength(3);
  });

  it("groups Chinese Super League, National Games and All-China Championships into Chinese competitions", () => {
    const [row, ...rest] = leagueCoverage(chinese);
    expect(rest).toEqual([]);
    expect(row).toMatchObject({
      covers: "2025 to 2026",
      laterStart: null,
      seasons: 0,
      events: 3,
      men: 278,
      women: 34,
      total: 312,
    });
    expect(row?.league).toMatchObject({ name: "Chinese competitions", flag: "cn" });
    expect(row && countText(row)).toBe("3 events");
    expect(row?.competitions.map((c) => [c.name, countText(c)])).toEqual([
      ["Chinese Super League", "1 event"],
      ["National Games of China", "1 event"],
      ["All-China Championships", "1 event"],
    ]);
    const listed = listEvents(chinese);
    expect(listed.map((l) => [l.type, l.name, l.flag, l.place])).toEqual([
      ["event", "2026 All-China Championships (Men's Singles)", "cn", "Fuzhou, China"],
      ["event", "15th National Games of China (Adult)", "mo", "Macao, China"],
      ["event", "2025 Chinese Super League (Men)", "cn", "China"],
    ]);
    const search = {
      query: "national games",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listed, search).map((l) => l.name)).toEqual(["15th National Games of China (Adult)"]);
    expect(filterList(listed, { ...search, query: "chinese" })).toHaveLength(3);
  });

  it("groups British League Premier seasons and English Senior National Championships into UK competitions", () => {
    const [row, ...rest] = leagueCoverage(uk);
    expect(rest).toEqual([]);
    expect(row).toMatchObject({
      covers: "2024/25 to 2025/26",
      laterStart: null,
      seasons: 2,
      events: 1,
      men: 389,
      women: 356,
      total: 745,
    });
    expect(row?.league).toMatchObject({ name: "UK competitions", flag: "gb" });
    expect(row && countText(row)).toBe("2 seasons, 1 event");
    expect(row?.competitions.map((c) => [c.name, countText(c)])).toEqual([
      ["British League Premier", "2 seasons"],
      ["English Senior National Championships", "1 event"],
    ]);
    const listed = listEvents(uk);
    expect(listed.map((l) => [l.type, l.name, l.flag, l.place])).toEqual([
      ["season", "British League Premier 2025/26", "gb", "United Kingdom"],
      ["event", "English Senior National Championships 2025", "gb-eng", "Nottingham, England"],
      ["season", "British League Premier 2024/25", "gb", "United Kingdom"],
    ]);
    const search = {
      query: "british league",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listed, search)).toHaveLength(2);
    expect(filterList(listed, { ...search, query: "english senior" }).map((l) => l.name)).toEqual([
      "English Senior National Championships 2025",
    ]);
    expect(filterList(listed, { ...search, query: "nottingham" }).map((l) => l.name)).toEqual([
      "English Senior National Championships 2025",
    ]);
    expect(filterList(listed, { ...search, query: "uk" })).toHaveLength(3);
  });

  it("groups Pingisligan seasons and Bordtennis-SM events into Swedish competitions", () => {
    const [row, ...rest] = leagueCoverage(swedish);
    expect(rest).toEqual([]);
    expect(row).toMatchObject({
      covers: "2024/25 to 2025/26",
      laterStart: null,
      seasons: 2,
      events: 1,
      men: 892,
      women: 667,
      total: 1559,
    });
    expect(row?.league).toMatchObject({ name: "Swedish competitions", flag: "se" });
    expect(row && countText(row)).toBe("2 seasons, 1 event");
    expect(row?.competitions.map((c) => [c.name, countText(c)])).toEqual([
      ["Pingisligan", "2 seasons"],
      ["Swedish Championships", "1 event"],
    ]);
    const listed = listEvents(swedish);
    expect(listed.map((l) => [l.type, l.name, l.flag, l.place])).toEqual([
      ["season", "Pingisligan 2025/26", "se", "Sweden"],
      ["event", "Bordtennis-SM 2025", "se", "Sweden"],
      ["season", "Pingisligan 2024/25", "se", "Sweden"],
    ]);
    const search = {
      query: "pingisligan",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listed, search)).toHaveLength(2);
    expect(filterList(listed, { ...search, query: "swedish" })).toHaveLength(3);
  });

  it("lists Ultimate Table Tennis by calendar year without skipping 2025/26", () => {
    const [row, ...rest] = leagueCoverage(utt);
    expect(rest).toEqual([]);
    expect(row).toMatchObject({
      covers: "2025 to 2026",
      laterStart: null,
      seasons: 0,
      events: 2,
      men: 92,
      women: 89,
      total: 181,
    });
    expect(row?.league).toMatchObject({ name: "Ultimate Table Tennis", flag: "in" });
    expect(row && countText(row)).toBe("2 events");
    expect(row?.competitions.map((c) => [c.name, countText(c)])).toEqual([["UTT", "2 events"]]);
    const listed = listEvents(utt);
    expect(listed.map((l) => [l.type, l.name, l.flag, l.place])).toEqual([
      ["event", "UTT Season 7", "in", "Goa, India"],
      ["event", "UTT Season 6", "in", "Ahmedabad, India"],
    ]);
    const search = {
      query: "ultimate table tennis",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listed, search)).toHaveLength(2);
    expect(filterList(listed, { ...search, query: "ahmedabad" }).map((l) => l.name)).toEqual(["UTT Season 6"]);
    expect(filterList(listed, { ...search, query: "goa" }).map((l) => l.name)).toEqual(["UTT Season 7"]);
  });

  it("groups Ukrainian Super League as seasons and Championships/Cup as events", () => {
    const ukraine = [
      event({
        name: "Ukrainian Super League 2025-2026",
        league: "ukraine",
        competition: "Ukrainian Super League",
        start: "2025-10-10",
        end: "2026-05-24",
        country: "Ukraine",
        iso: "ua",
        men: 290,
        women: 150,
      }),
      event({
        name: "Ukrainian Championships 2026",
        league: "ukraine",
        competition: "Ukrainian Championships",
        start: "2026-03-10",
        end: "2026-03-15",
        city: "Lviv",
        country: "Ukraine",
        iso: "ua",
        men: 170,
        women: 140,
      }),
      event({
        name: "Ukrainian Cup 2026",
        league: "ukraine",
        competition: "Ukrainian Cup",
        start: "2026-12-10",
        end: "2026-12-14",
        city: "Uman",
        country: "Ukraine",
        iso: "ua",
        men: 110,
        women: 90,
      }),
    ];
    const [row] = leagueCoverage(ukraine);
    expect(row).toMatchObject({
      seasons: 1,
      events: 2,
      men: 570,
      women: 380,
      total: 950,
    });
    expect(row?.league).toMatchObject({ name: "Ukrainian competitions", flag: "ua" });
    expect(row && countText(row)).toBe("1 season, 2 events");
    const listed = listEvents(ukraine);
    expect(listed.map((l) => [l.type, l.name, l.flag, l.place])).toEqual([
      ["event", "Ukrainian Cup 2026", "ua", "Uman, Ukraine"],
      ["event", "Ukrainian Championships 2026", "ua", "Lviv, Ukraine"],
      ["season", "Ukrainian Super League 2025/26", "ua", "Ukraine"],
    ]);
    const search = {
      query: "ukrainian",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listed, search)).toHaveLength(3);
    expect(filterList(listed, { ...search, type: "season" }).map((l) => l.name)).toEqual([
      "Ukrainian Super League 2025/26",
    ]);
  });

  it("groups PLNT Premier League as seasons and elite FNTR competitions as events", () => {
    const russia = [
      event({
        name: "PLNT Premier League 2025-2026",
        league: "russia",
        competition: "PLNT Premier League",
        start: "2025-10-02",
        end: "2026-06-07",
        country: "Russia",
        iso: "ru",
        men: 540,
        women: 500,
      }),
      event({
        name: "Russian Top-16 2026",
        league: "russia",
        competition: "Russian Top-16",
        start: "2026-04-11",
        end: "2026-04-16",
        city: "Moscow",
        country: "Russia",
        iso: "ru",
        men: 32,
        women: 31,
      }),
      event({
        name: "FNTR Supercup 2025",
        league: "russia",
        competition: "FNTR Supercup",
        start: "2025-12-20",
        end: "2025-12-21",
        city: "Moscow",
        country: "Russia",
        iso: "ru",
        men: 28,
        women: 30,
      }),
    ];
    const [row] = leagueCoverage(russia);
    expect(row).toMatchObject({
      seasons: 1,
      events: 2,
      men: 600,
      women: 561,
      total: 1161,
    });
    expect(row?.league).toMatchObject({ name: "Russian competitions", flag: "ru" });
    expect(row && countText(row)).toBe("1 season, 2 events");
    const listed = listEvents(russia);
    expect(listed.map((l) => [l.type, l.name, l.flag, l.place])).toEqual([
      ["event", "Russian Top-16 2026", "ru", "Moscow, Russia"],
      ["event", "FNTR Supercup 2025", "ru", "Moscow, Russia"],
      ["season", "PLNT Premier League 2025/26", "ru", "Russia"],
    ]);
    const search = {
      query: "russian",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listed, search)).toHaveLength(3);
    expect(filterList(listed, { ...search, type: "season" }).map((l) => l.name)).toEqual([
      "PLNT Premier League 2025/26",
    ]);
  });

  it("counts KSOC national tournaments and KTTP Pro Table Tennis League as Korean events", () => {
    const korea = [
      event({
        name: "79th Korean National Championships",
        league: "korea",
        competition: "Korean National Championships",
        start: "2026-01-21",
        end: "2026-01-27",
        city: "Jecheon",
        country: "Korea Republic",
        iso: "kr",
        men: 240,
        women: 180,
      }),
      event({
        name: "2025 KTTP Pro Table Tennis League Final",
        league: "korea",
        competition: "KTTP Pro Table Tennis League",
        start: "2025-11-14",
        end: "2025-11-16",
        country: "Korea Republic",
        iso: "kr",
        men: 15,
        women: 15,
      }),
    ];
    const [row] = leagueCoverage(korea);
    expect(row).toMatchObject({
      seasons: 0,
      events: 2,
      men: 255,
      women: 195,
      total: 450,
    });
    expect(row?.league).toMatchObject({ name: "Korean competitions", flag: "kr" });
    expect(row && countText(row)).toBe("2 events");
    const listed = listEvents(korea);
    expect(listed.map((l) => [l.type, l.name, l.flag, l.place])).toEqual([
      ["event", "79th Korean National Championships", "kr", "Jecheon, Korea Republic"],
      ["event", "2025 KTTP Pro Table Tennis League Final", "kr", "Korea Republic"],
    ]);
    const search = {
      query: "korean",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listed, search)).toHaveLength(2);
    expect(filterList(listed, { ...search, query: "kttp" }).map((l) => l.name)).toEqual([
      "2025 KTTP Pro Table Tennis League Final",
    ]);
  });

  it("collapses Men and Women Superdivisión into one season with both event links", () => {
    const spain = [
      event({
        event_sk: "701",
        name: "Superdivisión Masculina 2024-2025",
        league: "spain",
        competition: "Superdivisión",
        start: "2024-09-28",
        end: "2025-05-10",
        country: "Spain",
        iso: "es",
        men: 620,
        women: 0,
      }),
      event({
        event_sk: "702",
        name: "Superdivisión Femenina 2024-2025",
        league: "spain",
        competition: "Superdivisión",
        start: "2024-09-27",
        end: "2025-05-11",
        country: "Spain",
        iso: "es",
        men: 0,
        women: 590,
      }),
    ];
    const [row] = leagueCoverage(spain);
    expect(row).toMatchObject({
      seasons: 1,
      events: 0,
      men: 620,
      women: 590,
      total: 1210,
    });
    expect(row?.league).toMatchObject({ name: "Spanish leagues", flag: "es" });
    expect(row && countText(row)).toBe("1 season");
    const listed = listEvents(spain);
    expect(listed).toHaveLength(1);
    expect(listed[0]).toMatchObject({
      type: "season",
      name: "Superdivisión 2024/25",
      flag: "es",
      place: "Spain",
      men: 620,
      women: 590,
      events: [
        { event_sk: "701", label: "Men" },
        { event_sk: "702", label: "Women" },
      ],
    });
    const search = {
      query: "",
      type: null,
      league: null,
      competition: null,
      firstToLast: false,
      show: "both",
    } as const;
    expect(filterList(listed, { ...search, query: "Liga Iberdrola" }).map((l) => l.name)).toEqual([
      "Superdivisión 2024/25",
    ]);
    expect(filterList(listed, { ...search, query: "Superdivision" }).map((l) => l.name)).toEqual([
      "Superdivisión 2024/25",
    ]);
  });

  it("loses no match, sorts by size, and still shows a league with no entry in leagues.ts", () => {
    const rows = leagueCoverage([...german, event({}), event({ league: "new_league", men: 1, women: 0 })]);
    expect(rows.map((r) => r.league.name)).toEqual(["German competitions", "WTT + ITTF", "new_league"]);
    expect(rows.reduce((sum, r) => sum + r.total, 0)).toBe(1495 + 20 + 1);
    expect(rows[2] && countText(rows[2])).toBe("1 event");
  });
});

describe("the list", () => {
  const feeder = event({ name: "WTT Feeder Düsseldorf 2023", city: "Düsseldorf", country: "Germany", iso: "de" });
  const smash = event({
    name: "China Smash 2026",
    competition: "WTT Grand Smash",
    start: "2026-10-01",
    end: "2026-10-11",
  });
  const list = listEvents([...german.map((e) => ({ ...e, end: "2027-04-01" })), feeder, smash]);
  const all = { query: "", type: null, league: null, competition: null, firstToLast: false, show: "both" } as const;
  const names = (view: Partial<typeof all> | object): string[] =>
    filterList(list, { ...all, ...view }).map((l) => l.name);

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

  it("knows the event behind a line, and both where men and women share one", () => {
    const women = event({ event_sk: "8", league: "ttbl_damen", competition: "Bundesliga", men: 0, women: 9 });
    const men = event({ event_sk: "9", league: "ttbl", competition: "Bundesliga", men: 7, women: 0 });
    const events = listEvents([women, men, event({ event_sk: "5", start: "2020-01-01" })]).map((l) => l.events);
    expect(events).toEqual([
      [
        { event_sk: "9", label: "Men" },
        { event_sk: "8", label: "Women" },
      ],
      [{ event_sk: "5", label: "Men" }],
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
    expect(names({ type: "event", league: "German competitions" })).toEqual([
      "German Cup 2022/23",
      "German Cup 2021/22",
    ]);
    expect(names({ query: "null" })).toEqual([]);
  });

  it("finds the first and latest finished event, never a season or one still running", () => {
    expect(firstAndLatest(list, "2026-12-20")?.map((l) => l.name)).toEqual([
      "WTT Feeder Düsseldorf 2023",
      "China Smash 2026",
    ]);
    expect(firstAndLatest([], null)).toBeNull();
    // A long event that began earlier can be the last to finish.
    const long = event({ name: "Long", start: "2026-12-16", end: "2026-12-23" });
    const short = event({ name: "Short", start: "2026-12-17", end: "2026-12-20" });
    expect(firstAndLatest(listEvents([long, short]), "2026-12-27")?.map((l) => l.name)).toEqual(["Long", "Long"]);
  });

  it("puts what is still on first, and keeps the order of the rest", () => {
    const [newest, ...older] = list;
    const last = older.at(-1);
    if (!newest || !last) throw new Error("Too few events");
    const current = { ...last, end: "2099-01-01" };
    const others = [newest, ...older.slice(0, -1)];
    expect(currentFirst([...others, current], "2098-01-01")).toEqual([current, ...others]);
    expect(currentFirst(list, null)).toEqual(list);
  });

  it("shows the events with matches of the men, or of the women", () => {
    const some = [event({ name: "Only men", women: 0 }), event({ name: "Only women", men: 0 }), event({ name: "Two" })];
    const names = (show: "both" | "men" | "women") =>
      filterList(listEvents(some), { ...all, show })
        .map((l) => l.name)
        .sort();
    expect(names("both")).toEqual(["Only men", "Only women", "Two"]);
    expect(names("men")).toEqual(["Only men", "Two"]);
    expect(names("women")).toEqual(["Only women", "Two"]);
  });

  it("turns the list round for first to last, without changing the original", () => {
    const names = list.map((l) => l.name);
    expect(filterList(list, { ...all, firstToLast: true }).map((l) => l.name)).toEqual([...names].reverse());
    expect(list.map((l) => l.name)).toEqual(names);
  });

  it("keeps the view in the address bar and drops unknown values", () => {
    const view = {
      show: "women" as const,
      query: "2022",
      type: "event" as const,
      league: "German competitions",
      competition: "German Cup",
      firstToLast: true,
    };
    expect(viewFromQuery(`?${viewToQuery(view)}`, list)).toEqual(view);
    expect(viewToQuery(all)).toBe("");
    expect(viewFromQuery("?type=x&league=nope&in=German+Cup", list)).toEqual(all);
  });

  it("still opens a link from when the WTT series had no WTT in their name", () => {
    const { league } = list.find((l) => l.competition === "WTT Feeder") ?? {};
    for (const name of ["Feeder", "WTT Feeder"]) {
      const query = new URLSearchParams({ league: league ?? "", in: name });
      expect(viewFromQuery(`?${query}`, list).competition).toBe("WTT Feeder");
    }
  });
});

describe("the chosen tournament series", () => {
  const list = listEvents([...german, ...mltt]);
  const chosen = (query: string): string | null => seriesOf(viewFromQuery(query, list), list);

  it("is the competition, or the league if that has only one", () => {
    expect(chosen("?league=German+competitions&in=German+Cup")).toBe("German Cup");
    expect(
      chosen(`?${new URLSearchParams({ league: list.find((l) => l.competition === "MLTT")?.league ?? "" })}`),
    ).toBe("MLTT");
  });

  it("is none for a league with more, or for everything", () => {
    expect(chosen("?league=German+competitions")).toBeNull();
    expect(chosen("")).toBeNull();
  });
});
