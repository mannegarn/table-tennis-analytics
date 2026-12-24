// "How ratings work" on the About page, with a slider to try it.

import { el } from "@/lib/dom";
import { winChance } from "@/stats/glicko";
import { point, section } from "./parts";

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

export function howItWorks(): HTMLElement {
  return section("ratings", "How ratings work", [
    el("div", { className: "ratings-grid" }, [
      el("div", {}, [
        el("ul", { className: "points" }, [
          point(
            "Wins and losses",
            "Every player starts at 1500. A win raises the rating and a loss lowers it. Beating a higher rated player raises it more than beating a lower rated one.",
          ),
          point(
            "The ± number",
            "This shows how uncertain a rating is. It gets smaller as a player plays more matches, and grows larger over time when the player is inactive.",
          ),
          point(
            "Which matches count",
            "All the competitions below count towards the same rating. Men and women are rated separately. The dataset contains senior singles matches (including team events) from 2021 onward.",
          ),
        ]),
        el("p", { className: "fine" }, [
          document.createTextNode("Ratings are calculated with "),
          el("a", { text: "Glicko-2", attrs: { href: "https://www.glicko.net/glicko.html", rel: "noopener" } }),
          document.createTextNode(", a method by Mark Glickman."),
        ]),
      ]),
      chanceDemo(),
    ]),
  ]);
}
