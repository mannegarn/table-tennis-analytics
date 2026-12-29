// The podium and the chance of a title for every real event, and against Records. The files are
// not in git (make web-data makes them): without them this is skipped, except on GitHub.

import { existsSync, readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { EventData, RecordsData } from "@/data/types";
import { formatDecimal } from "@/lib/format";
import { GENDERS } from "@/stats/players";
import { biggestUpsets, hasTeamAndSingles, matchesOf, roundNote } from "./event-matches";
import { podium } from "./podium";
import { titleChance } from "./title-chance";

const DATA = resolve(import.meta.dirname, "../../../public/data");
const present = existsSync(resolve(DATA, "records.json"));
const read = <T>(file: string): T => JSON.parse(readFileSync(resolve(DATA, file), "utf8")) as T;

describe.skipIf(!present && !process.env.CI)("real events", () => {
  it("have a podium without the impossible", () => {
    let titles = 0;
    let withFour = 0;
    for (const file of readdirSync(resolve(DATA, "events"))) {
      const event = read<EventData>(`events/${file}`);
      for (const gender of GENDERS) {
        const title = event.titles[gender];
        if (!title) continue;
        titles += 1;
        const matches = matchesOf(event, gender);
        const where = `${event.name}, ${gender}`;
        const finishers = podium(event.players, title, matches);
        const people = finishers.map(({ player }) => player);
        const places = finishers.map(({ place }) => place);
        expect(new Set(people).size, where).toBe(people.length);
        expect(places.slice(0, 2), where).toEqual(["Winner", "Runner-up"]);
        expect([
          [],
          ["Semi-finalist"],
          ["Semi-finalist", "Semi-finalist"],
          ["Third place", "Fourth place"],
        ]).toContainEqual(places.slice(2));
        if (people.length === 4) withFour += 1;
        // The winner lost nothing in the rounds that decide the title.
        const [winner] = people;
        const lost = matches.filter((m) => !m.team && !m.draw && m.loser === winner && m.round !== "GROUP");
        expect(lost, where).toEqual([]);

        const result = titleChance(event.players, title, matches);
        if ("missing" in result) continue;
        expect(result.chance, where).toBeGreaterThan(0);
        expect(result.chance, where).toBeLessThan(1);
        expect(result.wins.at(-1)?.round, where).toBe("F");
        expect(new Set(result.wins.map((m) => m.loser)).size, where).toBe(result.wins.length);
      }
    }
    expect(titles).toBeGreaterThan(0);
    expect(withFour / titles).toBeGreaterThan(0.9);
  });

  it("have the same chance of a title as Records, match by match", () => {
    const records = read<RecordsData>("records.json");
    for (const gender of GENDERS) {
      expect(records[gender].titles.length).toBeGreaterThan(0);
      for (const record of records[gender].titles) {
        const event = read<EventData>(`events/${record.event_sk}.json`);
        const title = event.titles[gender];
        if (!title) throw new Error(`No title in ${record.event}`);
        const result = titleChance(event.players, title, matchesOf(event, gender));
        if ("missing" in result) throw new Error(`No chance for ${record.event}: ${result.missing}`);
        expect(event.players[title.winner]?.player_sk).toBe(record.player.player_sk);
        expect(result.wins.map((m) => [m.round, m.loser.player_sk, m.score, m.chance])).toEqual(
          record.wins.map((win) => [win.round, win.loser.player_sk, win.score, win.chance]),
        );
        // As both pages show it.
        expect(formatDecimal(result.chance * 100), record.event).toBe(formatDecimal(record.chance * 100));
      }
    }
  });

  it("have a chance only if Records has the title too", () => {
    const records = read<RecordsData>("records.json");
    for (const gender of GENDERS) {
      const listed = new Set(records[gender].titles.map((title) => `${title.event_sk}.json`));
      for (const file of readdirSync(resolve(DATA, "events"))) {
        const event = read<EventData>(`events/${file}`);
        const title = event.titles[gender];
        // A win in a qualification is a place in another event, and no title on Records.
        if (!title || event.name.includes("Qualification")) continue;
        const known = !("missing" in titleChance(event.players, title, matchesOf(event, gender)));
        expect(known, `${event.name}, ${gender}`).toBe(listed.has(file));
      }
    }
  });

  it("say it for each upset in a team match, if there are singles too", () => {
    let found = 0;
    for (const file of readdirSync(resolve(DATA, "events"))) {
      const event = read<EventData>(`events/${file}`);
      const showTeam = hasTeamAndSingles(GENDERS.flatMap((gender) => matchesOf(event, gender)));
      for (const match of GENDERS.flatMap((gender) => biggestUpsets(matchesOf(event, gender)))) {
        expect(roundNote(match, showTeam).includes("Team match"), event.name).toBe(showTeam && match.team);
        if (showTeam && match.team) found += 1;
      }
    }
    expect(found).toBeGreaterThan(0);
  });
});
