// What the project is, and how the data gets from a result online to this site: three stages, with the
// tools of each. Only say what runs today.
//
// The logos are in their own colours: Python, PostgreSQL and TypeScript from Devicon (MIT), dbt from
// gilbarbara/logos (CC0) and Polars from pola-rs/polars-static. They are part of the code of this page, so
// nothing is loaded from another site.

import { GITHUB_URL } from "@/components/site-map";
import { el, svgIcon } from "@/lib/dom";
import { howItWorksUrl } from "@/lib/links";
import dbt from "./logos/dbt.svg?raw";
import polars from "./logos/polars.svg?raw";
import postgresql from "./logos/postgresql.svg?raw";
import python from "./logos/python.svg?raw";
import typescript from "./logos/typescript.svg?raw";

interface Stage {
  title: string;
  text: string;
  /** The name, what it does here, and its logo. */
  tools: readonly (readonly [name: string, job: string, logo: string])[];
}

const STAGES: readonly Stage[] = [
  {
    title: "Collection",
    text: "Python collectors pull results from the world tour, national leagues and other events. Raw responses are stored unchanged in PostgreSQL.",
    tools: [
      ["Python", "Collectors", python],
      ["PostgreSQL", "Raw data and models", postgresql],
    ],
  },
  {
    title: "Processing",
    text: "dbt cleans and tests the data, and matches players across sources. Glicko-2 ratings are calculated in Python, in match order.",
    tools: [
      ["dbt and SQL", "Models and tests", dbt],
      ["Python and Polars", "Ratings, lists and records", polars],
    ],
  },
  {
    title: "Front end",
    text: "Results are saved as Parquet and exported to JSON for this web app. No live database connection.",
    tools: [["TypeScript and Vite", "Static site on GitHub Pages", typescript]],
  },
];

export function intro(): HTMLElement {
  return el("section", { className: "project-intro" }, [
    el("p", {
      text: "Glicko-2 ratings for senior table tennis singles, from world tour, national league and other event results since 2021. Not the official world ranking.",
    }),
    el("p", { className: "project-links" }, [
      el("a", { text: "How the ratings work", attrs: { href: howItWorksUrl() } }),
      el("a", { text: "Code on GitHub ↗", attrs: { href: GITHUB_URL, target: "_blank", rel: "noopener" } }),
    ]),
  ]);
}

function toolName(name: string, logo: string): HTMLElement {
  const picture = svgIcon("tool-logo", logo);
  picture.setAttribute("aria-hidden", "true"); // The name is beside it.
  return el("dt", {}, [picture, document.createTextNode(name)]);
}

export function howItIsBuilt(): HTMLElement {
  const stage = ({ title, text, tools }: Stage): HTMLElement =>
    el("li", { className: "stage panel" }, [
      el("h3", { text: title }),
      el("p", { text }),
      el(
        "dl",
        {},
        tools.map(([name, job, logo]) => el("div", {}, [toolName(name, logo), el("dd", { text: job })])),
      ),
    ]);
  return el("section", { className: "built" }, [
    el("h2", { text: "Data pipeline" }),
    el("ol", { className: "stages" }, STAGES.map(stage)),
  ]);
}
