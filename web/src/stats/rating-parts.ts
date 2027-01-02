// The parts of the page "How the ratings work" that a link can open. The key is the id there (#win-chance)
// and the text is its heading, so a link always says what you will read.

import { ratingTitle } from "./rating-names";

export const RATING_PARTS = {
  matches: "Matches that count",
  "win-chance": "Win chance",
  "plus-minus": "± (rating deviation)",
  ratings: ratingTitle("match"),
  "set-rating": ratingTitle("sets"),
  "points-rating": ratingTitle("points"),
  "serve-rating": ratingTitle("serve"),
  "receive-rating": ratingTitle("receive"),
  opponents: ratingTitle("opponent"),
  pressure: "Ratings under pressure",
  consistency: "Consistency",
} as const;

export type RatingPart = keyof typeof RATING_PARTS;
