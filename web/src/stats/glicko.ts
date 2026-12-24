// Glicko-2 win chance, the same sum as `glicko2_win_probability` in app/lib/glicko.py,
// so the web demo and the Streamlit site show the same number.

/** Converts ratings to the Glicko-2 scale (src/tt_stats/analytics/glicko2.py). */
const GLICKO2_SCALE = 173.7178;
const BASE_RATING = 1500;

/**
 * Chance that player 1 beats player 2, from both ratings and both RDs.
 * A larger combined RD (less sure ratings) pulls the chance towards 50%.
 */
export function winChance(rating1: number, rd1: number, rating2: number, rd2: number): number {
  const mu1 = (rating1 - BASE_RATING) / GLICKO2_SCALE;
  const mu2 = (rating2 - BASE_RATING) / GLICKO2_SCALE;
  const phi = Math.hypot(rd1 / GLICKO2_SCALE, rd2 / GLICKO2_SCALE);
  const g = 1 / Math.sqrt(1 + (3 * phi * phi) / (Math.PI * Math.PI));
  const exponent = -g * (mu1 - mu2);
  if (exponent > 700) return 0;
  if (exponent < -700) return 1;
  return 1 / (1 + Math.exp(exponent));
}
