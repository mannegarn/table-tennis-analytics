// The names of leagues and rounds are written by hand (leagues.ts, rounds.ts). This checks that
// the real data has none without a name, so a new league never goes live half finished.
// The files come from `make web-data`. Without them the test is skipped, except on GitHub.

import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it } from "vitest";
import type { AboutData, EventData } from "@/data/types";
import { leagueOf } from "./leagues";
import { roundName } from "./rounds";

const DATA = resolve(import.meta.dirname, "../../public/data");
const read = <T>(file: string): T => JSON.parse(readFileSync(resolve(DATA, file), "utf8"));

it.skipIf(!existsSync(resolve(DATA, "about.json")) && !process.env.CI)(
  "every league, season and round in the data has a name",
  () => {
    const { events } = read<AboutData>("about.json");
    const competitions = new Set(events.map((e) => e.competition));
    for (const source of new Set(events.map((e) => e.league))) {
      const { name, seasons } = leagueOf(source);
      expect(name, `add ${source} to LEAGUES in src/stats/leagues.ts`).not.toBe(source);
      for (const season of seasons) expect(competitions, `a season of ${name}`).toContain(season);
    }
    const rounds = new Set<string>();
    for (const { event_sk } of events) {
      const { men, women } = read<EventData>(`events/${event_sk}.json`);
      for (const [, round] of [...men, ...women]) if (round) rounds.add(round);
    }
    for (const round of rounds) {
      expect(roundName(round), `add ${round} to ROUND_NAMES in src/stats/rounds.ts`).not.toBe(round);
    }
  },
  60_000,
);
