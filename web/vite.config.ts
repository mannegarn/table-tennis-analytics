import { resolve } from "node:path";
import { defineConfig } from "vite";

const root = import.meta.dirname;

export default defineConfig({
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
        // Old address: forwards to h2h.html (src/graphs.ts).
        graphs: resolve(root, "graphs.html"),
      },
    },
  },
});
