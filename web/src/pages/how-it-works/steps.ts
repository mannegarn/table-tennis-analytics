// How a match changes a rating, in four steps, with a slider to try the win chance.

import { el } from "@/lib/dom";
import { winChance } from "@/stats/glicko";
import { linkedTile, section, tile } from "./parts";

/** The ± of both players in the example. About what top players have. */
const EXAMPLE_RD = 75;

/** Slider: the rating gap between two players, and the win chance it means. */
function chanceDemo(): HTMLElement {
  const slider = el("input", {
    attrs: { type: "range", min: "0", max: "500", step: "10", value: "150", id: "gap" },
  });
  const gapText = el("strong", { className: "num" });
  const higher = el("strong", { className: "num" });
  const lower = el("strong", { className: "num" });
  const fill = el("i");
  const show = (): void => {
    const gap = Number(slider.value);
    const chance = Math.round(winChance(1500 + gap, EXAMPLE_RD, 1500, EXAMPLE_RD) * 100);
    gapText.textContent = `${gap} points`;
    higher.textContent = `${chance}%`;
    lower.textContent = `${100 - chance}%`;
    fill.style.width = `${chance}%`;
    slider.setAttribute("aria-valuetext", `${gap} points, ${chance}% to win`);
    slider.style.setProperty("--at", `${gap / 5}%`);
  };
  slider.addEventListener("input", show);
  show();
  return el("div", { className: "chance panel" }, [
    el("h3", { text: "Try the win chance" }),
    el("div", { className: "chance-row" }, [
      el("label", { text: "Rating difference", attrs: { for: "gap" } }),
      gapText,
    ]),
    slider,
    el("div", { className: "chance-row chance-result" }, [
      el("span", {}, [higher, el("span", { text: "Higher rated player wins" })]),
      el("span", {}, [lower, el("span", { text: "Lower rated player wins" })]),
    ]),
    el("div", { className: "chance-bar", attrs: { "aria-hidden": "true" } }, [fill]),
    el("p", { className: "fine", text: `Example with both players at ±${EXAMPLE_RD}.` }),
  ]);
}

/** The title, and whose method it is. */
export function ratingsHead(): HTMLElement {
  return el("section", { className: "page-head" }, [
    el("h1", { text: "How the ratings work" }),
    el("p", { className: "lead" }, [
      document.createTextNode("Ratings are calculated with "),
      el("a", { text: "Glicko-2", attrs: { href: "https://www.glicko.net/glicko.html", rel: "noopener" } }),
      document.createTextNode(", a method by Mark Glickman."),
    ]),
  ]);
}

export function stepsSection(): HTMLElement {
  return section("steps", "From match to rating", [
    el("ol", { className: "tiles steps" }, [
      linkedTile("matches", {
        line: "Senior singles since 2021.",
        bullets: [
          "Singles inside team events count too.",
          "Every competition counts the same.",
          "Men and women are rated separately.",
          "Not rated: walkovers, unfinished matches and matches of one set.",
        ],
      }),
      linkedTile("win-chance", {
        line: "Worked out before each match, from both ratings.",
        bullets: [
          "Equal ratings: 50% each.",
          "The bigger the difference, the higher the chance of the favourite.",
          "The higher the ±, the closer to 50%.",
        ],
      }),
      tile("li", {
        title: "Rating change",
        line: "The winner goes up, the loser goes down.",
        bullets: [
          "Every player starts at 1500 ±350.",
          "An unexpected win moves both ratings further than an expected one.",
          "The higher the ±, the further a rating moves.",
          "Matches count in the order they were played.",
          "With new results, all ratings are recalculated from the first match.",
        ],
      }),
      linkedTile("plus-minus", {
        line: "The uncertainty in a rating.",
        bullets: [
          "Starts at ±350 and gets smaller as a player plays more matches.",
          "Increases each month without a match.",
          "2000 ±50 means most likely between 1900 and 2100: two times the ± on both sides, right about 95% of the time.",
        ],
      }),
    ]),
    chanceDemo(),
  ]);
}
