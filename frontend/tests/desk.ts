import { expect, type Locator, type Page } from "@playwright/test";
import type { Schema } from "../src/api/client";
import { call, isPhone, settled } from "./session";

/** What would be sent for a CV: invented facts, one of them to ask about. */
export const PREVIEW: Schema<"CVPreview"> = {
  look: "classic",
  with_photo: false,
  has_photo: false,
  job: { title: "Engineer", company: "Example", location: "", text: "The ad." },
  language: "en",
  facts: [],
  ask: [
    {
      id: "ask-1",
      title: "Platform engineer",
      organization: "Rollfeld Logistik",
      lines: ["Left Rollfeld after the team was closed."],
      included: false,
    },
  ],
  in_short: [],
  left_out: {
    hidden: 1,
    unchecked: 2,
    no_dates: 0,
  },
  sent: "Write the tailored CV of this candidate for this job.\n\nWish: ",
  digest: "0".repeat(64),
  blocked: null,
};

/** A CV that is being put together, or what came out of it. */
export const run = (
  application_id: string,
  more: Partial<Schema<"CVRun">> = {},
): Schema<"CVRun"> => ({
  id: "run-1",
  application_id,
  provider: "claude",
  language: "en",
  state: "running",
  step: "choosing",
  uses_ai: true,
  reopened: false,
  changed: false,
  code: null,
  reset: null,
  can_make_pdf: false,
  started_at: new Date().toISOString(),
  ended_at: null,
  document_id: null,
  waiting: null,
  ad_changed: false,
  job_content_version: 1,
  to_send: [],
  ...more,
});

/** Give a proposed version its own read, with the PDF of the saved CV. */
export async function proposal(page: Page, id: string, documentId = "new") {
  const { items } = await call(page, `/documents?application_id=${id}`);
  const cv = items.find(({ kind }: { kind: string }) => kind === "cv");
  const paper = await call(page, `/documents/${cv.id}`);
  await page.route(`**/api/v1/documents/${documentId}`, (route) =>
    route.fulfill({
      json: {
        ...paper,
        id: documentId,
        proposed: true,
        revision_number: paper.revision_number + 1,
      },
    }),
  );
  const review = run(id, {
    state: "review",
    step: null,
    document_id: documentId,
    to_send: [
      { quote: "a cover letter", kind: "letter" },
      { quote: "copies of your certificates", kind: "attachment" },
      { quote: "the reference number VG-114", kind: "reference" },
    ],
  });
  /** One editable line and the fact it came from. */
  const phrase = (n: number, text: string, fact: string, why = "") => ({
    id: "line:" + String(n).padStart(32, "0"),
    text,
    words: text,
    edited: false,
    own: false,
    out: false,
    facts: [fact],
    why,
  });
  const draft: Schema<"FreshPage"> = {
    headline: phrase(4, "Developer", "1"),
    summary: phrase(1, "Developer in logistics.", "1"),
    competencies: [phrase(2, "Route planning", "1.1")],
    jobs: [
      {
        entry: "1",
        lines: [
          phrase(
            3,
            "Planned local deliveries.",
            "1.1",
            "They need help with last-mile deliveries.",
          ),
        ],
      },
    ],
    projects: [],
    education: [],
    skills: ["S1"],
    sources: {
      "1": ["job"],
      "1.1": ["delivery"],
      S1: ["python"],
      "2": ["other"],
    },
    questions: ["How many drivers used the plan?"],
    left_out: [{ what: "2", why: "The ad focuses on logistics." }],
  };
  return {
    ...review,
    draft_version: 1,
    page: draft,
    sections: [{ heading: "Work experience", entries: ["1"] }],
    competencies_heading: "Core competencies",
    skills_heading: "Skills",
    cited: {
      "1": "Developer, Windmill Freight, March 2021 to now",
      "1.1": "I planned the delivery routes for our drivers.",
      "2": "Tutor, Northridge College",
      S1: "Python",
    },
  };
}

/** Stub CV writing with invented answers. Change `now` for the next read. */
export async function showWriting(
  page: Page,
  id: string,
  now: Schema<"CVRun"> | null = null,
) {
  await page.route("**/api/v1/career/entries?*kind=language*", (route) =>
    route.fulfill({
      json: {
        items: [
          { id: "eng", title: "English" },
          { id: "deu", title: "German" },
        ],
        total: 2,
      },
    }),
  );
  const shown = {
    now,
    started: null as Schema<"CVStart"> | null,
    photo: false,
  };
  await page.route(`**/api/v1/applications/${id}/cv`, (route) => {
    if (route.request().method() === "POST") {
      shown.started = route.request().postDataJSON();
      shown.now = run(id);
    }
    return route.fulfill({ json: shown.now });
  });
  await page.route(`**/api/v1/applications/${id}/cv/preview*`, (route) => {
    const {
      language = "English",
      wish,
      look = "classic",
      with_photo = false,
    } = route.request().postDataJSON();
    return route.fulfill({
      json: {
        ...PREVIEW,
        language,
        look,
        has_photo: shown.photo,
        with_photo,
        sent: PREVIEW.sent + wish,
      },
    });
  });
  return shown;
}

/** Show one of the sheets, which a phone has in tabs. */
export async function tab(page: Page, name: string) {
  if (isPhone(page)) await page.getByRole("tab", { name, exact: true }).click();
}

/** A phone keeps the ad, priority and stamps behind one press. */
export async function showControls(page: Page) {
  if (!isPhone(page)) return;
  // Paper details can move the fold while the pointer is down.
  await settled(page);
  const fold = page
    .getByRole("region", { name: "This application" })
    .locator("details");
  if ((await fold.getAttribute("open")) === null)
    await fold.locator("summary").click();
}

/** Choose something in the menu of a button. */
export async function pick(page: Page, button: Locator, item: string) {
  // Scrolling closes a menu.
  await button.scrollIntoViewIfNeeded();
  await expect(async () => {
    await button.click();
    await page.getByRole("menuitem", { name: item }).click({ timeout: 1000 });
  }).toPass();
}
/** Choose something that is rarely needed on a desk. */
export const more = (page: Page, item: string) =>
  pick(page, page.locator(".sillrow [aria-label^='More for']"), item);
