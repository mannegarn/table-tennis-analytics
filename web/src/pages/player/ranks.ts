// "Ratings and ranks": every rating and win rate of the player, each with its place on the list. A name
// opens that list. The numbers and places come from app/lib/standings.py and app/lib/consistency.py.

import { infoHint, infoPair, infoPanel } from "@/components/info-panel";
import type { Panel } from "@/components/page-tabs";
import { thinLink } from "@/components/thin-link";
import type { HistoryFile, PlayerConsistency, PlayerEntry, Standing } from "@/data/types";
import { el } from "@/lib/dom";
import { formatPercent, formatWhole, formatWholeSigned } from "@/lib/format";
import { bestUrl, consistencyUrl } from "@/lib/links";
import { KIND_NAMES, LIST_ADDRESS, type ListKey } from "@/stats/match-kinds";
import { noRankReason } from "@/stats/players";
import { ratingTitle } from "@/stats/rating-names";

type Standings = NonNullable<HistoryFile["standings"]>;
type Kind = keyof Standings;

/** Two groups for each half of the panel. */
const HALVES: readonly (readonly { title: string; kinds: readonly (readonly [Kind, string])[] }[])[] = [
  [
    {
      title: "All matches",
      kinds: [
        ["match", ratingTitle("match")],
        ["sets", ratingTitle("sets")],
        ["points", ratingTitle("points")],
      ],
    },
    {
      title: "Serve and receive (adjusted ratings)",
      kinds: [
        ["serve", ratingTitle("serve")],
        ["receive", ratingTitle("receive")],
      ],
    },
  ],
  [
    {
      title: "Against",
      kinds: [
        ["left_handers", KIND_NAMES.left_handers],
        ["choppers", KIND_NAMES.choppers],
        ["chinese", KIND_NAMES.chinese],
      ],
    },
    {
      title: "Under pressure",
      kinds: [
        ["finals", KIND_NAMES.finals],
        ["deciders", KIND_NAMES.deciders],
        ["deuce", KIND_NAMES.deuce],
      ],
    },
  ],
];

/** The list against Chinese players starts without the Chinese players. The places here count them too. */
const listUrl = (kind: Kind): string =>
  kind === "match"
    ? import.meta.env.BASE_URL
    : bestUrl(LIST_ADDRESS[kind satisfies ListKey], "strongest", kind === "chinese" ? "show" : undefined);

/** A number with its place below it: "2,450 ±80" and "#1 of 1,368". */
function cell(value: string | null, extra: string, place: number | undefined, of: number | undefined): HTMLElement {
  if (value === null) return el("td", { text: "–" });
  return el("td", {}, [
    el("span", { className: "standing-value num" }, [
      el("strong", { text: value }),
      extra ? el("small", { text: extra }) : null,
    ]),
    place && of
      ? el("span", { className: `standing-place num${place <= 10 ? " is-top" : ""}` }, [
          el("b", { text: `#${formatWhole(place)}` }),
          document.createTextNode(` of ${formatWhole(of)}`),
        ])
      : el("span", { className: "standing-place", text: "No rank" }),
  ]);
}

/** "±80", or for serve and receive how far it is from the points-rating: "+23". */
const besideRating = ({ rd, change }: Standing): string =>
  change !== undefined ? formatWholeSigned(change) : rd !== undefined ? `±${rd}` : "";

function groupRows(title: string, rows: readonly (readonly [Kind, string, Standing])[]): HTMLElement {
  return el("tbody", {}, [
    el("tr", { className: "standing-group" }, [el("th", { text: title, attrs: { colspan: "3", scope: "rowgroup" } })]),
    ...rows.map(([kind, name, standing]) => {
      const { rating, rate, place, rate_place, of } = standing;
      return el("tr", {}, [
        el("th", { attrs: { scope: "row" } }, [thinLink(name, listUrl(kind))]),
        cell(rating === undefined ? null : formatWhole(rating), besideRating(standing), place, of),
        cell(rate === undefined ? null : formatPercent(rate), "", rate_place, of),
      ]);
    }),
  ]);
}

function consistencyGroup(consistency: PlayerConsistency): HTMLElement {
  return el("tbody", {}, [
    el("tr", { className: "standing-group" }, [
      el("th", { text: "Consistency", attrs: { colspan: "3", scope: "rowgroup" } }),
    ]),
    el("tr", {}, [
      el("th", { attrs: { scope: "row" } }, [thinLink("Consistency", consistencyUrl())]),
      cell(consistency.ratio.toFixed(2), "", consistency.place, consistency.of),
      cell(null, "", undefined, undefined),
    ]),
  ]);
}

export function ranksPanel(
  player: PlayerEntry,
  standings: Standings | undefined,
  consistency?: PlayerConsistency,
): Panel {
  if (!standings && !consistency) return null;
  const tables = HALVES.map((groups, halfIndex) => {
    const bodies = groups.flatMap(({ title, kinds }) => {
      if (!standings) return [];
      const rows = kinds.flatMap(([kind, name]) => {
        const standing = standings[kind];
        return standing ? [[kind, name, standing] as const] : [];
      });
      return rows.length > 0 ? [groupRows(title, rows)] : [];
    });
    if (halfIndex === 0 && consistency) bodies.push(consistencyGroup(consistency));
    if (bodies.length === 0) return null;
    const heads = ["", "Rating", "Won"].map((text) => el("th", { text, attrs: { scope: "col" } }));
    return el("table", { className: "standings" }, [el("thead", {}, [el("tr", {}, heads)]), ...bodies]);
  }).filter((table) => table !== null);
  if (tables.length === 0) return null;
  const usual =
    player.defaultRank === null
      ? `No rank: ${noRankReason(player).toLowerCase()}.`
      : `Ranks are among the active ${player.gender} on each list. A list the player has too few matches for is left out.`;
  const notes = [
    usual,
    standings
      ? "Beside a rating is its ±. The serve-rating and receive-rating are adjusted: the points-rating plus the change beside them. The ratings against opponents and in finals are on the scale of the match-rating. The others cannot be compared with it."
      : null,
    consistency
      ? "Consistency compares actual match error with expected error (1.00 is expected, lower is more consistent)."
      : null,
  ];
  return () =>
    infoPanel("Ratings and ranks", [
      tables.length === 2 ? infoPair(tables) : el("div", {}, tables),
      infoHint(notes.filter(Boolean).join(" ")),
    ]);
}
