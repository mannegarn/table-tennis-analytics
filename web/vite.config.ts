import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig } from "vite";

const root = import.meta.dirname;

/** Link previews need full addresses, so the live one is written out here. */
const SITE = "https://mannegarn.github.io/table-tennis-analytics/";

export default defineConfig({
  plugins: [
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
  server: {
    port: 5173,
    strictPort: true,
  },
  build: {
    rolldownOptions: {
      // One entry per HTML page.
      input: {
        main: resolve(root, "index.html"),
        h2h: resolve(root, "h2h.html"),
        about: resolve(root, "about.html"),
        player: resolve(root, "player.html"),
        recent: resolve(root, "recent.html"),
        // Old address: forwards to h2h.html (src/graphs.ts).
        graphs: resolve(root, "graphs.html"),
      },
    },
  },
});
