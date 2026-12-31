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

/** How a rating is made. A rating comes from its own matches, sets or points alone. An adjusted rating
    starts from another rating and adds a change. Every list of ratings says which of the two it is. */
export const RATING_TYPES = { own: "Rating", adjusted: "Adjusted rating" } as const;

/** The type of each. Only serving and receiving are adjusted (docs/adr/0039 and 0040 say why). */
export const typeOf = (kind: RatingKind): string =>
  RATING_TYPES[kind === "serve" || kind === "receive" ? "adjusted" : "own"];

export type RatingKind = keyof typeof RATING_NAMES;

/** For a heading or a button: "Points-rating". */
export const ratingTitle = (kind: RatingKind): string => {
  const name = RATING_NAMES[kind];
  return name.charAt(0).toUpperCase() + name.slice(1);
};
