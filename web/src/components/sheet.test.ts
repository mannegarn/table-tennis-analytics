import { describe, expect, it } from "vitest";
import { fallsShut } from "./sheet";

describe("a sheet that is let go", () => {
  it("closes when it was pulled far enough", () => {
    expect(fallsShut(160, 0, 600)).toBe(true);
    expect(fallsShut(140, 0, 600)).toBe(false);
  });

  it("closes after a quick flick, but not after a tap that slipped", () => {
    expect(fallsShut(40, 0.8, 600)).toBe(true);
    expect(fallsShut(40, 0.3, 600)).toBe(false);
    expect(fallsShut(15, 2, 600)).toBe(false);
  });
});
