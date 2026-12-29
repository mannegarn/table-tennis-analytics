import { describe, expect, it } from "vitest";
import { eventWithRound, roundName } from "./rounds";

describe("roundName", () => {
  it("writes the round out, and leaves out a plain league match", () => {
    expect(roundName("SF")).toBe("Semi-final");
    expect(roundName("PLAYOFF")).toBe("Play-off");
    expect(roundName("QUAL")).toBe("Qualifying");
    expect(roundName("R256")).toBe("Round of 256");
    expect(roundName("LEAGUE")).toBeNull();
    expect(roundName(null)).toBeNull();
  });

  it("shows a code it does not know as it is", () => {
    expect(roundName("R512")).toBe("R512");
  });
});

describe("eventWithRound", () => {
  it("puts the round behind the event, never a raw code", () => {
    expect(eventWithRound({ event: "WTT Finals", round: "SF" })).toBe("WTT Finals (Semi-final)");
    expect(eventWithRound({ event: "Bundesliga 2025/26", round: "LEAGUE" })).toBe("Bundesliga 2025/26");
    expect(eventWithRound({ event: "WTT Finals", round: null })).toBe("WTT Finals");
  });
});
