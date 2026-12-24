// The calm line in the rating chart: a player's rating at the end of each month.
//
// A rating changes after every match, up to 11 times on one date, and a line through all of
// that hides the trend. The line goes through real ratings, not averages, so it ends at the
// rating the player has now.

import type { HistoryPoint } from "@/data/types";

export interface TrendPoint {
  /** In milliseconds, as the time axis of the chart counts. */
  time: number;
  rating: number;
  rd: number;
}

type Dated = Pick<HistoryPoint, "rating" | "rd"> & { date: string };

/** Last day of the month that is `months` after this date: ("2024-07-26", -1) -> 30 June 2024. */
function monthEnd(date: string, months = 0): number {
  const day = new Date(date);
  return Date.UTC(day.getUTCFullYear(), day.getUTCMonth() + 1 + months, 0);
}

/** One point for each month with a match. Matches must be oldest first, as in the history files. */
export function monthlyTrend(matches: Dated[]): TrendPoint[] {
  const first = matches[0];
  const last = matches.at(-1);
  if (!first || !last) return [];
  const lastTime = Date.parse(last.date);

  const trend: TrendPoint[] = [];
  let before: Dated | null = null;
  for (const [i, match] of matches.entries()) {
    const end = monthEnd(match.date);
    // After a break the rating is still the old one, so the line stays flat until the month they
    // play again. The RD does grow in a break: it is close to the one after the first match back.
    if (before && monthEnd(before.date) < monthEnd(match.date, -1)) {
      trend.push({ time: monthEnd(match.date, -1), rating: before.rating, rd: match.rd });
    }
    const next = matches[i + 1];
    if (!next || monthEnd(next.date) !== end) {
      trend.push({ time: Math.min(end, lastTime), rating: match.rating, rd: match.rd });
    }
    before = match;
  }
  // All in one month: one point is not a line, so start at the first match.
  const start = Date.parse(first.date);
  if (trend.length === 1 && start < lastTime) trend.unshift({ time: start, rating: first.rating, rd: first.rd });
  return trend;
}

const STEP = 3 * 24 * 60 * 60 * 1000;

/**
 * The same line with rounded corners, as a point every 3 days. The chart could round it too, but
 * it drops the points outside the zoom, and with one point a month that cut off the line.
 */
export function smoothTrend(trend: TrendPoint[]): TrendPoint[] {
  const rating = smoothCurve(trend.map((p) => [p.time, p.rating]));
  const rd = smoothCurve(trend.map((p) => [p.time, p.rd]));
  return trend.flatMap((point, i) => {
    const end = trend[i + 1]?.time ?? point.time;
    const between: TrendPoint[] = [];
    for (let time = point.time + STEP; time < end; time += STEP) {
      between.push({ time, rating: rating(i, time), rd: rd(i, time) });
    }
    return [point, ...between];
  });
}

/**
 * A curve through all points that never goes above or below its two neighbours, so it shows no
 * peak that was not there (monotone cubic interpolation, as `curveMonotoneX` in D3).
 * Returns the height at x, which must lie between the points `i` and `i + 1`.
 */
function smoothCurve(points: [x: number, y: number][]): (i: number, x: number) => number {
  const at = (i: number): [number, number] => points[i] ?? [0, 0];
  const width = (i: number): number => at(i + 1)[0] - at(i)[0];
  const slope = (i: number): number => (at(i + 1)[1] - at(i)[1]) / width(i);
  /** How steep the curve is in point i: flat in a peak, a dip and at both ends of a flat part. */
  const steepness = (i: number): number => {
    if (i === 0) return slope(0);
    if (i === points.length - 1) return slope(i - 1);
    const [left, right] = [slope(i - 1), slope(i)];
    if (left * right <= 0) return 0;
    const mean = (left * width(i) + right * width(i - 1)) / (width(i - 1) + width(i));
    return Math.sign(left) * Math.min(2 * Math.abs(left), 2 * Math.abs(right), Math.abs(mean));
  };
  return (i, x) => {
    const t = (x - at(i)[0]) / width(i);
    const [from, to] = [at(i)[1], at(i + 1)[1]];
    const [out, into] = [steepness(i) * width(i), steepness(i + 1) * width(i)];
    return from + (to - from) * t * t * (3 - 2 * t) + out * t * (1 - t) * (1 - t) - into * t * t * (1 - t);
  };
}
