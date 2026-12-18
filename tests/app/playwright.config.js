// The app's own pages, driven in a real Chromium.
//
// The site suite (tests/site) drives docs/. This one drives the client: the first-run
// page and the practice canvas are served by src/drishti/client/setup.py from a real
// loopback server, and this suite starts that server itself and talks to it exactly as
// a person's browser does. Nothing here reaches into Python: every assertion is a
// browser fact or a fact the server reported back over its own HTTP API.
//
// What it cannot drive is written in README.md: the pill window, the desktop actor and
// the brain's websocket are not DOM, so a browser cannot touch them.

import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: ".",
  // The practice canvas is a timed lesson and a runner is slower than a laptop; the
  // server itself is given 180 seconds per spec, so the test may not be shorter.
  timeout: 120_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    ...devices["Desktop Chrome"],
    // The page is served on 127.0.0.1 only, by design; there is no base URL because
    // every spec gets a fresh server on a fresh port with a fresh token.
    trace: "retain-on-failure",
    video: "off",
  },
});
