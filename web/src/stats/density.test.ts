import { describe, expect, it } from "vitest";
import { computeCurves, kdeCurve, sharedGrid, silvermanBandwidth, transformValues } from "./density";

/** Area under a curve by the trapezoidal rule. */
function area(points: readonly [number, number][]): number {
  let sum = 0;
  for (let i = 0; i < points.length - 1; i++) {
    const [x0, y0] = points[i]!;
    const [x1, y1] = points[i + 1]!;
    sum += 0.5 * (y0 + y1) * (x1 - x0);
  }
  return sum;
}

function stats(values: readonly number[]): { mean: number; sd: number } {
  const mean = values.reduce((a, b) => a + b, 0) / values.length;
  const variance = values.reduce((sum, v) => sum + (v - mean) ** 2, 0) / values.length;
  return { mean, sd: Math.sqrt(variance) };
}

describe("transformValues", () => {
  const sample = [1200, 1400, 1500, 1600, 1800];
  const { mean, sd } = stats(sample);

  it("returns a copy in raw mode without mutating the input", () => {
    const out = transformValues(sample, mean, sd, "raw");
    expect(out).toEqual(sample);
    expect(out).not.toBe(sample);
  });

  it("centres the values at mean 0 in mean mode", () => {
    const out = transformValues(sample, mean, sd, "mean");
    const outStats = stats(out);
    expect(outStats.mean).toBeCloseTo(0, 10);
    expect(outStats.sd).toBeCloseTo(sd, 10);
  });

  it("standardises values to mean 0 and sd 1 in standard mode", () => {
    const out = transformValues(sample, mean, sd, "standard");
    const outStats = stats(out);
    expect(outStats.mean).toBeCloseTo(0, 10);
    expect(outStats.sd).toBeCloseTo(1, 10);
  });

  it("returns all zeros in standard mode when sd is 0", () => {
    expect(transformValues([1500, 1500, 1500], 1500, 0, "standard")).toEqual([0, 0, 0]);
  });
});

describe("kdeCurve and sharedGrid", () => {
  it("integrates to approximately 1 for a spread of ratings", () => {
    // Deterministic bell-like set of 100 values around 1500.
    const values: number[] = [];
    for (let i = 0; i < 100; i++) {
      const u = (i + 0.5) / 100;
      const z = Math.log(u / (1 - u)) * 0.55;
      values.push(1500 + 250 * z);
    }
    const grid = sharedGrid([values], 160);
    expect(grid).toHaveLength(160);
    const curve = kdeCurve(values, grid);
    expect(curve).toHaveLength(160);
    expect(area(curve)).toBeCloseTo(1, 2);
    // Peak should lie near 1500 and tails should drop close to 0.
    const peak = curve.reduce((best, p) => (p[1] > best[1] ? p : best), curve[0]!);
    expect(Math.abs(peak[0] - 1500)).toBeLessThan(60);
    expect(curve[0]![1]).toBeLessThan(peak[1] * 0.05);
    expect(curve.at(-1)![1]).toBeLessThan(peak[1] * 0.05);
  });

  it("handles constant values without NaN and integrates close to 1", () => {
    const constant = [1500, 1500, 1500, 1500];
    expect(silvermanBandwidth(constant)).toBeGreaterThan(0);
    const grid = sharedGrid([constant], 120);
    const curve = kdeCurve(constant, grid);
    expect(curve.every(([, y]) => Number.isFinite(y) && y >= 0)).toBe(true);
    expect(area(curve)).toBeCloseTo(1, 2);
  });

  it("handles a single value gracefully", () => {
    const single = [1800];
    expect(silvermanBandwidth(single)).toBeGreaterThan(0);
    const grid = sharedGrid([single], 120);
    const curve = kdeCurve(single, grid);
    expect(curve).toHaveLength(120);
    expect(area(curve)).toBeCloseTo(1, 2);
  });

  it("handles empty inputs cleanly", () => {
    expect(sharedGrid([])).toEqual([]);
    expect(sharedGrid([[]])).toEqual([]);
    expect(kdeCurve([], [0, 1, 2])).toEqual([]);
    expect(kdeCurve([1, 2, 3], [])).toEqual([]);
  });

  it("falls back cleanly when IQR is 0 but SD is positive", () => {
    const mostlyZero = [0, 0, 0, 0, 0, 0, 0, 100];
    const h = silvermanBandwidth(mostlyZero);
    expect(h).toBeGreaterThan(0);
    expect(Number.isFinite(h)).toBe(true);
    const grid = sharedGrid([mostlyZero], 120);
    expect(area(kdeCurve(mostlyZero, grid))).toBeCloseTo(1, 2);
  });
});

describe("computeCurves", () => {
  const wide = Array.from({ length: 80 }, (_, i) => 1100 + i * 15);
  const narrow = Array.from({ length: 80 }, (_, i) => 1460 + i * 1);
  const wideStats = stats(wide);
  const narrowStats = stats(narrow);

  it("shows a sharper peak for narrow series in raw mode and comparable heights in standard mode", () => {
    const inputs = [
      { id: "match", name: "Match-rating", colorVar: "--dist-1", values: wide, ...wideStats },
      { id: "serve", name: "Serve-rating", colorVar: "--dist-4", values: narrow, ...narrowStats },
    ];

    const rawCurves = computeCurves(inputs, "raw");
    expect(rawCurves).toHaveLength(2);
    const [rawWide, rawNarrow] = rawCurves;
    // Both curves share the same x-grid and integrate close to 1.
    expect(rawWide!.points.map(([x]) => x)).toEqual(rawNarrow!.points.map(([x]) => x));
    expect(area(rawWide!.points)).toBeCloseTo(1, 2);
    expect(area(rawNarrow!.points)).toBeCloseTo(1, 2);
    const peakWide = Math.max(...rawWide!.points.map(([, y]) => y));
    const peakNarrow = Math.max(...rawNarrow!.points.map(([, y]) => y));
    expect(peakNarrow).toBeGreaterThan(peakWide * 5);

    const stdCurves = computeCurves(inputs, "standard");
    const [stdWide, stdNarrow] = stdCurves;
    expect(stdWide!.xMin).toBeLessThan(0);
    expect(stdWide!.xMax).toBeGreaterThan(0);
    expect(area(stdWide!.points)).toBeCloseTo(1, 2);
    expect(area(stdNarrow!.points)).toBeCloseTo(1, 2);
    const stdPeakWide = Math.max(...stdWide!.points.map(([, y]) => y));
    const stdPeakNarrow = Math.max(...stdNarrow!.points.map(([, y]) => y));
    // Uniform distributions with identical shape have matching peaks once standardised.
    expect(stdPeakNarrow).toBeCloseTo(stdPeakWide, 2);
  });

  it("handles empty inputs list and empty series inside inputs", () => {
    expect(computeCurves([], "raw")).toEqual([]);
    const out = computeCurves(
      [{ id: "empty", name: "Empty", colorVar: "--dist-1", values: [], mean: 0, sd: 0 }],
      "raw",
    );
    expect(out).toEqual([{ id: "empty", name: "Empty", colorVar: "--dist-1", points: [], xMin: 0, xMax: 0 }]);
  });
});
