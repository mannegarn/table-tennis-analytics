// The name of every rating on this site. The rule: "points-rating", never "rating by points" or "points won".
// A text that shows only one kind may say "rating". src/structure.test.ts looks for other names.

export const RATING_NAMES = {
  match: "match-rating",
  sets: "set-rating",
  points: "points-rating",
  serve: "serve-rating",
  receive: "receive-rating",
  opponent: "opponent-rating",
  finals: "finals-rating",
  deciders: "deciding-set-rating",
  deuce: "deuce-rating",
} as const;

export type RatingKind = keyof typeof RATING_NAMES;

/** For a heading or a button: "Points-rating". */
export const ratingTitle = (kind: RatingKind): string => {
  const name = RATING_NAMES[kind];
  return name.charAt(0).toUpperCase() + name.slice(1);
};
