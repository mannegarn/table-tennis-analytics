import { describe, expect, it } from "vitest";

import { parsePlace } from "./place";

describe("parsePlace", () => {
  it("reads a saved place back", () => {
    const place = { y: 1200, box: 300, rows: [150, 50] };
    expect(parsePlace(JSON.stringify(place))).toEqual(place);
  });

  it("ignores anything that is missing or broken", () => {
    for (const text of [
      null,
      "",
      "{",
      "null",
      "[]",
      '{"y":"12","box":0,"rows":[]}',
      '{"y":-5,"box":0,"rows":[]}',
      '{"y":5,"box":0}',
    ]) {
      expect(parsePlace(text)).toBeNull();
    }
    expect(parsePlace('{"y":5,"box":0,"rows":[50,"x",null]}')?.rows).toEqual([50]);
  });
});
