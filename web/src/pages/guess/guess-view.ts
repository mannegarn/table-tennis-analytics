// "Guess the winner": one match at a time, two photos to choose from, then the answer and what
// the ratings had thought. After ten matches the score and a list of all of them.

import { beat } from "@/components/fact-rows";
import { heroTile, infoHint, infoPanel } from "@/components/info-panel";
import { avatar, nameWithFlag } from "@/components/player-ui";
import type { GuessData, GuessMatch } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatChance, formatDate, formatScore } from "@/lib/format";
import { h2hUrl } from "@/lib/links";
import { eventWithRound } from "@/stats/rounds";
import {
  favourite,
  newGame,
  pickMatches,
  picksText,
  ratingsShare,
  readGame,
  readPicks,
  type Side,
  scores,
} from "./game";

const SIDES: readonly Side[] = ["a", "b"];

const PICKS_KEY = "pps-guess";

function savedPicks(game: string): Side[] {
  try {
    return readPicks(sessionStorage.getItem(PICKS_KEY), game);
  } catch {
    return []; // Storage can be blocked (private mode).
  }
}

function savePicks(game: string, picks: readonly Side[]): void {
  try {
    sessionStorage.setItem(PICKS_KEY, picksText(game, picks));
  } catch {
    // Storage can be blocked or full. A reload then starts the ten matches again.
  }
}

const chanceOf = (match: GuessMatch, side: Side): number => (side === "a" ? match.chance_a : 1 - match.chance_a);

function button(text: string, className: string, onClick: () => void): HTMLButtonElement {
  const node = el("button", { className, text, attrs: { type: "button" } });
  node.addEventListener("click", onClick);
  return node;
}

/** What to say about one guess. */
export function verdict(match: GuessMatch, pick: Side): string {
  const ratings = favourite(match) === match.winner;
  if (match.winner === pick) return ratings ? "Right, and so were the ratings." : "Right. The ratings were wrong.";
  return ratings ? "Wrong. The ratings were right." : "Wrong, and so were the ratings.";
}

export function resultTitle({ you, ratings }: { you: number; ratings: number }): string {
  if (you > ratings) return `You beat the ratings, ${you} to ${ratings}`;
  if (you < ratings) return `The ratings beat you, ${ratings} to ${you}`;
  return `A draw: ${you} each`;
}

export function guessPage(app: HTMLElement, data: GuessData): void {
  let game = readGame(location.search);
  let picks = savedPicks(game);
  let matches = pickMatches(data.matches, game);

  const board = el("div", { className: "controls hero-tiles" });
  const slot = el("div");

  function showScore(): void {
    const { you, ratings } = scores(matches, picks);
    const note = picks.length > 0 ? `right of ${picks.length}` : "right so far";
    board.replaceChildren(
      heroTile({ label: "You", value: String(you), note }),
      heroTile({ label: "The ratings", value: String(ratings), note }),
    );
  }

  /** A reload or Back brings the game back. */
  function save(): void {
    history.replaceState(null, "", `${location.pathname}?game=${game}`);
    savePicks(game, picks);
    showScore();
  }

  function start(): void {
    game = newGame();
    picks = [];
    matches = pickMatches(data.matches, game);
    save();
    showMatch(0);
    slot.querySelector<HTMLElement>(".guess-side")?.focus({ preventScroll: true });
  }

  /** Ten balls: green for right, red for wrong, empty for still to come. */
  function progress(now: number): HTMLElement {
    return el("div", { className: "guess-progress" }, [
      el("span", { text: `Match ${now + 1} of ${matches.length}` }),
      el(
        "span",
        { className: "guess-balls", attrs: { "aria-hidden": "true" } },
        matches.map((match, i) => {
          const pick = picks[i];
          const state = pick ? (match.winner === pick ? "is-right" : "is-wrong") : i === now ? "is-now" : "";
          return el("i", { className: state });
        }),
      ),
    ]);
  }

  function showMatch(index: number): void {
    const match = matches[index];
    if (!match) {
      showResult();
      return;
    }
    const answer = el("p", {
      className: "guess-answer",
      text: "Pick the player you think won.",
      attrs: { role: "status" },
    });
    const next = button(index + 1 < matches.length ? "Next match" : "See the result", "btn", () => {
      showMatch(index + 1);
      slot.querySelector<HTMLElement>(".guess-side, .guess-result h2")?.focus({ preventScroll: true });
    });
    next.hidden = true;

    const sides = SIDES.map((side) => {
      const player = data.players[match[side]];
      if (!player) return null;
      const note = el("span", { className: "guess-note" });
      const node = el("button", { className: "guess-side panel", attrs: { type: "button" } }, [
        avatar(player, match.gender, 112),
        nameWithFlag(player.name, player),
        note,
      ]);
      node.addEventListener("click", () => {
        picks = [...picks.slice(0, index), side];
        save();
        reveal(side);
        next.focus({ preventScroll: true });
        // Only on a small screen is it out of view.
        next.scrollIntoView({ block: "nearest" });
      });
      return { side, node, note };
    }).filter((part) => part !== null);

    const progressSlot = el("div", {}, [progress(index)]);
    function reveal(pick: Side): void {
      if (!match) return;
      for (const { side, node, note } of sides) {
        const won = side === match.winner;
        node.disabled = true;
        node.classList.toggle("is-winner", won);
        node.classList.toggle("is-wrong", side === pick && !won);
        note.replaceChildren(
          el("b", { text: won ? `Won ${formatScore(match.score)}` : "Lost" }),
          el("small", { text: `Win chance before: ${formatChance(chanceOf(match, side))}` }),
        );
      }
      answer.textContent = verdict(match, pick);
      next.hidden = false;
      progressSlot.replaceChildren(progress(index));
    }

    slot.replaceChildren(
      el("section", { className: "guess-match" }, [
        progressSlot,
        el("h2", { text: eventWithRound(match), attrs: { id: "guess-title" } }),
        el("p", { className: "guess-when", text: `${formatDate(match.date)}. Who won?` }),
        el(
          "div",
          { className: "guess-sides", attrs: { role: "group", "aria-labelledby": "guess-title" } },
          sides.map(({ node }) => node),
        ),
        el("div", { className: "guess-foot" }, [answer, next]),
      ]),
    );
  }

  /** The same ten matches, without your guesses. */
  function shareButton(): HTMLButtonElement {
    const url = `${location.origin}${location.pathname}?game=${game}`;
    const node = button("Copy a link for a friend", "guess-share", () => {
      navigator.clipboard.writeText(url).then(
        () => {
          node.textContent = "Link copied";
        },
        () => {
          node.textContent = "Could not copy the link";
        },
      );
    });
    return node;
  }

  function showResult(): void {
    const row = (match: GuessMatch, i: number): HTMLElement | null => {
      const winner = data.players[match[match.winner]];
      const loser = data.players[match[match.winner === "a" ? "b" : "a"]];
      if (!winner || !loser) return null;
      const right = picks[i] === match.winner;
      return el("li", {}, [
        el("a", { attrs: { href: h2hUrl(winner.player_sk, loser.player_sk) } }, [
          el("span", { className: "guess-line" }, [
            el("span", { text: `${winner.name} ${beat(loser.name, match.score)}` }),
            el("small", {
              text: `${eventWithRound(match)}. Winner's chance: ${formatChance(chanceOf(match, match.winner))}`,
            }),
          ]),
          el("span", {
            className: right ? "guess-mark is-right" : "guess-mark is-wrong",
            text: right ? "Right" : "Wrong",
          }),
        ]),
      ]);
    };
    const panel = infoPanel(
      resultTitle(scores(matches, picks)),
      [
        el("div", { className: "guess-again" }, [button("Ten new matches", "btn", start), shareButton()]),
        el("ol", { className: "link-list" }, matches.map(row)),
        infoHint(
          `The game picks from ${countOf(data.matches.length, "match", "matches")}: semi-finals and finals of the biggest events since ${data.matches[0]?.date.slice(0, 4)}, where both ratings had a ± of 100 or less and the favourite had a chance of 51% to 80%. Over all of them the ratings are right ${formatChance(ratingsShare(data.matches))} of the time.`,
        ),
      ],
      { className: "guess-result" },
    );
    panel.querySelector("h2")?.setAttribute("tabindex", "-1");
    slot.replaceChildren(panel);
  }

  app.replaceChildren(
    el("section", { className: "table-hero" }, [
      el("h1", { text: "Guess the winner" }),
      el("p", {
        className: "lead",
        text: "Ten big matches against the ratings.",
      }),
      board,
    ]),
    slot,
  );
  save();
  showMatch(picks.length);
}
