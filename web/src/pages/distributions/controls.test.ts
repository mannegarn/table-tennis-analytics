import { describe, expect, it } from "vitest";
import {
  ALL_KINDS,
  ALL_SERIES,
  clearAllKinds,
  DEFAULT_KINDS,
  needsCrossScaleHint,
  parseKinds,
  parseScale,
  selectAllKinds,
  serializeKinds,
  toggleKind,
  writeQuery,
  xAxisLabel,
} from "./controls";
import { formatStat } from "./summary";

describe("series metadata", () => {
  it("lists all 12 kinds with distinct colour variables --dist-1 to --dist-12", () => {
    expect(ALL_KINDS).toHaveLength(12);
    expect(new Set(ALL_KINDS).size).toBe(12);
    expect(ALL_SERIES.map((item) => item.colorVar)).toEqual(Array.from({ length: 12 }, (_, i) => `--dist-${i + 1}`));
  });
});

describe("parseScale", () => {
  it("defaults to raw when missing or unknown", () => {
    expect(parseScale("")).toBe("raw");
    expect(parseScale("?show=women")).toBe("raw");
    expect(parseScale("?scale=unknown")).toBe("raw");
  });

  it("reads valid scale modes", () => {
    expect(parseScale("?scale=raw")).toBe("raw");
    expect(parseScale("?scale=mean")).toBe("mean");
    expect(parseScale("?show=women&scale=standard&kinds=serve")).toBe("standard");
  });
});

describe("parseKinds and serializeKinds", () => {
  it("defaults to match, sets and points when omitted or empty", () => {
    expect(parseKinds("")).toEqual(["match", "sets", "points"]);
    expect(parseKinds("?scale=standard")).toEqual(["match", "sets", "points"]);
    expect(parseKinds("?kinds=")).toEqual(["match", "sets", "points"]);
    expect(parseKinds("?kinds=bogus,unknown")).toEqual(["match", "sets", "points"]);
  });

  it("parses none as an empty selection", () => {
    expect(parseKinds("?kinds=none")).toEqual([]);
  });

  it("deduplicates, filters unknown values, and returns canonical order", () => {
    expect(parseKinds("?kinds=consistency,serve,match,serve,not_real")).toEqual(["match", "serve", "consistency"]);
  });

  it("omits ?kinds= for the default selection regardless of input order", () => {
    expect(serializeKinds(DEFAULT_KINDS)).toBeNull();
    expect(serializeKinds(["points", "match", "sets"])).toBeNull();
  });

  it("writes none for an empty selection and canonical comma-separated keys otherwise", () => {
    expect(serializeKinds([])).toBe("none");
    expect(serializeKinds(["serve", "match"])).toBe("match,serve");
    expect(serializeKinds(selectAllKinds())).toBe(ALL_KINDS.join(","));
  });
});

describe("toggleKind, selectAllKinds and clearAllKinds", () => {
  it("toggles series on and off in canonical order", () => {
    const added = toggleKind(DEFAULT_KINDS, "serve");
    expect(added).toEqual(["match", "sets", "points", "serve"]);

    const removed = toggleKind(added, "sets");
    expect(removed).toEqual(["match", "points", "serve"]);

    const back = toggleKind(removed, "sets");
    expect(back).toEqual(["match", "sets", "points", "serve"]);
  });

  it("selects all 12 or clears all", () => {
    expect(selectAllKinds()).toEqual(ALL_KINDS);
    expect(clearAllKinds()).toEqual([]);
  });
});

describe("writeQuery", () => {
  it("updates only the target parameter and leaves ?show= and ?list= untouched", () => {
    expect(writeQuery("?show=women&list=distributions", "scale", "standard")).toBe(
      "?show=women&list=distributions&scale=standard",
    );
    expect(writeQuery("?show=women&scale=standard", "kinds", "match,serve")).toBe(
      "?show=women&scale=standard&kinds=match,serve",
    );
    expect(writeQuery("?show=women&scale=standard&kinds=match,serve", "kinds", null)).toBe(
      "?show=women&scale=standard",
    );
    expect(writeQuery("?scale=mean", "scale", null)).toBe("");
  });
});

describe("needsCrossScaleHint and xAxisLabel", () => {
  it("shows the cross-scale hint only when consistency and a rating are mixed off standardised scale", () => {
    expect(needsCrossScaleHint(["match", "sets", "points"], "raw")).toBe(false);
    expect(needsCrossScaleHint(["consistency"], "raw")).toBe(false);
    expect(needsCrossScaleHint(["consistency"], "mean")).toBe(false);
    expect(needsCrossScaleHint(["match", "consistency"], "raw")).toBe(true);
    expect(needsCrossScaleHint(["match", "consistency"], "mean")).toBe(true);
    expect(needsCrossScaleHint(["match", "consistency"], "standard")).toBe(false);
    expect(needsCrossScaleHint([], "raw")).toBe(false);
  });

  it("picks the right x-axis label for every scale and selection", () => {
    expect(xAxisLabel(["match"], "standard")).toBe("Standard deviations (σ)");
    expect(xAxisLabel(["consistency"], "standard")).toBe("Standard deviations (σ)");
    expect(xAxisLabel(["match", "consistency"], "mean")).toBe("Difference from mean");
    expect(xAxisLabel(["match", "sets"], "raw")).toBe("Rating");
    expect(xAxisLabel(["consistency"], "raw")).toBe("Consistency ratio");
    expect(xAxisLabel(["match", "consistency"], "raw")).toBe("Value");
  });
});

describe("formatStat", () => {
  it("formats Glicko ratings as whole numbers and consistency to 2 decimals", () => {
    expect(formatStat(1537.9, "match")).toBe("1,538");
    expect(formatStat(261.6, "sets")).toBe("262");
    expect(formatStat(1.003, "consistency")).toBe("1.00");
    expect(formatStat(0.033, "consistency")).toBe("0.03");
  });
});
