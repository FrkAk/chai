import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { screenshotWithPdfs } from "../scripts/capture.mjs";
import { SCREENS } from "./areas/all";
import type { Screen } from "./areas/screen";
import { expect, type Page } from "./fixtures";
import { go, settled } from "./session";
import { sessionCookies } from "./snapshot";
import { test } from "./workspaces";

// Images of every screen for visual review, not a pixel comparison: `npm run
// screenshots` writes them to frontend/screenshots/ (desktop 1440×1000 and
// mobile 390×844, light and dark, and the document screens at 1920 px in
// light). The pictures of the README are in pictures.spec.ts.
// A new screen or a key state (empty, populated, dialog open) gets one line in
// the file of its area (areas/).
//
// The images show a curated synthetic workspace (`dashboard_server.py --demo`:
// one fictional person's job search) or a first run (`--empty`), not the
// browser tests' workspace. Each worker seeds its own.
const ROOT = resolve(import.meta.dirname, "../..");

// Each screen signs in to its own workspace (capture), not the tests' one.
test.use({ signedIn: false });

const VIEWPORTS = {
  desktop: { width: 1440, height: 1000 },
  mobile: { width: 390, height: 844 },
};
// The papers in the middle of a wide window.
const WIDE = { width: 1920, height: 1200 };
const THEMES = ["light", "dark"] as const;

async function capture(
  page: Page,
  session: string,
  screen: Screen,
  path: string,
) {
  if (!screen.signedOut)
    await page.context().addCookies(sessionCookies(session));
  // Open a page of the app first, so a route can read the workspace.
  await page.goto("/");
  await screen.before?.(page);
  const route =
    typeof screen.route === "string" ? screen.route : await screen.route(page);
  await screen.prepare?.(page);
  if (screen.signedOut)
    await expect(page.locator("input[name=password]")).toBeVisible();
  else await go(page, route);
  await settled(page);
  await screen.open?.(page);
  const { width, height } = page.viewportSize()!;
  const fullPage = !(screen.sheet && width < 720);
  // The window grows first: to the whole page on a phone, or its dock would lie
  // across the middle, and to the end of an application's PDFs, which Chrome
  // draws dark below the window.
  if (fullPage) {
    const ends = await page.evaluate((phone) => {
      const pdfs = [...document.querySelectorAll("iframe, object")];
      const all = phone ? [document.documentElement, ...pdfs] : pdfs;
      return all.map((end) => Math.ceil(end.getBoundingClientRect().bottom));
    }, width < 720);
    await page.setViewportSize({ width, height: Math.max(height, ...ends) });
  }
  const image = await screenshotWithPdfs(page, {
    fullPage,
    animations: "disabled",
  });
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, image);
}

for (const [size, viewport] of Object.entries(VIEWPORTS))
  for (const theme of THEMES)
    for (const workspace of ["demo", "empty"] as const)
      test.describe(`${size} ${theme} ${workspace}`, () => {
        test.use({ viewport, workspace, locale: "en-US" });
        // Seeding a workspace takes a while the first time.
        test.setTimeout(200_000);
        test.beforeEach(async ({ page }) => {
          await page.addInitScript((value) => {
            try {
              localStorage.setItem("chai-look", value);
              Math.random = () => 0; // the same cats at the same places
            } catch {}
          }, theme);
        });
        for (const screen of SCREENS) {
          if ((screen.workspace ?? "demo") !== workspace) continue;
          test(screen.name, async ({ page, session }) => {
            const path = join(
              ROOT,
              "frontend/screenshots",
              `${size}-${theme}`,
              `${screen.name}.png`,
            );
            await capture(page, session, screen, path);
          });
        }
      });

test.describe("wide light demo", () => {
  test.use({ viewport: WIDE, workspace: "demo" });
  test.setTimeout(200_000);
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      try {
        localStorage.setItem("chai-look", "light");
        Math.random = () => 0;
      } catch {}
    });
  });
  for (const screen of SCREENS.filter((item) => item.wide))
    test(screen.name, async ({ page, session }) => {
      const path = join(
        ROOT,
        "frontend/screenshots/wide-light",
        `${screen.name}.png`,
      );
      await capture(page, session, screen, path);
    });
});

// The favicon at 16 px in a browser's tab strip, beside other tabs, in both
// schemes and at 1x and 2x: the size at which a mark must still read.
for (const scheme of ["light", "dark"] as const)
  for (const scale of [1, 2])
    test.describe(`tab strip ${scheme} ${scale}x`, () => {
      test.use({
        viewport: { width: 560, height: 56 },
        deviceScaleFactor: scale,
        colorScheme: scheme,
        workspace: "demo",
        // The strip is this test's own drawing, with its own styles.
        bypassCSP: true,
      });
      test("favicon", async ({ page }) => {
        await page.goto("/");
        const icon = await page
          .locator('link[rel="icon"]')
          .getAttribute("href");
        const src = new URL(icon!, page.url()).href;
        const dark = scheme === "dark";
        const tab = (title: string, mark: string, active = false) =>
          `<div class="tab${active ? " on" : ""}">${mark}<span>${title}</span></div>`;
        const dot = (color: string) => `<i style="background:${color}"></i>`;
        await page.setContent(`<!doctype html><style>
            body { margin: 0; font: 12px system-ui, sans-serif;
              color-scheme: ${scheme}; background: ${dark ? "#202124" : "#dee1e6"}; }
            .strip { display: flex; gap: 2px; padding: 8px 8px 0; }
            .tab { display: flex; align-items: center; gap: 8px; width: 120px;
              height: 34px; padding: 0 10px; border-radius: 8px 8px 0 0;
              color: ${dark ? "#e8eaed" : "#3c4043"}; }
            .tab.on { background: ${dark ? "#35363a" : "#ffffff"}; }
            .tab img, .tab i { flex: none; width: 16px; height: 16px; }
            .tab i { border-radius: 50%; }
          </style><div class="strip">
            ${tab("Inbox (3)", dot("#1a73e8"))}
            ${tab("Chai", `<img src="${src}" alt="">`, true)}
            ${tab("Calendar", dot("#188038"))}
            ${tab("Docs", dot("#f9ab00"))}
          </div>`);
        await page.waitForLoadState("networkidle");
        await page.screenshot({
          path: join(
            ROOT,
            "frontend/screenshots/tab-strip",
            `${scheme}-${scale}x.png`,
          ),
        });
      });
    });
