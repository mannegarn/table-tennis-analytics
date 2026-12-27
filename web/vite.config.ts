import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig } from "vitest/config";

const here = import.meta.dirname;
const src = resolve(here, "src");
/** One small HTML file per page. Its name is the page's address, so this is the site's root. */
const html = resolve(here, "html");

/** Link previews need full addresses, so the live one is written out here. */
const SITE = "https://mannegarn.github.io/table-tennis-analytics/";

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
          ...Object.entries(og).map(([property, content]) => ({ tag: "meta", attrs: { property, content } })),
          { tag: "meta", attrs: { name: "twitter:card", content: "summary_large_image" } },
        ];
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
