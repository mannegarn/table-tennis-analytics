import { readdirSync, readFileSync } from "node:fs";
import { basename, resolve } from "node:path";
import { defineConfig } from "vitest/config";
import { type DataDates, type Day, preparePages, shellHtml } from "./src/components/shell-html";
import { formatDate } from "./src/lib/format";

const here = import.meta.dirname;
const src = resolve(here, "src");
/** One small HTML file per page. Its name is the page's address, so this is the site's root. */
const html = resolve(here, "html");

/** Link previews need full addresses, so the live one is written out here. */
const SITE = "https://mannegarn.github.io/table-tennis-analytics/";

/** The address the site runs under, such as "/table-tennis-analytics/". */
let base = "/";

/** How new the data is, for the pane of About. Read again for each page, so "make web-data" shows at once. */
function dataDates(): DataDates {
  const read = (file: string) => JSON.parse(readFileSync(resolve(here, "public/data", file), "utf8"));
  /** From "2026-12-24", also with a time behind it. It goes into the HTML, so nothing but a date may pass. */
  const day = (text: unknown): Day | null => {
    const iso = typeof text === "string" ? /^\d{4}-\d{2}-\d{2}(?=$| )/.exec(text)?.[0] : undefined;
    return iso ? { iso, text: formatDate(iso) } : null;
  };
  try {
    return {
      updated: day(read("leaderboard.json").snapshot.last_collected_at_utc),
      lastMatch: day(read("about.json").latest_match_date),
    };
  } catch {
    return { updated: null, lastMatch: null }; // Without data yet, every page says that it could not load.
  }
}

export default defineConfig({
  root: html,
  publicDir: resolve(here, "public"),
  // "@/lib/dom" is src/lib/dom.ts. The same alias is in tsconfig.json.
  resolve: {
    alias: [
      { find: /^@\//, replacement: `${src}/` },
      // The HTML files say "/src/...", which is outside their folder.
      { find: /^\/src\//, replacement: `${src}/` },
    ],
  },
  plugins: [
    {
      // What every page's <head> starts with is written once, in src/head.html.
      name: "shared-head",
      transformIndexHtml: {
        order: "pre",
        handler: (html, { server }) => {
          let head = readFileSync(resolve(src, "head.html"), "utf8");
          // The build follows "../src/" from html/. The dev server cannot, and needs the full path.
          if (server) head = head.replaceAll("../src/", `/@fs/${src.replace(/^\//, "")}/`);
          // A function, so a "$" in the file stays as it is.
          return html.replace("<!-- shared head -->", () => head);
        },
      },
    },
    {
      // The top bar, the small tabs and the footer are in the HTML, so they do not wait for code.
      name: "shell",
      configResolved(config) {
        base = config.base;
      },
      transformIndexHtml: {
        order: "pre",
        handler: (page, { filename, server }) => {
          const name = basename(filename, ".html");
          const shell = shellHtml(name === "index" ? "ratings" : name, base, dataDates());
          if (!shell) return page;
          const main = '<main id="app"></main>';
          if (!page.includes(main)) throw new Error(`${filename} has no ${main}`);
          // At the end of the head: the browser looks for the charset in the first 1024 bytes only.
          const rules = {
            tag: "script",
            attrs: { type: "speculationrules" },
            children: preparePages(base),
            injectTo: "head" as const,
          };
          // The build puts all CSS in the head. The dev server adds it with code, too late for the bar.
          const early = ["styles/index.css", "components/search-dialog.css"].map((file) => ({
            tag: "link",
            attrs: { rel: "stylesheet", href: `/@fs/${resolve(src, file).replace(/^\//, "")}` },
          }));
          return {
            html: page.replace(
              main,
              () =>
                `${shell.before}\n    <main id="app"><noscript><p class="note">This site needs JavaScript.</p></noscript></main>\n    ${shell.after}`,
            ),
            tags: server ? [...early, rules] : [rules],
          };
        },
      },
    },
    {
      // Link previews (WhatsApp, LinkedIn and others), from each page's own title
      // and description. No og:url: apps would then drop "?player=..." from a link.
      name: "link-preview",
      transformIndexHtml(html) {
        const title = /<title>(.*?)<\/title>/.exec(html)?.[1];
        const description = /<meta name="description" content="(.*?)"/.exec(html)?.[1];
        if (!title || !description) return []; // graphs.html only forwards.
        const og = {
          "og:type": "website",
          "og:site_name": "PingPongStats",
          "og:title": title,
          "og:description": description,
          "og:image": `${SITE}share.png`, // Made from design/share-image.html.
          "og:image:width": "1200",
          "og:image:height": "630",
          "og:image:alt": "PingPongStats: table tennis player ratings",
        };
        return [
          ...Object.entries(og).map(([property, content]) => ({
            tag: "meta",
            attrs: { property, content },
            injectTo: "head" as const,
          })),
          { tag: "meta", attrs: { name: "twitter:card", content: "summary_large_image" }, injectTo: "head" as const },
        ];
      },
    },
    {
      // The table of the ball game has to be drawn when its page first shows (src/pages/rally/arrive.ts).
      // Here, as the build writes the script tag anew.
      name: "rally-waits",
      transformIndexHtml: {
        order: "post",
        handler: (page, { filename }) =>
          basename(filename) === "rally.html"
            ? page.replaceAll('<script type="module"', '<script type="module" blocking="render"')
            : page,
      },
    },
    {
      // The font licence must travel with the font files, so the built site gets it too.
      name: "font-licence",
      generateBundle() {
        this.emitFile({
          type: "asset",
          fileName: "assets/OFL.txt",
          source: readFileSync(resolve(src, "fonts/OFL.txt")),
        });
      },
    },
  ],
  test: {
    root: here,
    // The tests in browser-tests/ are for Playwright.
    include: ["src/**/*.test.ts"],
  },
  server: {
    port: 5173,
    strictPort: true,
  },
  build: {
    outDir: resolve(here, "dist"),
    emptyOutDir: true,
    rolldownOptions: {
      // Every HTML file in html/ is a page. graphs.html is an old address that forwards.
      input: readdirSync(html)
        .filter((file) => file.endsWith(".html"))
        .map((file) => resolve(html, file)),
    },
  },
});
