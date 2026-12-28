// One or two players picked. One: their card, their most met opponents and the chart.
// Two: the cards, the win chance and the score, the chart, and every match between them.
// Another player takes the place of the old one without a new page.

import { chartPanel } from "@/components/chart-panel";
import { showErrorIn } from "@/components/notice";
import { loadHistory } from "@/data/load";
import type { PlayerEntry, Players, SurprisesData } from "@/data/types";
import { el } from "@/lib/dom";
import { h2hUrl } from "@/lib/links";
import { listPlaces } from "@/stats/surprises";
import { SHOWN } from "./h2h-match-ups";
import { opponentsPanel } from "./h2h-opponents";
import { createPicker, type Slot } from "./h2h-picker";
import { headToHead } from "./h2h-record";
import { matchesPanel, versusPanel } from "./h2h-view";
import { playerCard } from "./player-card";

const LISTS_URL = `${import.meta.env.BASE_URL}h2h`;

/** The two after a pick in one of the boxes. */
function withPlayer(selected: PlayerEntry[], slot: Slot, player: PlayerEntry): PlayerEntry[] {
  // Someone who is already there: the two change places. With one player nothing changes.
  if (selected.includes(player)) return selected[slot] === player ? selected : [...selected].reverse();
  return slot === 0 ? [player, ...selected.slice(1)] : [...selected.slice(0, 1), player];
}

/** surprises is null if that file did not load. Then only the places on the lists are missing. */
export function comparison(
  entries: PlayerEntry[],
  players: Players,
  surprises: SurprisesData | null,
  start: PlayerEntry[],
): { parts: HTMLElement[]; focusOpponent: () => void } {
  let selected = start;
  /** Counts the choices: a newer one may be ready first, and only the latest is drawn. */
  let latest = 0;

  const back = el("a", { className: "all-match-ups", text: "‹ All match-ups", attrs: { href: LISTS_URL } });
  const picker = createPicker(entries, back, (slot, player) => change(withPlayer(selected, slot, player)));
  const cards = el("div", { className: "cards", attrs: { tabindex: "-1" } });
  /** Win chance and score of two players, or the most met opponents of one. */
  const versusSlot = el("div", { className: "slot" });
  const matchesSlot = el("div", { className: "slot" });
  const { chart, element: chartBox, status } = chartPanel();
  const chartTitle = el("h2", { className: "part-title" });
  chartBox.prepend(chartTitle);

  function change(next: PlayerEntry[]): void {
    if (next === selected) return;
    selected = next;
    void draw();
  }

  /** The button that was pressed is gone after this, so the next Tab starts at the result. */
  function pickRival(player: PlayerEntry): void {
    change(withPlayer(selected, 1, player));
    cards.focus({ preventScroll: true });
  }

  function remove(player: PlayerEntry): void {
    const rest = selected.filter((p) => p !== player);
    if (rest.length === 0) {
      location.assign(LISTS_URL);
      return;
    }
    change(rest);
    picker.focus(1);
  }

  async function draw(): Promise<void> {
    const [a, b] = selected;
    if (!a) return;
    history.replaceState(null, "", h2hUrl(a.player_sk, b?.player_sk));

    picker.update(selected);
    cards.replaceChildren(...selected.map((p, i) => playerCard(p, i + 1, () => remove(p))));
    cards.classList.toggle("pair", b !== undefined);
    chartTitle.textContent = b ? "Ratings over time" : "Rating over time";
    // The win chance needs only the two ratings. The score and the matches come with the histories.
    const places = b && surprises ? listPlaces(surprises[a.gender], a.player_sk, b.player_sk, SHOWN) : [];
    const versus = b ? versusPanel(a, b, places) : null;
    const rivals = b ? null : opponentsPanel(players, pickRival);
    versusSlot.replaceChildren(...[versus?.element, rivals?.element].filter((part) => part !== undefined));
    matchesSlot.replaceChildren();

    const request = ++latest;
    chart.clear();
    status.replaceChildren(el("span", { text: "Loading rating history…" }));
    chartBox.classList.add("is-loading");
    try {
      const chartReady = chart.load();
      chartReady.catch(() => undefined); // Handled below, once the matches are in.
      const files = await Promise.all(selected.map((p) => loadHistory(p.player_sk)));
      if (request !== latest) return;
      // The score and the opponents do not wait for the chart code, which is the largest download.
      rivals?.show(files[0]?.points ?? []);
      if (b) {
        // A's file holds every match A played, so it has all matches against B.
        const record = headToHead(files[0]?.points ?? [], b.player_sk);
        versus?.showRecord(record);
        if (record.matches.length > 0) matchesSlot.replaceChildren(matchesPanel(a, b, record));
      }
      await chartReady;
      if (request !== latest) return;
      chart.show([a, b].flatMap((player, i) => (player ? [{ player, points: files[i]?.points ?? [] }] : [])));
      status.replaceChildren();
    } catch (error) {
      if (request !== latest) return;
      chart.clear();
      // Only without opponents in it: the chart can fail while the matches are here.
      if (!rivals?.element.querySelector("button")) rivals?.element.remove();
      showErrorIn(status, error, () => void draw());
    } finally {
      if (request === latest) chartBox.classList.remove("is-loading");
    }
  }
  void draw();

  return {
    parts: [picker.element, el("div", { className: "comparison" }, [cards, versusSlot, chartBox, matchesSlot])],
    focusOpponent: () => picker.focus(1),
  };
}
