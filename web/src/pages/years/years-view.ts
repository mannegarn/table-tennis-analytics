// The best of one year: most singles titles, most wins, highest win rates and biggest rating
// rises. The chosen year is in the address (?year=2024).
//
// All of it comes from years.json (app/lib/years.py).

import { choiceGroup } from "@/components/choice-group";
import { controlRow } from "@/components/control-row";
import { beat, factParts, factRow, riseRow } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { infoHint, infoPanel } from "@/components/info-panel";
import { openLine } from "@/components/open-line";
import { showMore } from "@/components/show-more";
import { slidingLists } from "@/components/sliding-lists";
import { thinLink } from "@/components/thin-link";
import type { Gender, YearData, YearRecord, YearsData, YearTitles } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { capitalise, countOf, formatDate, formatLongDate, formatPercent, formatWhole } from "@/lib/format";
import { eventUrl, finalsUrl, h2hUrl, yearMatchesUrl } from "@/lib/links";
import { recordText } from "@/stats/players";
import { SHORT, usualYear } from "./usual-year";

const winRate = ({ wins, losses }: YearRecord): string => formatPercent((100 * wins) / (wins + losses));

/** One panel with a list for the men and one for the women. */
interface List {
  id: string;
  title: string;
  lists: HTMLElement;
  hint: string;
}

function yearLists(data: YearsData, year: YearData, columns: GenderSwitch): List[] {
  // The export gives every player on a list, so this is only for the types.
  const person = (sk: string) =>
    data.players[sk] ?? { player_sk: sk, name: "Unknown", flag_url: null, photo_url: null };
  const isFirst = year === data.years.at(-1);

  /** A line that opens to show the won finals. */
  const titleRow = ({ player, finals, won }: YearTitles, gender: Gender): HTMLElement => {
    const { name } = person(player);
    return openLine(
      factParts({
        player: person(player),
        gender,
        value: String(won.length),
        valueNote: won.length === 1 ? "title" : "titles",
        notes: [`${countOf(finals, "final", "finals")} played`],
      }),
      [
        el(
          "ul",
          { className: "won-finals" },
          won.map(({ event, event_sk, date, loser, score }) =>
            el("li", {}, [
              thinLink(event, eventUrl(event_sk)),
              el("small", {}, [
                thinLink(
                  capitalise(beat(person(loser).name, score)),
                  h2hUrl(player, loser),
                  `Compare ${name} and ${person(loser).name}`,
                ),
                document.createTextNode(`, ${formatDate(date)}`),
              ]),
            ]),
          ),
        ),
        el("p", { className: "title-link" }, [thinLink(`All finals of ${name}`, finalsUrl(player))]),
      ],
    );
  };

  /** It opens the matches of that year, where the same numbers stand on top. */
  const recordRow = (row: YearRecord, gender: Gender, value: string, valueNote: string, note: string): HTMLElement =>
    factRow(
      { player: person(row.player), gender, value, valueNote, notes: [note] },
      yearMatchesUrl(row.player, year.year),
    );

  return [
    {
      id: "titles",
      title: "Most singles titles",
      lists: slidingLists(columns, (gender) => year[gender].titles, titleRow, "None yet."),
      hint: "Every won singles final counts as one title, whether it is a big event or a small one. Open a line to see them.",
    },
    {
      id: "wins",
      title: "Most wins",
      lists: slidingLists(
        columns,
        (gender) => year[gender].wins,
        (row, gender) =>
          recordRow(row, gender, formatWhole(row.wins), "wins", `${recordText(row)}, ${winRate(row)} won`),
        "None yet.",
      ),
      hint: "Open a line to see those matches.",
    },
    {
      id: "win-rates",
      title: "Highest win rates",
      lists: slidingLists(
        columns,
        (gender) => year[gender].rates,
        (row, gender) => recordRow(row, gender, winRate(row), "won", recordText(row)),
        "None yet.",
      ),
      hint: `Players with ${data.min_matches} or more matches in the year. It does not say how strong the opponents were: some play only in one national league.`,
    },
    {
      id: "rises",
      title: "Biggest rating rises",
      lists: slidingLists(
        columns,
        (gender) => year[gender].rises,
        (row, gender) => riseRow({ ...row, player: person(row.player) }, gender, yearMatchesUrl(row.player, year.year)),
        isFirst ? `The ratings start in ${year.year}, so nobody had a sure one before it.` : "None yet.",
      ),
      hint: `From the rating before the first match of the year to the one after the last. Players with ${data.min_matches} or more matches in the year, and a sure rating (± of ${data.max_rd} or less) before the first one.`,
    },
  ];
}

export function yearsPage(data: YearsData, columns: GenderSwitch): HTMLElement[] {
  const usual = usualYear(data.years);
  const names = data.years.map(({ year }) => year);
  /** The panels that show every line. They stay so in another year. */
  const opened = new Set<string>();
  const title = el("h1");
  const lead = el("p", { className: "lead", attrs: { "aria-live": "polite" } });
  const panels = el("div");

  function draw(chosen: string): void {
    const year = data.years.find((each) => each.year === chosen);
    if (!year) return;
    title.textContent = `Best of ${year.year}`;
    document.title = `Best of ${year.year} · PingPongStats`;
    const until = year === data.years[0] ? `, up to ${formatLongDate(year.to)}` : "";
    lead.textContent = `${formatWhole(year.matches)} rated matches, ${formatWhole(year.players)} players and ${countOf(year.finals, "singles final", "singles finals")}${until}.`;
    panels.replaceChildren(
      ...yearLists(data, year, columns).map(({ id, title: heading, lists, hint }) =>
        infoPanel(
          heading,
          [
            showMore(lists, {
              short: SHORT,
              open: opened.has(id),
              onToggle: (open) => (open ? opened.add(id) : opened.delete(id)),
            }),
            infoHint(hint),
          ],
          { id },
        ),
      ),
    );
  }

  const start = readChoice("year", names, usual);
  const choice = choiceGroup(
    "Year",
    names.map((year) => ({ value: year, label: year })),
    start,
    (year) => {
      saveChoice("year", year, usual);
      draw(year);
    },
  );
  draw(start);
  return [
    el("section", { className: "table-hero" }, [
      title,
      lead,
      el("div", { className: "controls" }, [controlRow("Year", choice.element)]),
    ]),
    panels,
  ];
}
