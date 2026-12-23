import { test, expect } from "./fixtures";
import { startServer, type Server } from "./server";
import { answerAt, go, heading } from "./session";

// A dashboard opened from a server or NAS by its own name, while the public URL
// names 127.0.0.1: the server refuses the name and says which variable to set.
// Chromium resolves the synthetic name to this machine; WebKit has no such
// option, so its projects leave this file out (playwright.config.ts).
const NAS = "nas.example.test";
test.use({
  signedIn: false,
  launchOptions: { args: [`--host-resolver-rules=MAP ${NAS} 127.0.0.1`] },
});

let server: Server;
test.beforeAll(async () => {
  test.setTimeout(120_000);
  server = await startServer({
    empty: true,
    env: { CHAI_PUBLIC_URL: "http://127.0.0.1:8080" },
    timeout: 110_000,
  });
});
test.afterAll(async () => server?.stop());

test("another address names CHAI_PUBLIC_URL; the server's own signs in", async ({
  page,
}) => {
  const port = new URL(server.url).port;
  const nas = `http://${NAS}:${port}`;
  const refused = await page.goto(nas + "/");
  expect(refused?.status()).toBe(421);
  await expect(page.locator("body")).toContainText(`CHAI_PUBLIC_URL=${nas}`);

  await page.goto(server.url + "/");
  await page.locator("input[name=password]").fill("synthetic-browser-password");
  await page.getByRole("button", { name: "Open the door" }).click();
  await expect(page.locator("h1:visible").first()).toBeVisible();
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "Agents and scripts still use" }),
  ).toHaveCount(0);
});

test.describe("opened from another computer", () => {
  test.use({ signedIn: true, viewport: { width: 1100, height: 800 } });

  test("the header says where everything is saved, inside the window", async ({
    page,
  }) => {
    await go(page, "today");
    const header = page.getByRole("banner");
    await expect(header).toContainText("Saved on this computer");
    await answerAt(page, "http://localhost.example.test");
    await page.goto("http://localhost.example.test/#today");
    await expect(heading(page)).toHaveText("Street");
    await expect(header).toContainText("Saved on the computer chai runs on");
    expect(
      await header.evaluate((bar) => bar.scrollWidth - bar.clientWidth),
    ).toBe(0);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });
});
