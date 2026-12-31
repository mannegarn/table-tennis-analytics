import { describe, expect, it } from "vitest";
import type { EventMatch, EventPlayer } from "./event-matches";
import { podium } from "./podium";

const player = (name: string): EventPlayer => ({
  player_sk: name,
  name,
  flag_url: null,
  photo_url: null,
  sure: true,
});
const players = ["Ann", "Bea", "Cat", "Dee", "Eve", "Fay"].map(player);
const [ann, bea, cat, dee, eve, fay] = players as [
  EventPlayer,
  EventPlayer,
  EventPlayer,
  EventPlayer,
  EventPlayer,
  EventPlayer,
];
/** Ann beat Bea. */
const title = { winner: 0, loser: 1, score: "4-1" };

const match = (round: string, winner: EventPlayer, loser: EventPlayer, over: Partial<EventMatch> = {}): EventMatch => ({
  date: "2026-01-01",
  round,
  team: false,
  winner,
  loser,
  draw: false,
  score: "4-1",
  chance: 0.5,
  winnerChange: 10,
  loserChange: -10,
  sure: true,
  sets: null,
  before: [2000, 2000],
  ...over,
});
const semis = [match("SF", bea, dee), match("SF", ann, cat)];
const final = match("F", ann, bea);
const places = (matches: EventMatch[]): string[] =>
  podium(players, title, matches).map(({ player, place }) => `${player.name}: ${place}`);
const firstTwo = ["Ann: Winner", "Bea: Runner-up"];

describe("the podium", () => {
  it("has both losing semi-finalists without a bronze medal match, the one who lost to the winner first", () => {
    expect(places([...semis, final])).toEqual([...firstTwo, "Cat: Semi-finalist", "Dee: Semi-finalist"]);
  });

  it("has third and fourth place after a bronze medal match", () => {
    expect(places([...semis, match("BRONZE", dee, cat), final])).toEqual([
      ...firstTwo,
      "Dee: Third place",
      "Cat: Fourth place",
    ]);
  });

  it("is there when the final was not played or not finished", () => {
    expect(places(semis)).toEqual([...firstTwo, "Cat: Semi-finalist", "Dee: Semi-finalist"]);
  });

  it("names only the semi-finalist it knows, unless a bronze medal match names both", () => {
    const [semi] = semis as [EventMatch, EventMatch];
    expect(places([semi, final])).toEqual([...firstTwo, "Dee: Semi-finalist"]);
    expect(places([semi, match("BRONZE", eve, dee), final])).toEqual([
      ...firstTwo,
      "Eve: Third place",
      "Dee: Fourth place",
    ]);
    expect(places([final])).toEqual(firstTwo);
  });

  it("never takes someone from the team event", () => {
    const team = [
      match("SF", ann, eve, { team: true }),
      match("BRONZE", fay, eve, { team: true }),
      match("F", bea, ann, { team: true }),
    ];
    expect(places([...team, ...semis, final])).toEqual(places([...semis, final]));
  });

  it("leaves out matches for lower places, and semi-finals that did not lead to the final", () => {
    expect(places([match("SF", eve, fay), ...semis, match("BRONZE", eve, fay), final])).toEqual(
      places([...semis, final]),
    );
  });

  it("stops after the final if the rounds do not add up", () => {
    // A bronze medal match with a finalist in it, as in some qualification events.
    expect(places([...semis, match("BRONZE", ann, cat), final])).toEqual(firstTwo);
    expect(places([...semis, match("SF", ann, eve), final])).toEqual(firstTwo);
  });
});
