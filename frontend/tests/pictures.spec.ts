import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { screenshotWithPdfs } from "../scripts/capture.mjs";
import { slip } from "./ads";
import { expect, type Page } from "./fixtures";
import { call, go, settled } from "./session";
import { sessionCookies } from "./snapshot";
import { test } from "./workspaces";

// The pictures of the README and the social preview, from the demo:
// `npm run screenshots -- --docs` writes them to docs/images/ and joins the
// frames of the moving one (scripts/screenshots.mjs).
const ROOT = resolve(import.meta.dirname, "../..");
const IMAGES = "docs/images";
/** The demo's job that the pictures follow, from the ad to the stamp. */
const EMPLOYER = "Kestrel Health Data";

test.use({ signedIn: false, viewport: { width: 1200, height: 840 } });
test.setTimeout(200_000);

/** Open chai without movement: in the dark with the street at dawn, or in the light by day. */
async function open(page: Page, session: string, look = "dark") {
  await page.addInitScript((value) => {
    // The frame of a PDF has no storage.
    if (window !== top) return;
    localStorage.setItem("chai-look", value);
    Math.random = () => 0; // the same cats at the same places
    localStorage.setItem("chai-street", value === "dark" ? "dawn" : "day");
    localStorage.setItem("chai-motion", "still");
    localStorage.setItem("chai-you", "fringe");
  }, look);
  await page.context().addCookies(sessionCookies(session));
  await page.goto("/");
}

/** Open a page and wait for the employer, whom every page of the pictures names. */
async function show(page: Page, hash: string) {
  await go(page, hash);
  await settled(page);
  await expect(
    page.getByText(EMPLOYER).filter({ visible: true }).first(),
  ).toBeVisible();
}

/** Capture the page once its papers are visible. */
async function save(page: Page, path: string) {
  // A button under the mouse has another color.
  await page.mouse.move(0, 0);
  // Nothing tells when the browser has drawn a PDF.
  if (await page.locator("iframe, object").count())
    await page.waitForTimeout(2000);
  const file = join(ROOT, path);
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(
    file,
    await screenshotWithPdfs(page, { animations: "disabled" }),
  );
}

const press = (page: Page, name: string) =>
  page.getByRole("button", { name }).filter({ visible: true }).first().click();

/** Open the ad of the job and return the job's id. */
async function openAd(page: Page): Promise<string> {
  const query = `q=${encodeURIComponent(EMPLOYER)}&triage=new&limit=1`;
  const [job] = (await call(page, `/jobs?${query}`)).items;
  await show(page, `jobs?job=${job.id}`);
  return job.id;
}

/** Circle the job, put the demo's CV beside it and open the desk. */
async function openDesk(page: Page, job: string) {
  await press(page, "Circle it");
  await expect(page.getByText(/^Circled/)).toBeVisible();
  await slip(page).getByRole("button", { name: "Close" }).click();
  const path = `/applications?job_id=${job}&limit=1`;
  const [{ id, version }] = (await call(page, path)).items;
  await call(page, `/applications/${id}`, "PATCH", {
    expected_version: version,
    required_documents: ["cv"],
  });
  const pdf = readFileSync(join(ROOT, "backend/chai/demo/demo-cv.pdf"));
  const { uploads } = await call(page, "/documents", "POST", {
    application_id: id,
    kind: "cv",
    title: "CV",
    pdf: { name: "cv.pdf", size: pdf.length },
  });
  const { url, headers } = uploads.pdf;
  expect((await page.request.put(url, { headers, data: pdf })).ok()).toBe(true);
  await show(page, `applications/${id}`);
  return id as string;
}

test("tour", async ({ page, session }) => {
  let frame = 0;
  const next = () => save(page, `frontend/screenshots/tour/${++frame}.png`);
  await open(page, session);
  await show(page, "jobs");
  await next();
  const job = await openAd(page);
  await next();
  const application = await openDesk(page, job);
  await show(page, `jobs?job=${job}`);
  await expect(
    page.getByRole("link", { name: /Solutions engineer/ }),
  ).toBeVisible();
  await next();
  await show(page, `applications/${application}`);
  await next();
  await press(page, "Stamp “Applied”");
  await expect(page.getByText(/^Applied to/)).toBeVisible();
  await slip(page).getByRole("button", { name: "Close" }).click();
  await show(page, `applications/${application}`);
  await next();
  await show(page, "today");
  await page
    .getByRole("region", { name: "Your street" })
    .getByText(EMPLOYER)
    .first()
    .scrollIntoViewIfNeeded();
  // Keep the bottom edge between the employer and the reason it fits.
  await page.locator(".paper-jobs").evaluate((ads: HTMLElement) => {
    ads.style.marginTop = "14px";
  });
  await next();
});

test("job", async ({ page, session }) => {
  await page.setViewportSize({ width: 1200, height: 720 });
  await open(page, session);
  await openAd(page);
  // End below the decision buttons, before the link to the original ad.
  await page.getByRole("main").evaluate((main) => {
    main.style.marginTop = "20px";
  });
  await save(page, `${IMAGES}/job-fits.png`);
});

test("desk", async ({ page, session }) => {
  await page.setViewportSize({ width: 1200, height: 1180 });
  await open(page, session);
  await openDesk(page, await openAd(page));
  await save(page, `${IMAGES}/cv-desk.png`);
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
  test("street", async ({ page, session }) => {
    await open(page, session);
    await show(page, "today");
    await save(page, `${IMAGES}/street-phone.png`);
  });
});

test("social preview", async ({ page, session }) => {
  await page.setViewportSize({ width: 1280, height: 640 });
  await open(page, session, "light");
  await show(page, "today");
  // The logo and what chai does cover the menu, above the street.
  await page.evaluate(() => {
    const band = document.createElement("div");
    band.style.cssText =
      "position:fixed;inset:0 0 auto;z-index:99;height:228px;display:flex;" +
      "align-items:center;justify-content:center;gap:48px;color:#fff;" +
      "background:#111d30;font:64px 'Jersey 15'";
    const logo = new Image();
    logo.src = "/assets/art/brand/wordmark-on-dark-large.png";
    logo.style.height = "180px";
    band.append(logo, "Finds jobs that fit. You apply.");
    document.body.append(band);
    document.body.style.paddingTop = "164px";
    return logo.decode();
  });
  await save(page, `${IMAGES}/social-preview.png`);
});
