import { resolve } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { test, expect, type Page } from "@playwright/test";
import react from "@vitejs/plugin-react";
import { createServer, type ViteDevServer } from "vite";

let server: Promise<ViteDevServer> | undefined;

/**
 * Open one of the pages of parts (parts.html). They are not part of the built
 * dashboard, so each worker serves them itself, until it ends.
 */
async function openParts(page: Page, name: string) {
  server ??= createServer({
    configFile: false,
    root: resolve(import.meta.dirname, ".."),
    logLevel: "error",
    plugins: [react()],
    server: { host: "127.0.0.1", port: 0, hmr: false, watch: null },
  }).then((started) => started.listen());
  const [origin] = (await server).resolvedUrls!.local;
  await page.goto(`${origin}parts.html#${name}`);
  await page.locator(".ch-main > *").first().waitFor();
}

/** What a film on the page does now. */
const film = (page: Page) =>
  page
    .locator(".reel > img")
    .first()
    .evaluate((image) => getComputedStyle(image).animationPlayState);

test("a sheet covers the window, stops the pictures and gives the focus back", async ({
  page,
}) => {
  await openParts(page, "states-2-doing");
  expect(await film(page)).toBe("running");
  const button = page.getByRole("button", { name: "Ask before deleting" });
  await button.click();
  const sheet = page.getByRole("dialog", { name: "Delete for good" });
  await expect(sheet).toBeVisible();
  expect(await sheet.boundingBox()).toEqual({
    x: 0,
    y: 0,
    ...page.viewportSize(),
  });
  // The harmless answer has the focus, and the pictures wait.
  await expect(
    sheet.getByRole("button", { name: "Close it instead" }),
  ).toBeFocused();
  expect(await film(page)).toBe("paused");
  await page.keyboard.press("Escape");
  await expect(sheet).toBeHidden();
  await expect(button).toBeFocused();
  expect(await film(page)).toBe("running");
});

test("a press beside a sheet closes it, unless something can be typed in it", async ({
  page,
}) => {
  test.skip(page.viewportSize()!.width < 700, "It fills the phone.");
  await openParts(page, "states-2-doing");
  await page.getByRole("button", { name: "Ask before deleting" }).click();
  await page.mouse.click(5, 300);
  await expect(page.getByRole("dialog")).toBeHidden();
  await page.getByRole("button", { name: "Open a side sheet" }).click();
  await page.mouse.click(5, 300);
  await expect(page.getByRole("dialog")).toBeVisible();
});

test("what was typed in a closed sheet is there again, also after a reload", async ({
  page,
}) => {
  await openParts(page, "states-2-doing");
  const open = page.getByRole("button", { name: "Open a side sheet" });
  const note = page.getByLabel("Your note");
  await open.click();
  await note.fill("Ask for the night bus.");
  await page.keyboard.press("Escape");
  await page.reload();
  await open.click();
  await expect(note).toHaveValue("Ask for the night bus.");
  await page.getByRole("button", { name: "Throw away" }).click();
  await open.click();
  await expect(note).toHaveValue("");
});

test("a menu works by keyboard and by press, and gives the focus back", async ({
  page,
}) => {
  await openParts(page, "states-1-reading");
  const button = page.getByRole("button", { name: "More for Kiln & Co" });
  const menu = page.getByRole("menu", { name: "More for Kiln & Co" });
  await button.focus();
  await page.keyboard.press("ArrowDown");
  await expect(
    menu.getByRole("menuitem", { name: "Open the ad on example.org" }),
  ).toBeFocused();
  // Past the item that cannot be chosen to the last one, and around.
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(
    menu.getByRole("menuitem", { name: /^Delete for good/ }),
  ).toBeFocused();
  await page.keyboard.press("o");
  await expect(
    menu.getByRole("menuitem", { name: "Open the ad on example.org" }),
  ).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(button).toBeFocused();
  // The same button closes what it opened.
  await button.click();
  await expect(menu).toBeVisible();
  const box = (await menu.boundingBox())!;
  const { width, height } = page.viewportSize()!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(width);
  expect(box.y + box.height).toBeLessThanOrEqual(height);
  await button.click();
  await expect(menu).toBeHidden();
});

test("a slip goes by itself, is held, and is taken back with the keyboard", async ({
  page,
}) => {
  await page.clock.install();
  await openParts(page, "states-2-doing");
  const show = page.getByRole("button", { name: "Show a slip" });
  const slip = page.locator(".ch-slip.at");
  await show.click();
  await expect(slip).toContainText("Put aside Customer engineer.");
  await page.clock.runFor(6_100);
  await expect(slip).toBeHidden();
  await show.click();
  await slip.getByRole("button", { name: "Undo" }).focus();
  await page.clock.runFor(20_000);
  await expect(slip).toBeVisible();
  await page.keyboard.press("ControlOrMeta+z");
  await expect(slip).toHaveText(/Taken back/);
  // One that did not work waits, and Escape puts it away.
  await page
    .getByRole("button", { name: "Show one that did not work" })
    .click();
  await page.clock.runFor(60_000);
  await expect(slip).toContainText("could not be changed");
  await page.keyboard.press("Escape");
  await expect(slip).toBeHidden();
});

test("words are added with Enter or by going on, and none twice", async ({
  page,
}) => {
  await openParts(page, "states-3-putting-in");
  const field = page.getByLabel("Add a language");
  const words = page
    .getByRole("group", { name: "Languages you speak" })
    .locator(".ch-word");
  await field.fill("german");
  await field.press("Enter");
  await expect(words).toHaveText([/^English/, /^Turkish/, /^German/]);
  await field.fill("German");
  await page.getByLabel("Choose a password").focus();
  await expect(words).toHaveCount(3);
  await field.fill("Klingonese");
  await field.press("Enter");
  await expect(field).toHaveAttribute("aria-invalid", "true");
  await page.getByRole("button", { name: "Remove English" }).click();
  await expect(
    page.getByRole("button", { name: "Remove Turkish" }),
  ).toBeFocused();
});

test("a day is kept in words, and an unreadable one says how to write it", async ({
  page,
}) => {
  await openParts(page, "states-3-putting-in");
  const day = page.getByRole("textbox", { name: "They close on" });
  await day.fill("3.1.2027");
  await day.blur();
  await expect(day).toHaveValue("3 January 2027");
  // Enter takes the day too: it sends a form without leaving the field.
  await day.fill("4.1.2027");
  await day.press("Enter");
  await expect(day).toHaveValue("4 January 2027");
  await expect(day).toBeFocused();
  await day.fill("3/1/2027");
  await day.press("Enter");
  await expect(page.getByText("Chai cannot read this day.")).toBeVisible();
  await page.getByRole("button", { name: "Today" }).click();
  await expect(day).not.toHaveAttribute("aria-invalid");
});

test("rows are picked one by one and with Shift, and Copy says what it did", async ({
  page,
}) => {
  await openParts(page, "states-1-reading");
  await page.getByRole("checkbox").first().click();
  await page
    .getByRole("checkbox")
    .last()
    .click({ modifiers: ["Shift"] });
  await expect(page.getByText("3 picked")).toBeVisible();
  await page.getByRole("button", { name: "Clear" }).click();
  await expect(page.getByRole("checkbox", { checked: true })).toHaveCount(0);
  for (const name of ["Copy", "Copy EUR 85,000"]) {
    await page.getByRole("button", { name, exact: true }).click();
    await expect(page.getByRole("button", { name: "Copied" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Copied" })).toBeHidden();
  }
});

test("a number that is not known yet is not said", async ({ page }) => {
  await openParts(page, "states-1-reading");
  await expect(page.getByRole("tab", { name: /Put aside$/ })).toHaveText(
    /^…\s*Put aside$/,
  );
});

test("what is for a phone only keeps its own display there, and is nowhere else", async ({
  page,
}) => {
  await openParts(page, "parts-1-reading");
  const phone = page.viewportSize()!.width < 700;
  const display = await page.evaluate(() =>
    ["only-phone", "only-phone ch-row", "no-phone"].map((name) => {
      const part = document.createElement("div");
      part.className = name;
      document.querySelector(".ch-main")!.append(part);
      return getComputedStyle(part).display;
    }),
  );
  expect(display).toEqual(
    phone ? ["block", "flex", "none"] : ["none", "none", "block"],
  );
});

for (const name of [
  "parts-1-reading",
  "parts-2-doing",
  "parts-3-putting-in",
  "states-1-reading",
  "states-2-doing",
  "states-3-putting-in",
])
  test(`${name} fits every window and can be read by everyone`, async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      await openParts(page, name);
      // In full height, or the dock lies over whatever is at the foot.
      const { width } = page.viewportSize()!;
      await page.setViewportSize({ width, height: 4000 });
      const { violations } = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
        .analyze();
      expect(
        violations.map((one) => [one.id, one.nodes.map((node) => node.html)]),
      ).toEqual([]);
    }
    for (const width of [320, 390, 700, 799, 800, 899, 900, 1100, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
        `at ${width}px`,
      ).toBeLessThanOrEqual(width);
    }
  });
