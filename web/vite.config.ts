import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig } from "vitest/config";

const root = import.meta.dirname;

/** Link previews need full addresses, so the live one is written out here. */
const SITE = "https://mannegarn.github.io/table-tennis-analytics/";

export default defineConfig({
  // "@/lib/dom" is src/lib/dom.ts. The same alias is in tsconfig.json.
  resolve: { alias: { "@": resolve(root, "src") } },
  plugins: [
    {
      // What every page's <head> starts with is written once, in src/head.html.
      name: "shared-head",
      transformIndexHtml: {
        order: "pre",
        // A function, so a "$" in the file stays as it is.
        handler: (html) =>
          html.replace("<!-- shared head -->", () => readFileSync(resolve(root, "src/head.html"), "utf8")),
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
          source: readFileSync(resolve(root, "src/fonts/OFL.txt")),
        });
      },
    },
  ],
  test: {
    // The tests in browser-tests/ are for Playwright.
    include: ["src/**/*.test.ts"],
  },
  server: {
    port: 5173,
    strictPort: true,
  },
  build: {
    rolldownOptions: {
      // Every HTML file in this folder is a page. graphs.html is an old address that forwards.
      input: readdirSync(root)
        .filter((file) => file.endsWith(".html"))
        .map((file) => resolve(root, file)),
    },
  },
});
