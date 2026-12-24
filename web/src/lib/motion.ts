/** .matches is true for people who ask their device for less motion. */
export function lessMotion(): MediaQueryList {
  return matchMedia("(prefers-reduced-motion: reduce)");
}
