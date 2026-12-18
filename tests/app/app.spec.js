// What the app's own pages do in a real browser.
//
// Every spec starts the client's own server (see server.js) and then drives it with
// Chromium: no Python test client, no monkeypatched DOM, no fixture HTML. If a page
// here stops being served, or its own script stops pressing what it named, these fail.

import { test, expect } from "@playwright/test";

import { startPractice } from "./server.js";

let app;

test.beforeEach(async () => {
  app = await startPractice();
});

test.afterEach(async () => {
  await app.stop();
});

test("the first-run page is served by the app and says what this run is", async ({ page }) => {
  await page.goto(app.setupUrl);
  await expect(page).toHaveTitle("Drishti: first run");
  // The hotkey is the app's own constant, read back from the page the client served.
  await expect(page.locator("#hotkeyvalue")).toHaveText(/Ctrl\s*\+\s*Alt\s*\+\s*Space/);
  // The page fills its rows from /api/state on load: "checking..." going away is the
  // page having talked to the server and rendered its answer, not a static string.
  await expect(page.locator("#modelvalue")).not.toHaveText(/checking/i);
  const state = await page.evaluate(async (url) => {
    const answer = await fetch(url + "api/state", { cache: "no-store" });
    return answer.json();
  }, app.setupUrl);
  expect(state.mode).toBe("practice");
  expect(Array.isArray(state.steps)).toBe(true);
  // What the browser sees and what the API reports are the same run.
  await expect(page.locator("#herostatus")).not.toHaveText(/checking what this run can do/i);
});

test("the door refuses a request that carries no token", async ({ request }) => {
  const refused = await request.get(app.origin + "/");
  expect(refused.status()).toBe(404);
  expect(await refused.text()).toContain("no such page");
  // The token'd address is the one that answers, so the refusal above is the door and
  // not a server that was down.
  const served = await request.get(app.setupUrl);
  expect(served.status()).toBe(200);
});

test("a real browser finishes the practice canvas, and the client says so", async ({ page }) => {
  await page.goto(app.url);

  // Lesson 1: the chord, held in the page's own window.
  await page.keyboard.down("Control");
  await page.keyboard.down("Alt");
  await page.keyboard.down(" ");
  await page.waitForTimeout(400);
  await page.keyboard.up(" ");
  await page.keyboard.up("Alt");
  await page.keyboard.up("Control");
  await expect(page.locator("#holdsay")).toContainText("That is the gesture");

  // Lesson 2 and 3: one sentence per control, and the page presses what it named.
  await page.fill("#ask", "tick practice done");
  await page.press("#ask", "Enter");
  await expect(page.locator("#practice-done")).toBeChecked();
  await expect(page.locator("#log")).toContainText("Verified on the canvas");

  await page.fill("#ask", "type hello into the practice note");
  await page.press("#ask", "Enter");
  await expect(page.locator("#practice-note")).toHaveValue("hello");

  await page.fill("#ask", "press finish practice");
  await page.press("#ask", "Enter");
  await expect(page.locator("#done")).toBeVisible();

  // The client's own verdict: the process exits 0 only when the canvas was finished,
  // and prints the record it wrote to disk.
  const { code, record } = await app.finished();
  expect(code, app.stdout()).toBe(0);
  expect(record).not.toBeNull();
  expect(record.done).toBe(true);
  expect(record.seconds_in_practice).toBeGreaterThan(0);
});

test("a sentence that names the wrong control is refused, and nothing is pressed", async ({ page }) => {
  await page.goto(app.url);
  await page.keyboard.down("Control");
  await page.keyboard.down("Alt");
  await page.keyboard.down(" ");
  await page.waitForTimeout(400);
  await page.keyboard.up(" ");
  await page.keyboard.up("Alt");
  await page.keyboard.up("Control");
  await expect(page.locator("#holdsay")).toContainText("That is the gesture");

  // The next control is the tick box; this sentence names the finish button.
  await page.fill("#ask", "press finish practice");
  await page.press("#ask", "Enter");
  await expect(page.locator("#saysay")).toContainText("the next one is");
  await expect(page.locator("#practice-done")).not.toBeChecked();
  await expect(page.locator("#practice-finish")).not.toHaveAttribute("data-finished", "1");
});
