// The ratings of this site, one tile each: what it counts, and with which rating it can be compared.
// The decisions behind them: docs/adr/0037, 0039 and 0040.

import { el } from "@/lib/dom";
import { bestUrl, consistencyUrl } from "@/lib/links";
import { POINT_DATA } from "@/stats/match-kinds";
import { RATING_NAMES, type RatingKind, typeOf } from "@/stats/rating-names";
import { RATING_PARTS, type RatingPart } from "@/stats/rating-parts";
import { linkedTile, section } from "./parts";

const OWN_SCALE = "own scale";
const sameScale = (kind: "match" | "points"): string => `same scale as ${RATING_NAMES[kind]}`;

interface Rating {
  part: RatingPart;
  kind: RatingKind;
  line: string;
  scale: string;
  /** Where its list is. */
  url: string;
  bullets: readonly string[];
}

const RATINGS: readonly Rating[] = [
  {
    part: "ratings",
    kind: "match",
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
    kind: "sets",
    line: "The share of sets won.",
    scale: OWN_SCALE,
    url: bestUrl("sets"),
    bullets: ["A 3–1 win counts as 75%.", "A 3–2 win can even lower it, when an easier win was expected."],
  },
  {
    part: "points-rating",
    kind: "points",
    line: "The share of points won.",
    scale: OWN_SCALE,
    url: bestUrl("points"),
    bullets: [
      "A clear win raises it more than a close one.",
      "Even the best win only about 55 to 60% of their points, so these ratings are closer together.",
      "Points are not known for every match.",
    ],
  },
  {
    part: "serve-rating",
    kind: "serve",
    line: "Points won on the player's own serve.",
    scale: sameScale("points"),
    url: bestUrl("serving", "strongest"),
    bullets: [
      "The points-rating plus a change.",
      "The change goes up with more points on serve than expected against that opponent.",
      "Why adjusted: on later matches it said more than a rating from only the points on serve.",
      "The usual advantage of serving is taken out first.",
      POINT_DATA,
    ],
  },
  {
    part: "receive-rating",
    kind: "receive",
    line: "Points won on the opponent's serve.",
    scale: sameScale("points"),
    url: bestUrl("receiving", "strongest"),
    bullets: [
      "The points-rating plus a change.",
      "The change goes up with more points when receiving than expected against that opponent.",
      "Why adjusted: on later matches it said more than a rating from only the points when receiving.",
      "The usual disadvantage of receiving is taken out first.",
      POINT_DATA,
    ],
  },
  {
    part: "opponents",
    kind: "opponent",
    line: "Results against one kind of opponent.",
    scale: sameScale("match"),
    url: bestUrl("left-handers", "strongest"),
    bullets: [
      "One each for left-handers, defenders and Chinese players.",
      "Counts only those matches: the rating at which the win chances add up to the matches won.",
      "Why not adjusted: the match-rating plus a change would mostly repeat the Ratings page.",
      "All matches count the same, old or new. It shows who has done best, not who would win today.",
      "One win and one loss against an average opponent are added, so a player who won every match has a rating too.",
      "The ± is large after few matches, most of all against defenders.",
    ],
  },
  {
    part: "pressure",
    kind: "finals",
    line: "Finals, deciding sets and deuce. Mostly luck.",
    scale: "different scales",
    url: bestUrl("finals", "strongest"),
    bullets: [
      "The finals-rating, deciding-set-rating and deuce-rating each count only those matches or sets.",
      "The finals-rating works like the opponent-rating: it fits the finals won to how strong each opponent was. It is on the scale of the match-rating.",
      "The other two start at 1,500 and move after each match, like the match-rating. Each has its own scale.",
      "Why they are different: only close matches reach a deciding set or deuce, so strong players win fewer of those than their match-rating says. By that measure they would look weak.",
      "Tested on later matches: the win chances of all three were no or hardly better than a coin toss. Those of the match-rating were better.",
    ],
  },
];

export function ratingsSection(): HTMLElement {
  return section("all-ratings", "The ratings", [
    el("p", {
      className: "section-lead",
      text: "A rating comes from its own matches, sets or points alone. An adjusted rating starts from another rating and adds a change. All use the win chances of Glicko-2. Only compare numbers on the same scale.",
    }),
    el("ul", { className: "tiles" }, [
      ...RATINGS.map(({ part, kind, line, scale, url, bullets }) =>
        linkedTile(part, {
          line,
          bullets,
          footer: el("p", { className: "tile-facts" }, [
            el("span", { text: `${typeOf(kind)}, ${scale}` }),
            el("a", {
              text: "See the list",
              attrs: { href: url, "aria-label": `See the list: ${RATING_PARTS[part]}` },
            }),
          ]),
        }),
      ),
      linkedTile("consistency", {
        line: "How closely a player's results follow the win chances before each match.",
        bullets: [
          "Compares the player's actual match error against the expected error from the win chances of Glicko-2.",
          "1.00 matches what the win chances expect. Under 1.00 is more consistent: the player wins the matches they should and loses the ones they should. Over 1.00 is more streaky, with more upsets both ways.",
          "Counts decided matches where both players had a ± of 100 or less before the match.",
          "The list needs at least 30 counted matches and an active player, with a light pull toward 1.00 so short runs do not distort it.",
        ],
        footer: el("p", { className: "tile-facts" }, [
          el("span", { text: "Ratio, 1.00 is expected" }),
          el("a", {
            text: "See the list",
            attrs: { href: consistencyUrl(), "aria-label": `See the list: ${RATING_PARTS.consistency}` },
          }),
        ]),
      }),
    ]),
  ]);
}
