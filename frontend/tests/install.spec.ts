import { CAPTURE_CHANNEL } from "../scripts/capture.mjs";
import { test, expect } from "./fixtures";
import { go } from "./session";

// Playwright's default headless shell calls every page installable, so this file
// runs in a whole browser. WebKit has no way to ask and leaves the file out
// (playwright.config.ts).
test.use({ channel: CAPTURE_CHANNEL });

test("a browser finds nothing that stops it from installing chai", async ({
  page,
}) => {
  await go(page, "today");
  const browser = await page.context().newCDPSession(page);
  const { url, errors } = await browser.send("Page.getAppManifest");
  expect(new URL(url).pathname).toBe("/assets/chai.webmanifest");
  expect(errors).toEqual([]);
  const manifest = await page.request.get(url);
  expect(await manifest.json()).toMatchObject({
    name: "Chai",
    id: "/",
    start_url: "/",
  });
  const { installabilityErrors } = await browser.send(
    "Page.getInstallabilityErrors",
  );
  // Each test has a private window, which installs nothing. Nothing else is wrong.
  expect(installabilityErrors.map(({ errorId }) => errorId)).toEqual([
    "in-incognito",
  ]);
});
