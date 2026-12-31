// The leagues of the site: name, flag and a short text, written by hand.
// Everything that is counted (matches, seasons, dates) comes from about.json,
// so it can never go out of date.
//
// Adding a league: add one entry with its source ID. It shows up once
// about.json has matches for it. Without an entry it still shows, under its
// raw ID and with no flag.

export interface League {
  /** Source IDs in about.json that belong in this one row. */
  sources: string[];
  name: string;
  about: string;
  /** flagcdn code, or null for a globe icon. */
  flag: string | null;
  /** The competitions that are played as league seasons. Everything else counts as an event. */
  seasons: readonly string[];
  /** True if men and women are separate events in the data. Each season is then counted once. */
  gendersApart: boolean;
  /** Optional subset of sources in a gendersApart row whose events already hold both genders. */
  combinedSources?: readonly string[];
  /** Where the blue dot on the globe goes: [latitude, longitude]. Null for no dot. */
  place: readonly [number, number] | null;
}

const LEAGUES: League[] = [
  {
    sources: ["wtt", "results_ittf", "multisport"],
    name: "WTT + ITTF",
    about: "World tour, World Championships, World Cup, Olympics, continental events and multi-sport games",
    flag: null,
    seasons: [],
    gendersApart: false,
    place: null,
  },
  {
    sources: ["ttbl", "ttbl_damen", "germany_dm"],
    name: "German competitions",
    about: "German Bundesliga, German Cup and German National Championships",
    flag: "de",
    seasons: ["Bundesliga"],
    gendersApart: true,
    combinedSources: ["germany_dm"],
    place: [50, 9],
  },
  {
    sources: ["tleague", "jtta"],
    name: "Japanese competitions",
    about: "T.League and All-Japan Championships (main draw)",
    flag: "jp",
    seasons: ["T.League"],
    gendersApart: false,
    place: [35, 136],
  },
  {
    // The men's and the women's league have names of their own, so the row opens to show both.
    sources: ["pl_superliga"],
    name: "Polish leagues",
    about: "LOTTO Superliga (men) and Ekstraklasa (women)",
    flag: "pl",
    seasons: ["LOTTO Superliga", "Ekstraklasa"],
    gendersApart: true,
    place: [52, 19],
  },
  {
    sources: ["ettu"],
    name: "European competitions",
    about: "Champions League, Europe Cup, European Championships and Top 16",
    flag: "eu",
    seasons: [],
    gendersApart: true,
    place: null,
  },
  {
    sources: ["mltt", "usa"],
    name: "US competitions",
    about: "Major League Table Tennis, US National Championships and US Open (main draw)",
    flag: "us",
    seasons: ["MLTT"],
    gendersApart: false,
    place: [38, -97],
  },
  {
    sources: ["uk"],
    name: "UK competitions",
    about: "British League Premier and English Senior National Championships (main draw)",
    flag: "gb",
    seasons: ["British League Premier"],
    gendersApart: false,
    place: [54, -2],
  },
  {
    sources: ["china"],
    name: "Chinese competitions",
    about: "Chinese Super League, National Games and All-China Championships",
    flag: "cn",
    seasons: [],
    gendersApart: false,
    place: [35, 114],
  },
  {
    sources: ["sweden"],
    name: "Swedish competitions",
    about: "Pingisligan and Swedish Championships (Bordtennis-SM)",
    flag: "se",
    seasons: ["Pingisligan"],
    gendersApart: false,
    place: [59, 18],
  },
  {
    sources: ["utt"],
    name: "Ultimate Table Tennis",
    about: "UTT national league, India",
    flag: "in",
    seasons: [],
    gendersApart: false,
    place: [20, 78],
  },
  {
    sources: ["ukraine"],
    name: "Ukrainian competitions",
    about: "Ukrainian Super League and Super Cup",
    flag: "ua",
    seasons: ["Ukrainian Super League"],
    gendersApart: false,
    place: [50, 31],
  },
  {
    sources: ["russia"],
    name: "Russian competitions",
    about: "PLNT Premier League, Top-16 and Supercup",
    flag: "ru",
    seasons: ["PLNT Premier League"],
    gendersApart: false,
    place: [56, 38],
  },
  {
    sources: ["korea"],
    name: "Korean competitions",
    about: "KTTP Pro League, and the main draws of the President's Cup and the Jongbyeol Championships",
    flag: "kr",
    seasons: [],
    gendersApart: false,
    place: [38, 127],
  },
  {
    sources: ["spain"],
    name: "Spanish leagues",
    about: "Superdivisión Masculina and Superdivisión Femenina (Liga Iberdrola)",
    flag: "es",
    seasons: ["Superdivisión"],
    gendersApart: true,
    place: [40, -4],
  },
];

/**
 * Leagues that will be added later: only what the About page says about them. leagueOf() does
 * not know them, so they are in no total and no menu. Once there is data, move the entry to
 * LEAGUES and fill in the rest.
 */
export const COMING_LEAGUES: readonly Pick<League, "name" | "about" | "flag">[] = [
  { name: "French leagues", about: "Pro A and Pro B", flag: "fr" },
];

export function leagueOf(source: string): League {
  return (
    LEAGUES.find((l) => l.sources.includes(source)) ?? {
      sources: [source],
      name: source,
      about: "",
      flag: "",
      seasons: [],
      gendersApart: false,
      place: null,
    }
  );
}
