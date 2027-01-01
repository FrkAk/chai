// What the specs of Jobs share: the ads on the page, jobs made for one
// test, and the decisions the page sends.
import { test, type Page } from "./fixtures";
import { showChecks } from "./matching";
import { call, go, isPhone, judge, settled } from "./session";

export const unique = (name: string) =>
  `${name} ${test.info().project.name} ${Date.now()}`;
export const ads = (page: Page) =>
  page.locator(".job-cards").getByRole("article");
export const ad = (page: Page, title: string) =>
  ads(page).filter({ hasText: title });
export const titleOf = (page: Page, title: string) =>
  page.locator(".job-cards").getByRole("link", { name: title, exact: true });
export const slip = (page: Page) => page.locator(".ch-slip");
/** Open the line for the reason in the slip of a job just put aside. */
export const sayWhy = (page: Page) =>
  slip(page).getByRole("button", { name: "Say why" }).click();
export const groups = (page: Page) =>
  page.getByRole("tablist", { name: "New jobs" });
export const group = (page: Page, name: string) =>
  groups(page).getByRole("tab", { name });
export const sign = (page: Page, name: string) =>
  page.getByRole("heading", { name });
export const triageOf = async (page: Page, id: string) =>
  (await call(page, `/jobs/${id}`)).triage as string;
export const keptAt = async (page: Page, id: string) =>
  (await call(page, `/jobs/${id}`)).verdict.kept_at as string | null;

export async function job(page: Page, title: string, fields: object = {}) {
  return call(page, "/jobs", "POST", {
    title,
    company: "Northwind Data",
    location: "Zurich, Switzerland",
    posting: `${title}. Build reliable services with a small team in Zurich.`,
    ...fields,
  });
}
/** An ad whose check gave no usable answer. */
export async function failedCheck(page: Page) {
  const ad = await job(page, "Library systems engineer", {
    company: "Riverbank Library",
    posting:
      "Maintain the library catalog and the self-service desks. Work with librarians to plan updates and train new staff. One Saturday a month.",
  });
  const refused = await page.request.post("/__e2e__/failed-check");
  if (!refused.ok()) throw Error("Could not set up the refused check.");
  const checks = await showChecks(page, "nothing_waiting");
  await page.goto("about:blank");
  return { route: `jobs?job=${ad.id}`, checks };
}
/** Jobs made for one test, in the order the page shows them. */
export async function jobs(page: Page, tag: string, count: number) {
  for (let index = 0; index < count; index++)
    await job(page, `${tag} ${String(index).padStart(2, "0")}`);
  const { items } = await call(
    page,
    `/jobs?triage=new&sort=found&limit=50&q=${encodeURIComponent(tag)}`,
  );
  return items as { id: string; title: string; version: number }[];
}
/** An agent gives these jobs one verdict. */
export async function rule(
  page: Page,
  ids: string[],
  verdict: "no_fit" | "maybe" | "fits",
) {
  await judge(
    page,
    await Promise.all(
      ids.map(async (id) => ({
        job: await call(page, `/jobs/${id}`),
        verdict,
        reason: "The office is in Zurich.",
        quotes: ["a small team in Zurich"],
        ...(verdict === "no_fit" && { against: "Night shifts" }),
      })),
    ),
  );
}
export const search = (tag: string) => `jobs?q=${encodeURIComponent(tag)}`;
/** Open a route on a clock the test moves, so that a poll comes at once. */
export async function goTimed(page: Page, hash: string) {
  await page.clock.install();
  await page.goto("about:blank");
  await go(page, hash);
  await settled(page);
}
/** Where the answer stands: beside the ad, on a phone below its title. */
export async function answerOn(page: Page) {
  if (!isPhone(page))
    return page.getByRole("complementary", { name: "What to make of it" });
  const fold = page.getByRole("article").locator("details").first();
  await fold.locator("summary").click();
  return fold;
}

/** The decisions the page sends from here on. */
export function decisionsOf(page: Page) {
  const sent: string[] = [];
  page.on("request", (request) => {
    if (/\/jobs\/(bulk|[^/]+\/keep)$/.test(request.url()))
      sent.push(request.url());
  });
  return sent;
}
/**
 * The next decision is saved, and `also` happens, but its answer never comes
 * back.
 */
export const loseAnswer = (page: Page, also?: () => Promise<unknown>) =>
  page.route(
    /\/api\/v1\/jobs\/(bulk|[0-9a-f]+\/keep)$/,
    async (route) => {
      await route.fetch();
      await also?.();
      await route.abort();
    },
    { times: 1 },
  );
/** A promise that a test keeps when it wants to. */
export function hold() {
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  return { held, release: () => release() };
}
