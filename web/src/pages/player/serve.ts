// "Serve and receive": the points this player wins on each, next to the average.

import { infoHint, infoPanel } from "@/components/info-panel";
import type { Panel } from "@/components/page-tabs";
import { thinLink } from "@/components/thin-link";
import type { Gender, ServePoints } from "@/data/types";
import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { bestUrl } from "@/lib/links";
import { SERVE_NAMES } from "@/stats/match-kinds";
import { compareCard, compareCards, compareLine } from "./compare-card";

/** Null without enough points (app/lib/serve_points.py), as for most players outside WTT. */
export function servePanel(serves: ServePoints | undefined, gender: Gender): Panel {
  if (!serves) return null;
  const { matches, serve, receive, average } = serves;
  const card = (title: string, about: string, [won, played]: [number, number], usual: number): HTMLElement =>
    compareCard({
      title,
      about,
      percent: (100 * won) / played,
      mark: usual,
      record: el("span", { text: `${formatWhole(won)} of ${formatWhole(played)} points` }),
      lines: [compareLine(`Average of the ${gender}`, usual, true)],
    });
  return () =>
    infoPanel("Serve and receive", [
      el("p", {
        className: "pl-lead",
        text: `Points won in the ${formatWhole(matches)} matches with a record of every point.`,
      }),
      compareCards([
        card(SERVE_NAMES.serve, "Points on this player's serve.", serve, average),
        card(SERVE_NAMES.receive, "Points on the opponent's serve.", receive, 100 - average),
      ]),
      el("p", { className: "pl-more" }, [thinLink("The best servers", bestUrl("serving"))]),
      infoHint(
        "Every point is known for most WTT matches, and for many in the German Bundesliga of the men and the Japanese T.League.",
      ),
    ]);
}
