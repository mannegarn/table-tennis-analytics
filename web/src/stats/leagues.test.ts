import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { AboutData } from "@/data/types";
import { COMING_LEAGUES, leagueOf } from "./leagues";

/** Made by `make web-data`. On GitHub it must be there, as in data/real-data.test.ts. */
const FILE = resolve(import.meta.dirname, "../../public/data/about.json");

describe("leagueOf", () => {
  it("puts sources of one league together", () => {
    expect(leagueOf("ttbl")).toBe(leagueOf("ttbl_damen"));
  });

  it("shows a source it does not know under its raw ID", () => {
    expect(leagueOf("new")).toMatchObject({ name: "new", flag: "", place: null });
  });
});

it.skipIf(!existsSync(FILE) && !process.env.CI)("does not call a league with matches still to come", () => {
  const about = JSON.parse(readFileSync(FILE, "utf8")) as AboutData;
  const covered = new Set(about.events.map((event) => leagueOf(event.league).name));
  expect(COMING_LEAGUES.filter(({ name }) => covered.has(name))).toEqual([]);
});
