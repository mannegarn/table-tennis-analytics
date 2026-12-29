import { describe, expect, it } from "vitest";
import {
  capitalise,
  countOf,
  formatChance,
  formatDate,
  formatDates,
  formatDay,
  formatDecimal,
  formatExpected,
  formatLongMonth,
  formatMonth,
  formatPercent,
  formatPlace,
  formatScore,
  formatSigned,
  formatWhole,
  formatWholeSigned,
  formText,
  plainText,
  titleCase,
} from "./format";

describe("numbers", () => {
  it("rounds and groups", () => {
    expect(formatWhole(2430.7)).toBe("2,431");
    expect(formatDecimal(2430)).toBe("2,430.0");
    expect(formatPercent(87.23)).toBe("87.2%");
    expect(formatPercent(50)).toBe("50%");
    expect(formatChance(0.573)).toBe("57%");
  });

  it("uses a real minus sign", () => {
    expect(formatSigned(12.34)).toBe("+12.3");
    expect(formatSigned(-4)).toBe("−4.0");
    expect(formatWholeSigned(207)).toBe("+207");
    expect(formatWholeSigned(-104)).toBe("−104");
  });

  it("writes expected wins that add up to the number of matches", () => {
    expect(formatExpected(0.85, 4.15)).toBe("0.9–4.1");
    expect(formatExpected(5.8, 2.2)).toBe("5.8–2.2");
    expect(formatExpected(0, 3)).toBe("0.0–3.0");
  });

  it("counts in words", () => {
    expect(countOf(1, "match", "matches")).toBe("1 match");
    expect(countOf(1200, "match", "matches")).toBe("1,200 matches");
  });

  it("shows form with an arrow, and a change too small to see as ±0", () => {
    expect(formText(12.34)).toEqual({ text: "▲ 12.3", className: "up" });
    expect(formText(-3)).toEqual({ text: "▼ 3.0", className: "down" });
    expect(formText(-0.04)).toEqual({ text: "±0", className: "" });
  });
});

describe("formatScore", () => {
  it("can put the other player's sets first", () => {
    expect(formatScore("4-1")).toBe("4–1");
    expect(formatScore("1-4", true)).toBe("4–1");
    expect(formatScore("3-0", true)).toBe("0–3");
  });

  it("is empty without a score", () => {
    expect(formatScore(null)).toBe("");
    expect(formatScore("")).toBe("");
  });

  it("keeps a text that is not a set score", () => {
    expect(formatScore("walkover", true)).toBe("walkover");
  });
});

describe("dates", () => {
  it("writes a day, and only once what two days share", () => {
    expect(formatDate("2026-03-12")).toBe("12 Mar 2026");
    expect(formatDate(null)).toBe("Unknown date");
    expect(formatDay("2026-03-12")).toBe("12 Mar");
    // A month without a day is what the address and the files use.
    expect([formatMonth("2022-10"), formatLongMonth("2022-10")]).toEqual(["Oct 2022", "October 2022"]);
    expect(formatLongMonth("2022-10-31")).toBe("October 2022");
    // Newer browsers put thin spaces around the dash.
    expect(formatDates("2024-05-13", "2024-05-17")).toMatch(/^13\s?–\s?17 May 2024$/);
  });
});

describe("words", () => {
  it("changes capitals", () => {
    expect(capitalise("highest first")).toBe("Highest first");
    expect(capitalise("")).toBe("");
    expect(titleCase("CHINESE TAIPEI")).toBe("Chinese Taipei");
    expect(titleCase("Hong Kong, China")).toBe("Hong Kong, China");
    expect(titleCase("USA")).toBe("USA");
    expect(titleCase("KOREA DPR")).toBe("Korea DPR");
    expect(titleCase("COTE D'IVOIRE")).toBe("Cote d'Ivoire");
    expect(titleCase("TRINIDAD AND TOBAGO")).toBe("Trinidad and Tobago");
  });

  it("says a place once", () => {
    expect(formatPlace("Beijing", "China")).toBe("Beijing, China");
    expect(formatPlace("Singapore", "Singapore")).toBe("Singapore");
    expect(formatPlace("Macao", "Macao, China")).toBe("Macao, China");
    // Another name for a part of it is not the same place.
    expect(formatPlace("Tunis", "Tunisia")).toBe("Tunis, Tunisia");
    expect([formatPlace(null, "Germany"), formatPlace("Lima", null), formatPlace(null, null)]).toEqual([
      "Germany",
      "Lima",
      "",
    ]);
  });

  it("drops accents for searching", () => {
    expect(plainText("Truls MÖREGÅRDH")).toBe("truls moregardh");
    expect(plainText("Filip WESOŁOWSKI")).toBe("filip wesolowski");
    expect(plainText("Türkiye")).toBe("turkiye");
  });
});
