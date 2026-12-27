// Browser tests: they build the site and use it like a visitor, in a real Chrome,
// at computer and phone size. Run them with "npm run test:browser".
//
// They need the data (`make web-data`) and, once per computer, a test browser:
// "npx playwright install --with-deps chromium" (it asks for your password).

import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.TEST_PORT ?? 4173);
// The live site runs under /<repo>/, so the tests do too. A link that forgets that fails here.
const BASE = "/table-tennis-analytics/";
const OUT = ".browser-tests";

export default defineConfig({
  testDir: "browser-tests",
  outputDir: `${OUT}/results`,
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: "list",
  use: {
    baseURL: `http://localhost:${PORT}${BASE}`,
    // The photo cache (public/sw.js) would hide requests from the tests.
    serviceWorkers: "block",
    contextOptions: { reducedMotion: "reduce" },
    trace: "retain-on-failure",
  },
  projects: [
    { name: "computer", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 } } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: {
    // Vite reads --outDir from html/, hence the "..".
    command:
      `npx vite build --base=${BASE} --outDir ../${OUT}/site && ` +
      `npx vite preview --base=${BASE} --outDir ../${OUT}/site --port ${PORT} --strictPort`,
    url: `http://localhost:${PORT}${BASE}`,
    reuseExistingServer: false,
  },
});
