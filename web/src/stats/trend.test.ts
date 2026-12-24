import { describe, expect, it } from "vitest";
import { monthlyTrend, smoothTrend } from "./trend";

const match = (date: string, rating: number, rd = 70) => ({ date, rating, rd });
const days = (trend: ReturnType<typeof monthlyTrend>) =>
  trend.map(({ time, rating, rd }) => [new Date(time).toISOString().slice(0, 10), rating, rd]);

describe("monthlyTrend", () => {
  it("takes the last rating of each month, at the end of that month", () => {
    const matches = [
      match("2024-01-10", 2000),
      match("2024-01-31", 2010),
      match("2024-02-01", 1990),
      match("2024-02-01", 2020),
      match("2024-03-05", 2030),
      match("2024-03-09", 2040),
    ];
    expect(days(monthlyTrend(matches))).toEqual([
      ["2024-01-31", 2010, 70],
      ["2024-02-29", 2020, 70],
      // The last month is not over: the line ends at the last match, with the rating of now.
      ["2024-03-09", 2040, 70],
    ]);
  });

  it("stays flat in a break, while the band grows", () => {
    const matches = [match("2023-12-05", 2000, 60), match("2024-06-10", 2050, 90), match("2024-06-20", 2100, 85)];
    expect(days(monthlyTrend(matches))).toEqual([
      ["2023-12-31", 2000, 60],
      ["2024-05-31", 2000, 90],
      ["2024-06-20", 2100, 85],
    ]);
  });

  it("starts at the first match when there is only one month", () => {
    expect(days(monthlyTrend([match("2024-05-03", 1700, 200), match("2024-05-09", 1750, 150)]))).toEqual([
      ["2024-05-03", 1700, 200],
      ["2024-05-09", 1750, 150],
    ]);
  });

  it("copes with one date and with no matches", () => {
    expect(days(monthlyTrend([match("2024-05-03", 1700), match("2024-05-03", 1720)]))).toEqual([
      ["2024-05-03", 1720, 70],
    ]);
    expect(monthlyTrend([])).toEqual([]);
  });
});

describe("smoothTrend", () => {
  const day = 24 * 60 * 60 * 1000;
  // Up, down, flat, up steeply, and up a little.
  const ratings = [2000, 2100, 2060, 2060, 2300, 2310];
  const trend = ratings.map((rating, i) => ({ time: i * 30 * day, rating, rd: 70 + i }));
  const smooth = smoothTrend(trend);

  it("goes through every point of the trend", () => {
    for (const point of trend) expect(smooth).toContainEqual(point);
  });

  it("has a point at least every 3 days, so a zoomed chart shows the line up to its edge", () => {
    const gaps = smooth.slice(1).map((point, i) => point.time - (smooth[i]?.time ?? 0));
    expect(Math.max(...gaps)).toBe(3 * day);
    expect(Math.min(...gaps)).toBeGreaterThan(0);
  });

  it("shows no peak or dip that is not in the trend", () => {
    for (const { time, rating } of smooth) {
      const i = Math.min(Math.floor(time / (30 * day)), ratings.length - 2);
      const [from = 0, to = 0] = ratings.slice(i, i + 2);
      expect(rating).toBeGreaterThanOrEqual(Math.min(from, to) - 1e-9);
      expect(rating).toBeLessThanOrEqual(Math.max(from, to) + 1e-9);
    }
  });

  it("copes with one point and with none", () => {
    expect(smoothTrend(trend.slice(0, 1))).toEqual(trend.slice(0, 1));
    expect(smoothTrend([])).toEqual([]);
  });
});
