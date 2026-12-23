import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig } from "vite";

const root = import.meta.dirname;

export default defineConfig({
  plugins: [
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
