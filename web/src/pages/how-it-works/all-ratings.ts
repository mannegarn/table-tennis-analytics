// The ratings of this site, one tile each: what it counts, and with which rating it can be compared.
// The decisions behind them: docs/adr/0037, 0038 and 0039.

import { el } from "@/lib/dom";
import { bestUrl } from "@/lib/links";
import { RATING_NAMES } from "@/stats/rating-names";
import { RATING_PARTS, type RatingPart } from "@/stats/rating-parts";
import { linkedTile, section } from "./parts";

const OWN_SCALE = "Own scale";
const sameScale = (kind: "match" | "points"): string => `Same scale as ${RATING_NAMES[kind]}`;

interface Rating {
  part: RatingPart;
  line: string;
  scale: string;
  /** Where its list is. */
  url: string;
  bullets: readonly string[];
}

const NEEDS_POINTS = "Needs a record of every point, which not every match has.";

const RATINGS: readonly Rating[] = [
  {
    part: "ratings",
    line: "Who won the match. The main rating of this site.",
    scale: OWN_SCALE,
    url: import.meta.env.BASE_URL,
    bullets: [
      "“Rating” without another word means the match-rating.",
      "A 3–0 win and a 3–2 win count the same.",
      "All win chances come from it.",
    ],
  },
  {
    part: "set-rating",
    line: "The share of sets won.",
    scale: OWN_SCALE,
    url: bestUrl("sets"),
    bullets: ["A 3–1 win counts as 75%.", "A 3–0 win raises it more than a 3–2 win."],
  },
  {
    part: "points-rating",
    line: "The share of points won.",
    scale: OWN_SCALE,
    url: bestUrl("points"),
    bullets: [
      "A clear win raises it more than a close one.",
      "Even the best win only a little over half of all points, so these ratings are closer together.",
      "Points are not known for every match.",
    ],
  },
  {
    part: "serve-rating",
    line: "Points won on the player's own serve.",
    scale: sameScale("points"),
    url: bestUrl("serving", "strongest"),
    bullets: [
      "The points-rating plus a change.",
      "The change goes up with more points on serve than expected against that opponent.",
      "The usual advantage of serving is taken out first.",
      NEEDS_POINTS,
    ],
  },
  {
    part: "receive-rating",
    line: "Points won on the opponent's serve.",
    scale: sameScale("points"),
    url: bestUrl("receiving", "strongest"),
    bullets: [
      "The points-rating plus a change.",
      "The change goes up with more points when receiving than expected against that opponent.",
      "The usual disadvantage of receiving is taken out first.",
      NEEDS_POINTS,
    ],
  },
  {
    part: "opponents",
    line: "Results against one kind of opponent.",
    scale: sameScale("match"),
    url: bestUrl("left-handers", "strongest"),
    bullets: [
      "One each for left-handers, penholders, defenders and Chinese players.",
      "The match-rating plus a change, which starts at 0.",
      "The change goes up with better results than the win chances said.",
      "After only a few matches it stays close to 0.",
      "Tested on later matches: it clearly improved the win chances only against defenders.",
    ],
  },
  {
    part: "pressure",
    line: "Finals, deciding sets and deuce. Mostly luck.",
    scale: "Own scale each",
    url: bestUrl("finals", "strongest"),
    bullets: [
      "The finals-rating, deciding-set-rating and deuce-rating each count only those matches or sets.",
      "Tested on later matches: their win chances were further off than a coin toss. Those of the match-rating were better.",
    ],
  },
];

export function ratingsSection(): HTMLElement {
  return section("all-ratings", "The ratings", [
    el("p", { className: "section-lead", text: "All use Glicko-2. Only compare numbers on the same scale." }),
    el(
      "ul",
      { className: "tiles" },
      RATINGS.map(({ part, line, scale, url, bullets }) =>
        linkedTile(part, {
          line,
          bullets,
          footer: el("p", { className: "tile-facts" }, [
            el("span", { text: scale }),
            el("a", {
              text: "See the list",
              attrs: { href: url, "aria-label": `See the list: ${RATING_PARTS[part]}` },
            }),
          ]),
        }),
      ),
    ),
  ]);
}
