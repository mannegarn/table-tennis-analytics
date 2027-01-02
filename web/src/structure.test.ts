// Checks the rules in web/README.md that the type check and Biome cannot see.
// If one fails, change the code, not the rule. Each message says what to do.

import { existsSync, globSync, readFileSync } from "node:fs";
import { basename, resolve } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = import.meta.dirname;
const code = globSync("**/*.ts", { cwd: SRC }).filter((file) => !file.endsWith(".test.ts"));
const read = (file: string): string => readFileSync(resolve(SRC, file), "utf8");

/** Files that contain this text outside of a comment. */
function filesWith(pattern: RegExp): string[] {
  return code
    .filter((file) =>
      read(file)
        .split("\n")
        .some((line) => !/^\s*(\/\/|\/?\*)/.test(line) && pattern.test(line)),
    )
    .map((file) => file.replaceAll("\\", "/"))
    .sort();
}

describe("stylesheets", () => {
  it("draws every corner of a box with the curve of the site", () => {
    const rules = globSync("**/*.css", { cwd: SRC }).flatMap((file) =>
      [...read(file).matchAll(/[^{}]*\{[^{}]*\}/g)].map(([rule]) => ({ file, rule })),
    );
    const without = rules.filter(
      ({ rule }) => /border-radius:[^;]*var\(--radius/.test(rule) && !rule.includes("corner-shape:"),
    );
    expect(without, "Write corner-shape: var(--corner) below border-radius").toEqual([]);
  });

  const pages = code.filter((file) => /pages[\\/][^\\/]+[\\/]main\.ts$/.test(file) && !file.includes("graphs"));

  it.each(pages)("%s loads the shared look first and its own CSS last", (file) => {
    // The order decides which rule wins. With another one, "npm run dev" and the live site can differ.
    const imports = read(file)
      .split("\n")
      .filter((line) => line.startsWith("import ") || line.startsWith("} from "));
    expect(imports[0]).toBe('import "@/styles/index.css";');
    const firstOwn = imports.findIndex((line) => line.startsWith('import "./'));
    expect(firstOwn).toBeGreaterThan(0);
    expect(imports.slice(firstOwn).every((line) => /^import "\.\/[\w-]+\.css";$/.test(line))).toBe(true);
  });

  it("only styles/index.css loads another CSS file, so a page never takes styles from another page", () => {
    const files = globSync("**/*.css", { cwd: SRC }).map((file) => file.replaceAll("\\", "/"));
    expect(files.filter((file) => /@import/.test(read(file)))).toEqual(["styles/index.css"]);
  });

  it("a component brings its own CSS", () => {
    const shared = read("styles/index.css");
    for (const file of globSync("components/*.css", { cwd: SRC })) {
      const name = basename(file, ".css");
      const script = `components/${name}.ts`;
      const loaded = existsSync(resolve(SRC, script)) && read(script).includes(`import "./${name}.css";`);
      expect(loaded || shared.includes(`components/${name}.css`), `${file} is not loaded by ${name}.ts`).toBe(true);
    }
  });
});

describe("values written in two places", () => {
  it("the head of every page reads the theme under the name that theme.ts saves it", () => {
    const key = /STORAGE_KEY = "([^"]+)"/.exec(read("lib/theme.ts"))?.[1];
    expect(key).toBeTruthy();
    expect(read("head.html")).toContain(`localStorage.getItem("${key}")`);
  });

  it("the switch in the HTML starts with the choice, and at the width, of the working one", () => {
    const early = read("components/show-early.ts");
    const key = /STORAGE_KEY = "([^"]+)"/.exec(read("components/show-choice.ts"))?.[1];
    const width = /TWO_LISTS = "([^"]+)"/.exec(read("components/gender-columns.ts"))?.[1];
    expect(key && width).toBeTruthy();
    expect(early).toContain(`getItem("${key}")`);
    expect(early).toContain(`matchMedia("${width}")`);
  });

  it.each([
    [
      "components/gender-columns.ts",
      "(min-width: 1020px)",
      "components/gender-columns.css",
      "@media (width >= 1020px)",
    ],
    ["components/filter-sheet.ts", "(max-width: 600px)", "components/filter-sheet.css", "@media (max-width: 600px)"],
    [
      "pages/ratings/months/month-panel.ts",
      "(max-width: 600px)",
      "pages/ratings/months.css",
      "@media (max-width: 600px)",
    ],
    [
      "components/scroll-table.ts",
      "(max-width: 640px), (height < 500px)",
      "components/scroll-table.css",
      "@media (max-width: 640px), (height < 500px)",
    ],
  ])("%s and its CSS change the layout at the same width", (script, inScript, css, inCss) => {
    expect(read(script)).toContain(`"${inScript}"`);
    expect(read(css)).toContain(inCss);
  });

  it("the image cache knows every photo server that player-ui.ts asks for a readable copy", () => {
    const hosts = /CORS_IMAGE_HOSTS = new Set\(\[(.*?)\]\)/s.exec(read("components/player-ui.ts"))?.[1];
    const cached = /IMAGE_HOSTS = new Set\(\[(.*?)\]\)/s.exec(read("../public/sw.js"))?.[1];
    for (const [host] of hosts?.matchAll(/"[^"]+"/g) ?? []) expect(cached).toContain(host);
    expect(hosts).toBeTruthy();
  });
});

describe("code in the HTML of every page", () => {
  it.each([
    ["components/tabs-tray.ts", "hangTrays"],
    ["components/show-early.ts", "pressShow"],
  ])("%s has one function that uses nothing from outside itself", (file, name) => {
    // The build writes the function into the page as text (shell-html.ts). An import, or a constant above it,
    // is not there in the browser. Types are fine, but only inside it, so this check stays simple.
    const outside = read(file)
      .split("\n")
      .filter((line) => /^(import|export|const|let|var|function|class|enum)\b/.test(line));
    expect(outside, "Move what it needs into the function").toEqual([`export function ${name}(): void {`]);
  });
});

describe("pages", () => {
  it("every HTML page is in the browser tests", () => {
    const tests = read("../browser-tests/site.ts");
    const pages = globSync("*.html", { cwd: resolve(SRC, "../html") }).map((file) => basename(file, ".html"));
    expect(pages.length).toBeGreaterThan(1);
    // graphs is an old address that forwards. rally has its own tests, and 404 is in shell.spec.ts.
    const elsewhere = new Set(["graphs", "rally", "404"]);
    for (const page of pages.filter((name) => !elsewhere.has(name))) {
      const path = page === "index" ? "" : page;
      expect(tests, `add ${page} to PAGES in browser-tests/site.ts`).toContain(`{ path: "${path}",`);
    }
  });
});

describe("men and women", () => {
  // One look and one way to slide, everywhere. A page passes its lists to listTabs().
  const parts = ["components/gender-columns.ts", "components/list-tabs.ts"];

  it("only the shared parts and the Ratings page make the two columns", () => {
    expect(filesWith(/\bgenderPanel\(/)).toEqual([...parts, "pages/ratings/board.ts"]);
    expect(filesWith(/\bcolumns\.add\(/)).toEqual(["components/list-tabs.ts", "pages/ratings/main.ts"]);
    expect(filesWith(/\bcreateDeck\(/)).toEqual(["components/deck.ts", "components/gender-columns.ts"]);
    expect(filesWith(/"(boards?|deck|board-\w+)[" ]|`board[ -]/)).toEqual(parts);
  });

  it("a page has one pair of lists, with tabs for more, and no lists under each other", () => {
    const pages = filesWith(/\blistTabs\(/).filter((file) => file.startsWith("pages/"));
    expect(pages.length).toBeGreaterThan(5);
    for (const file of pages) expect(read(file).match(/\blistTabs\(/g), file).toHaveLength(1);
  });

  it("no page changes how the columns and their headings look", () => {
    const files = globSync("{pages,styles}/**/*.css", { cwd: SRC }).map((file) => file.replaceAll("\\", "/"));
    const heads = /\.(board-head|board-swap|board-men|board-women|deck)\b|\.boards? *[{,]/;
    const changed = files.filter((file) => heads.test(read(file)));
    // The month stands beside "Men" and "Women" there.
    expect(changed.filter((file) => !file.startsWith("pages/ratings/"))).toEqual([]);
  });

  it("Filters always live in the page header, never inside a column heading", () => {
    const cssFiles = globSync("**/*.css", { cwd: SRC }).map((file) => file.replaceAll("\\", "/"));
    expect(cssFiles.filter((file) => /\.board-head\b[^{}]*\.filter-btn/.test(read(file)))).toEqual([]);
    expect(filesWith(/\bplaceHeadFilters\(/).sort()).toEqual([
      "components/list-tabs.ts",
      "components/player-filter.ts",
    ]);
    // Every page directory with player filters (playersOf / people) must pass `head` to listTabs().
    const dirsWithFilters = new Set(
      filesWith(/\b(?:playersOf|people)\s*:/)
        .filter((file) => file.startsWith("pages/"))
        .map((file) => file.split("/")[1]),
    );
    const listTabFiles = filesWith(/\blistTabs\(/).filter((file) => file.startsWith("pages/"));
    const missingHead = listTabFiles.filter(
      (file) => dirsWithFilters.has(file.split("/")[1]) && !/\blistTabs\([\s\S]*?\bhead\b/.test(read(file)),
    );
    expect(missingHead, "Pass { head } to listTabs() so Filters sits in .page-head").toEqual([]);
  });
});

describe("a list and its opposite", () => {
  it("only components/change-lists.ts makes Risers and Fallers, so a page has both or none", () => {
    expect(filesWith(/"(Risers|Fallers|risers|fallers)"/)).toEqual(["components/change-lists.ts"]);
  });
});

describe("words", () => {
  it("every rating has one name, from stats/rating-names.ts: points-rating, never rating by points", () => {
    const kinds = "match|sets?|points?|serves?|serving|receiv(?:e|ing)|finals?|deuce|opponents?";
    const other = new RegExp(`\\b(?:(?:normal|usual|${kinds}) ratings?|ratings? by (?:the )?(?:${kinds}))\\b`, "gi");
    const files = [...code, ...globSync("../html/*.html", { cwd: SRC })].filter(
      (file) => !file.endsWith("rating-names.ts"),
    );
    const found = files.flatMap((file) => [...read(file).matchAll(other)].map(([words]) => `${file}: ${words}`));
    expect(found).toEqual([]);
  });
});

describe("one place for each risky thing", () => {
  it("only lib/dom.ts uses innerHTML. Use el() for data and svgIcon() for a fixed icon", () => {
    expect(filesWith(/innerHTML|insertAdjacentHTML|outerHTML/)).toEqual(["lib/dom.ts"]);
  });

  it("only data/load.ts downloads data", () => {
    expect(filesWith(/\bfetch\(|XMLHttpRequest/)).toEqual(["data/load.ts"]);
  });

  it("only lazy-chart.ts loads the chart, so a page does not wait for ECharts", () => {
    // Over the whole text, because a long import is split over lines.
    const direct = /^(?:import|export)(?! type)[^;]*?["'](?:\.|@\/components)\/chart["'];/m;
    expect(code.filter((file) => direct.test(read(file)))).toEqual([]);
    expect(filesWith(/import\(".*chart"\)/)).toEqual(["components/lazy-chart.ts"]);
    expect(filesWith(/from "echarts/)).toEqual(["components/chart.ts"]);
  });

  it("only types.ts uses the schema, and only for its types", () => {
    expect(filesWith(/from "(\.|@\/data)\/schema"/)).toEqual(["data/types.ts"]);
    expect(read("data/types.ts")).toContain('import type * as schema from "./schema";');
  });
});
