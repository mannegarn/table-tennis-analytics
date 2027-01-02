// Kernel density estimation and scale transforms for the distributions chart.
//
// Curves are true probability density functions (integrating to 1), so narrow
// scales like serve-rating peak higher than wide ones like match-rating in raw
// mode, while standardised mode puts every curve on mean 0 and SD 1.

export type ScaleMode = "raw" | "mean" | "standard";

export interface DensityInput {
  id: string;
  name: string;
  colorVar: string;
  values: readonly number[];
  mean: number;
  sd: number;
}

export interface DensityCurve {
  id: string;
  name: string;
  colorVar: string;
  points: [number, number][];
  xMin: number;
  xMax: number;
}

/** Positive bandwidth floor when all values are equal or fewer than two exist. */
const FLOOR_BANDWIDTH = 0.1;
/** Padding on each side in multiples of the widest bandwidth, so tails reach zero cleanly. */
const PAD_BANDWIDTHS = 3;
/** Extra points added across the support of a much narrower curve so its peak is never missed. */
const LOCAL_STEPS = 48;
const INV_SQRT_2PI = 1 / Math.sqrt(2 * Math.PI);

/** Linear-interpolated quantile on an ascending sorted array. */
function quantile(sorted: readonly number[], p: number): number {
  const pos = (sorted.length - 1) * p;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  const vLo = sorted[lo] ?? 0;
  const vHi = sorted[hi] ?? vLo;
  return vLo + (vHi - vLo) * (pos - lo);
}

/** Silverman's rule of thumb bandwidth for a Gaussian kernel. */
export function silvermanBandwidth(values: readonly number[]): number {
  const n = values.length;
  if (n < 2) return FLOOR_BANDWIDTH;

  let sum = 0;
  for (let i = 0; i < n; i++) sum += values[i]!;
  const mean = sum / n;

  let sq = 0;
  for (let i = 0; i < n; i++) {
    const diff = values[i]! - mean;
    sq += diff * diff;
  }
  const sd = Math.sqrt(sq / (n - 1));
  if (!(sd > 0)) return FLOOR_BANDWIDTH;

  const sorted = [...values].sort((a, b) => a - b);
  const iqr = quantile(sorted, 0.75) - quantile(sorted, 0.25);
  const spread = iqr > 0 ? Math.min(sd, iqr / 1.34) : sd;
  const h = 0.9 * spread * n ** -0.2;
  return h > 0 ? h : FLOOR_BANDWIDTH;
}

/** Shift or standardise values according to the chosen scale mode. */
export function transformValues(values: readonly number[], mean: number, sd: number, mode: ScaleMode): number[] {
  if (mode === "raw") return [...values];
  if (mode === "mean") return values.map((v) => v - mean);
  return values.map((v) => (sd > 0 ? (v - mean) / sd : 0));
}

/** Evenly spaced x-grid covering all non-empty series plus tail padding. */
export function sharedGrid(seriesList: readonly (readonly number[])[], steps = 120): number[] {
  const nonEmpty = seriesList.filter((series) => series.length > 0);
  if (nonEmpty.length === 0 || steps <= 0) return [];

  let min = Number.POSITIVE_INFINITY;
  let max = Number.NEGATIVE_INFINITY;
  let maxH = 0;
  for (const values of nonEmpty) {
    for (let i = 0; i < values.length; i++) {
      const value = values[i]!;
      if (value < min) min = value;
      if (value > max) max = value;
    }
    const h = silvermanBandwidth(values);
    if (h > maxH) maxH = h;
  }

  if (steps === 1) return [(min + max) / 2];

  const pad = PAD_BANDWIDTHS * maxH;
  const lo = min - pad;
  const span = max + pad - lo;
  const grid: number[] = [];
  for (let i = 0; i < steps; i++) {
    grid.push(lo + (span * i) / (steps - 1));
  }
  return grid;
}

/** Gaussian kernel density estimate evaluated at every point of `grid`. */
export function kdeCurve(values: readonly number[], grid: readonly number[], bandwidth?: number): [number, number][] {
  const n = values.length;
  if (n === 0 || grid.length === 0) return [];

  const h = bandwidth !== undefined && bandwidth > 0 ? bandwidth : silvermanBandwidth(values);
  const invH = 1 / h;
  const norm = INV_SQRT_2PI / (n * h);

  const points: [number, number][] = [];
  for (let g = 0; g < grid.length; g++) {
    const x = grid[g]!;
    let sum = 0;
    for (let i = 0; i < n; i++) {
      const z = (x - values[i]!) * invH;
      const z2 = z * z;
      if (z2 < 50) sum += Math.exp(-0.5 * z2);
    }
    points.push([x, sum * norm]);
  }
  return points;
}

/** Merge extra grid points into an ascending grid, dropping near-duplicates. */
function mergeGrid(base: readonly number[], extra: readonly number[], tolerance: number): number[] {
  const all = [...base, ...extra].sort((a, b) => a - b);
  const merged: number[] = [];
  for (const x of all) {
    const prev = merged.at(-1);
    if (prev === undefined || x - prev > tolerance) merged.push(x);
  }
  return merged;
}

/** Compute shared-grid KDE curves for all inputs in the chosen scale mode. */
export function computeCurves(inputs: readonly DensityInput[], mode: ScaleMode, steps = 120): DensityCurve[] {
  if (inputs.length === 0) return [];

  const transformed = inputs.map((input) => transformValues(input.values, input.mean, input.sd, mode));
  let grid = sharedGrid(transformed, steps);
  if (grid.length === 0) {
    return inputs.map(({ id, name, colorVar }) => ({ id, name, colorVar, points: [], xMin: 0, xMax: 0 }));
  }

  const bandwidths = transformed.map((values) => (values.length > 0 ? silvermanBandwidth(values) : 0));
  const lo = grid[0]!;
  const hi = grid.at(-1)!;
  const baseStep = grid.length > 1 ? (hi - lo) / (grid.length - 1) : 0;

  // When a narrow curve sits beside a much wider one (for instance serve-rating
  // beside match-rating in raw mode), add points across the narrow curve's range
  // so every series keeps the same x-grid and its peak stays accurate.
  const extra: number[] = [];
  let minH = Number.POSITIVE_INFINITY;
  for (let i = 0; i < transformed.length; i++) {
    const values = transformed[i]!;
    const h = bandwidths[i]!;
    if (values.length === 0 || !(h > 0)) continue;
    if (h < minH) minH = h;
    if (baseStep > 0 && h < baseStep * 0.75) {
      let sMin = Number.POSITIVE_INFINITY;
      let sMax = Number.NEGATIVE_INFINITY;
      for (const value of values) {
        if (value < sMin) sMin = value;
        if (value > sMax) sMax = value;
      }
      const sLo = Math.max(lo, sMin - PAD_BANDWIDTHS * h);
      const sHi = Math.min(hi, sMax + PAD_BANDWIDTHS * h);
      const sSpan = sHi - sLo;
      if (sSpan > 0) {
        for (let k = 0; k < LOCAL_STEPS; k++) {
          extra.push(sLo + (sSpan * k) / (LOCAL_STEPS - 1));
        }
      }
    }
  }
  if (extra.length > 0) {
    const tolerance = Math.min((hi - lo) * 1e-9, minH * 1e-3);
    grid = mergeGrid(grid, extra, tolerance);
  }

  const xMin = grid[0]!;
  const xMax = grid.at(-1)!;

  return inputs.map((input, i) => ({
    id: input.id,
    name: input.name,
    colorVar: input.colorVar,
    points: kdeCurve(transformed[i]!, grid, bandwidths[i] || undefined),
    xMin,
    xMax,
  }));
}
