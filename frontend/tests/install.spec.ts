import { test, expect } from "./fixtures";
import { go } from "./session";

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

test("the page itself holds the icon for the home screen of an iPhone", async ({
  page,
}) => {
  await go(page, "today");
  const file = await page.request.get("/assets/art/brand/app-icon-192.png");
  await expect(page.locator("link[rel=apple-touch-icon]")).toHaveAttribute(
    "href",
    `data:image/png;base64,${(await file.body()).toString("base64")}`,
  );
});
