import type { Schema } from "../src/api/client";
import { failedCheck, job, rule, unique } from "./ads";
import { test, expect, type Page } from "./fixtures";
import { CHECKING, showChecks } from "./matching";
import {
  call,
  findings,
  fitsViewport,
  go,
  settled,
  themes,
  useTheme,
} from "./session";

// One job goes to the AI because the person wants it. The service answers with
// invented states: no program runs here.
const note = (page: Page) =>
  page.getByRole("complementary", { name: "What to make of it" });
const press = (page: Page, name: string) =>
  note(page).getByRole("button", { name, exact: true });

/** The page asks every 5 seconds while the check is to come. */
const SOON = { timeout: 15_000 };

test("a refused answer gives no opinion and can be checked now", async ({
  page,
}) => {
  await go(page, "today");
  const { route, checks } = await failedCheck(page);
  const sent = await answerPress(page, checks);
  await go(page, route);
  await expect(note(page)).toContainText("The check gave no opinion");
  await expect(note(page)).toContainText(
    "The agent’s answer was incomplete or in the wrong form.",
  );
  await expect(note(page)).not.toContainText("Maybe");
  await press(page, "Check it now").click();
  await expect(note(page).getByRole("status")).toHaveText(
    "Claude reads this ad next.",
  );
  await expect(note(page)).not.toContainText("no opinion");
  expect(sent).toHaveLength(1);
});

type Checks = Schema<"Matching">;

test("after a restore the refusal points to permission until a check is allowed", async ({
  page,
}) => {
  await go(page, "today");
  const { route, checks } = await failedCheck(page);
  Object.assign(checks, {
    state: "not_allowed",
    harness: null,
    enabled: false,
  });
  await go(page, route);
  await expect(note(page)).toContainText(
    "The agent’s answer was incomplete or in the wrong form.",
  );
  await expect(press(page, "Check it now")).toHaveCount(0);
  await expect(
    note(page).getByRole("link", { name: "See what it needs" }),
  ).toHaveAttribute("href", /preparation/);
  await fitsViewport(page);
});

test("the reason for a failed recheck follows the earlier opinion", async ({
  page,
}) => {
  const { id, checks } = await openOff(page);
  await rule(page, [id], "fits");
  checks.asked = [{ job_id: id, state: "failed" }];
  let refusal = "reason_too_long";
  await page.route("**/api/v1/jobs/" + id, async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    json.group.refusal = refusal;
    await route.fulfill({ response, json });
  });
  await page.reload();
  await expect(note(page)).toContainText("Fits what you look for");
  await expect(note(page)).toContainText(
    "The agent’s reason was longer than 600 characters.",
  );
  await expect(note(page)).not.toContainText("Nothing has changed here.");
  await expect(press(page, "Check it again")).toBeVisible();

  refusal = "failed";
  await page.reload();
  await expect(note(page)).toContainText("Fits what you look for");
  await expect(note(page)).toContainText(
    "The check gave no opinion. Nothing has changed here.",
  );
  await expect(note(page)).not.toContainText("600 characters");
  await page.unrouteAll({ behavior: "wait" });
});

/** Answer the press of the button: `refused` is the code of what stops it. */
async function answerPress(page: Page, checks: Checks, refused?: object) {
  const sent: object[] = [];
  await page.route("**/api/v1/matching/retry", (route) => {
    const body = route.request().postDataJSON() as {
      job_id: string;
      take_back: boolean;
    };
    sent.push(body);
    if (refused)
      return route.fulfill({
        status: 409,
        json: { error: { message: "Not now.", details: null, ...refused } },
      });
    checks.state = body.take_back ? "off" : "starting";
    checks.asked = body.take_back
      ? []
      : [{ job_id: body.job_id, state: "waiting" }];
    return route.fulfill({ json: checks });
  });
  return sent;
}

/** The page of a new job while the automatic checks are off. */
async function openOff(page: Page, more: object = {}) {
  await go(page, "today");
  const { id } = await job(page, unique("Check"), more);
  const checks = await showChecks(page, "off", { harness: "claude" });
  await page.goto("about:blank");
  await go(page, `jobs?job=${id}`);
  await settled(page);
  return { id, checks };
}

test("one job is checked while the checks are off, and its opinion takes the place of the button", async ({
  page,
}) => {
  const { id, checks } = await openOff(page);
  const sent = await answerPress(page, checks);
  await expect(note(page)).toContainText("Claude is off for new jobs.");
  await expect(note(page)).toContainText(
    "Only this ad goes to Anthropic, with what you look for and rule out, your languages and some earlier decisions, as you allowed.",
  );
  await press(page, "Check it now").focus();
  await page.keyboard.press("Enter");
  const says = note(page).getByRole("status");
  await expect(says).toHaveText("Claude reads this ad next.");
  await expect(says).toBeFocused();
  await expect(note(page)).not.toContainText("Claude is off");
  await press(page, "Take it back").click();
  await expect(press(page, "Check it now")).toBeFocused();
  await expect(says).toBeHidden();
  await press(page, "Check it now").click();
  await expect(says).toHaveText("Claude reads this ad next.");
  expect(sent).toEqual(
    [false, true, false].map((take_back) => ({ job_id: id, take_back })),
  );
  Object.assign(checks, CHECKING, {
    asked: [{ job_id: id, state: "running" }],
    state: "retry_later",
  });
  await expect(says).toHaveText("Claude is reading this ad.", SOON);
  await expect(press(page, "Take it back")).toBeHidden();
  await says.focus();
  await rule(page, [id], "fits");
  Object.assign(checks, { asked: [], runs: [], checking: false, state: "off" });
  // The line that goes gives the focus to the opinion, and says that it is here.
  const opinion = note(page).getByText("Fits what you look for");
  await expect(opinion).toBeFocused(SOON);
  await expect(says).toHaveText("The opinion is here.");
  await expect(press(page, "Check it again")).toBeVisible();
});

test("a wish that ends without an opinion leaves the focus on the page, and other wishes come first", async ({
  page,
}) => {
  const { id, checks } = await openOff(page);
  Object.assign(checks, {
    asked: [
      { job_id: "another", state: "waiting" },
      { job_id: id, state: "waiting" },
    ],
    state: "judging",
  });
  await page.reload();
  const says = note(page).getByRole("status");
  await expect(says).toHaveText(
    "Claude reads this ad after another one you asked for.",
  );
  await says.focus();
  Object.assign(checks, { asked: [], state: "off" });
  await expect(press(page, "Check it now")).toBeVisible(SOON);
  await expect(says).toBeHidden();
  await expect(
    note(page).getByText("Not checked", { exact: true }),
  ).toBeFocused();
});

test("a check that did not work leaves the opinion, and a refused one says why", async ({
  page,
}) => {
  const { id, checks } = await openOff(page);
  await rule(page, [id], "maybe");
  checks.asked = [{ job_id: id, state: "failed" }];
  await page.reload();
  await expect(note(page)).toContainText("Maybe");
  await expect(note(page).getByRole("status")).toHaveText(
    "The check gave no opinion. Nothing has changed here.",
  );
  const sent = await answerPress(page, checks, { code: "account_changed" });
  await press(page, "Try again").click();
  await expect(note(page).getByRole("alert")).toHaveText(
    "It is not checked. Claude cannot read this ad now. It does not show the sign-in you allowed. Look at the account",
  );
  await expect(
    note(page).getByRole("link", { name: "Look at the account" }),
  ).toHaveAttribute("href", /preparation/);
  await expect(press(page, "Try again")).toBeFocused();
  expect(sent).toHaveLength(1);
});

test("a wish that has to wait says for what, and can be taken back", async ({
  page,
}) => {
  const { id, checks } = await openOff(page, {
    metadata: { published_at: "2025-01-01" },
  });
  await expect(note(page)).toContainText("This ad is older than 14 days");
  await answerPress(page, checks);
  await press(page, "Check it now").click();
  Object.assign(checks, { state: "pending_login" });
  await expect(note(page).getByRole("status")).toHaveText(
    "Claude cannot read this ad yet. It is signed out. This ad is next then, unless that takes more than a day. See how to sign in",
    SOON,
  );
  await expect(note(page)).not.toContainText("older than 14 days");
  await press(page, "Take it back").click();
  await expect(press(page, "Check it now")).toBeVisible();
  // Nobody asks an AI about what the person has decided.
  await call(page, "/jobs/bulk", "POST", {
    action: "dismissed",
    items: [{ id, expected_version: 1 }],
  });
  await page.reload();
  await expect(note(page)).toContainText("Put aside");
  await expect(press(page, "Check it now")).toHaveCount(0);
});

test("a job that waits for its check has no serious accessibility finding", async ({
  page,
}) => {
  test.setTimeout(120_000);
  const { checks } = await openOff(page);
  const sent = await answerPress(page, checks);
  for (const theme of themes()) {
    await useTheme(page, theme);
    await page.reload();
    await expect(press(page, "Check it now")).toBeVisible();
    expect(await findings(page), theme).toEqual([]);
    await press(page, "Check it now").click();
    await expect(press(page, "Take it back")).toBeVisible();
    expect(await findings(page), theme).toEqual([]);
    await fitsViewport(page);
    await press(page, "Take it back").click();
    await expect(press(page, "Check it now")).toBeVisible();
  }
  expect(sent.length).toBeGreaterThan(1);
});
