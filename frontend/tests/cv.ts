import type { Schema } from "../src/api/client";
import { program, showAi } from "./matching";
import { expect, type Page } from "./fixtures";
import { call } from "./session";

// What the specs of Profile share: the record as the owner's API reads it, and
// the sheets, lines and slips of its pages.

/** The seeded job that is checked except for its last line. */
export const SENIOR = "Senior data engineer";
/** The job before it, still waiting for a check. */
export const JUNIOR = "Software engineer";

/** Every entry, or every line, of the workspace. */
async function all(page: Page, path: string) {
  const items: any[] = [];
  let total = 1;
  while (items.length < total) {
    const next = await call(
      page,
      `/career/${path}?summary=false&limit=200&offset=${items.length}`,
    );
    items.push(...next.items);
    total = next.total;
  }
  return items;
}

/** Everything the CV says. */
export const facts = async (page: Page) => ({
  entries: await all(page, "entries"),
  lines: await all(page, "highlights"),
});

/** The first entry with this title, or undefined. */
export async function entryByTitle(page: Page, title: string) {
  const { items } = await call(
    page,
    `/career/entries?summary=false&q=${encodeURIComponent(title)}`,
  );
  return items.find((item: { title: string }) => item.title === title);
}

/** The lines of an entry, in their order. */
export async function linesOf(page: Page, title: string): Promise<any[]> {
  const { id } = await entryByTitle(page, title);
  const { items } = await call(
    page,
    `/career/highlights?summary=false&limit=200&career_id=${id}`,
  );
  return items.sort(
    (a: { position: number }, b: { position: number }) =>
      a.position - b.position,
  );
}

/** Change an entry as another window does. */
export async function changeEntry(page: Page, title: string, body: object) {
  const { id, version } = await entryByTitle(page, title);
  await call(page, `/career/entries/${id}`, "PATCH", {
    expected_version: version,
    ...body,
  });
}

/** Say something of a fact as another window does. */
export const review = (
  page: Page,
  type: "entry" | "highlight",
  { id, version }: { id: string; version: number },
  said: object,
) =>
  call(page, "/career/review", "PATCH", {
    items: [{ type, id, expected_version: version, ...said }],
  });

/** What the slip at the foot of the window says. */
export const slip = (page: Page, text: string | RegExp) =>
  page.getByRole("status").locator(".ch-slip").filter({ hasText: text });
export const told = (page: Page, text: string | RegExp) =>
  expect(slip(page, text)).toBeVisible();

/** What went wrong on the page; the empty place for it does not count. */
export const alarm = (page: Page) =>
  page.getByRole("alert").filter({ hasText: /\S/ });

/** The sheet with this name. */
export const sheet = (page: Page, name: string | RegExp) =>
  page.getByRole("dialog", { name });
/** Open the sheet of an entry of Profile. */
export async function editEntry(page: Page, title: string) {
  await page
    .getByRole("button", { name: `Edit ${title}`, exact: true })
    .click();
  return sheet(page, /^Edit (work|project|this entry|education)$/);
}
export const keep = (page: Page) =>
  page.getByRole("button", { name: "Keep it", exact: true }).click();

/** Choose something from a menu. It closes when the page moves under it, as it
 * can when the button had to come into view first. */
export const fromMenu = (page: Page, menu: string | RegExp, item: string) =>
  expect(async () => {
    const choice = page.getByRole("menuitem", { name: item });
    if (!(await choice.isVisible()))
      await page.getByRole("button", { name: menu, exact: true }).click();
    await choice.click({ timeout: 1000 });
  }).toPass();

/** Choose something from the menu of a line of the open sheet. */
export async function lineMenu(page: Page, line: number, item: string) {
  await fromMenu(page, `More for line ${line}`, item);
}

/** Give the consent page a connected harness and a fixed answer for an invented CV. */
export async function offerReading(
  page: Page,
  entries: Schema<"CVEntry">[],
  name = "",
) {
  await showAi(page, { claude: program() });
  await page.route("**/career/import/prepare", (route) =>
    route.fulfill({
      json: {
        name: "Alex Example",
        sent: route.request().postDataJSON().text,
        review: [],
      },
    }),
  );
  await page.route("**/career/import/read", (route) =>
    route.fulfill({
      json: {
        profile: { values: name ? { name } : {}, marks: [], lines: [] },
        unused: {},
        questions: [],
        looks_for: [],
        lines: { 1: route.request().postDataJSON().text },
        entries: entries.map((values) => ({ values, marks: [], lines: [1] })),
      },
    }),
  );
}

/** One job at an invented employer, typed once for each of its two projects. */
export async function typeTwice(page: Page) {
  for (const [text, start, end] of [
    ["Put six packing lines on one control system.", "2022-09", "2024-12"],
    ["Brought a new bottling line into service.", "2021-03", "2022-08"],
  ]) {
    const { id } = await call(page, "/career/entries", "POST", {
      title: "Automation engineer",
      organization: "Elm Works",
      dates: { kind: "period", start, end },
    });
    await call(page, "/career/highlights", "POST", { career_id: id, text });
  }
}
/** The question above those two jobs. */
export const oneJob = (page: Page) =>
  page.getByRole("form", { name: "Is this one job with different projects?" });
