import { expect, test, type Page } from "./fixtures";
import {
  alarm,
  changeEntry,
  entryByTitle,
  facts,
  linesOf,
  review,
  slip,
  told,
} from "./cv";
import {
  call,
  findings,
  fitsViewport,
  go,
  loseAnswerOf,
  settled,
  themes,
  useTheme,
} from "./session";

// Four questions from one reading, in the order the model gave them.
const SENIOR = "Meter engineer";
const JUNIOR = "Meter technician";
const KAFKA =
  "Ran the Kafka topics that carry the meter readings to four teams.";
const HANDBOOKS =
  "Introduced on-call handbooks used by all three platform teams.";
test.beforeEach(async ({ page }) => {
  await go(page, "profile");
  await call(page, "/career/import", "POST", {
    entries: [
      {
        kind: "experience",
        title: SENIOR,
        organization: "Example Labs",
        highlights: [
          "Built meters.",
          "Tested sensors.",
          HANDBOOKS,
          "Kept logs.",
        ],
        questions: [
          {
            order: 0,
            question: "Which messages went through Kafka?",
            why: "Describe your work at Example Labs.",
          },
          {
            order: 1,
            highlight: 2,
            question: "What changed on call?",
            why: "Show what the handbooks changed.",
          },
        ],
      },
      {
        kind: "experience",
        title: JUNIOR,
        organization: "Sample Grid",
        questions: [
          {
            order: 2,
            question: "Who used the API?",
            why: "Show who used the service.",
          },
          {
            order: 3,
            question: "How did you test it?",
            why: "Explain the work.",
          },
        ],
      },
    ],
  });
  await page.reload();
});
const PAGE = "profile/questions";
/** A press right after a new question came is not taken. */
const read = async (page: Page) => {
  await settled(page);
  await page.waitForTimeout(450);
};
const press = async (page: Page, name: string) => {
  await read(page);
  await page.getByRole("button", { name, exact: true }).click();
};
const answer = (page: Page) => page.getByLabel("In your own words");
const line = (page: Page) => page.getByLabel("The line", { exact: true });
/** Why chai asks. */
const because = (page: Page, text: string) =>
  expect(page.getByText(text)).toBeVisible();
const questions = async (page: Page) =>
  (await call(page, "/workspace/context?include=questions")).questions;

test("an answer becomes a line once the person has read it at its job", async ({
  page,
}) => {
  await go(page, "profile");
  await page
    .getByRole("link", { name: "Answer 4 questions" })
    .filter({ visible: true })
    .first()
    .click();
  await because(page, "Describe your work at Example Labs.");
  await expect(page.getByText("Question 1 of 4")).toBeVisible();
  await expect(page.getByRole("button", { name: "Go on" })).toBeDisabled();
  await answer(page).fill(`  ${KAFKA}\n`);
  await press(page, "Go on");

  await expect(
    page.getByRole("heading", { name: `${SENIOR}, Example Labs` }),
  ).toBeVisible();
  await expect(line(page)).toBeFocused();
  await expect(line(page)).toHaveValue(KAFKA);
  // Nothing is kept before the person says so.
  expect(await linesOf(page, SENIOR)).toHaveLength(4);
  await press(page, "It is true, keep it");
  await told(page, "Kept the line in Profile.");
  await expect(page.getByText("Question 2 of 4")).toBeVisible();
  await expect(page.getByRole("heading", { level: 2 })).toBeFocused();

  const kept = (await linesOf(page, SENIOR)).at(-1);
  expect(kept).toMatchObject({ text: KAFKA, approved: true });
  expect(kept.metadata.origin).toMatchObject({
    from: "question",
    asked: "cv",
    by: "owner",
  });
  expect(await questions(page)).toHaveLength(3);
});

test("a better line takes the place of the one that was asked about", async ({
  page,
}) => {
  await go(page, PAGE);
  await press(page, "Ask me later");
  await because(page, HANDBOOKS);
  await answer(page).fill("Two of us are called less at night.");
  await press(page, "Go on");
  await because(page, `In place of: “${HANDBOOKS}”`);
  await expect(line(page)).toHaveValue(
    `${HANDBOOKS} Two of us are called less at night.`,
  );
  await line(page).fill("Wrote the on-call handbooks of all three teams.");
  await press(page, "It is true, keep it");
  await told(page, "Kept the line in Profile.");
  const lines = await linesOf(page, SENIOR);
  expect(lines).toHaveLength(4);
  expect(lines[2]).toMatchObject({
    text: "Wrote the on-call handbooks of all three teams.",
    approved: true,
  });
});

test("no and I don't know are remembered, and can be taken back with their words", async ({
  page,
}) => {
  await go(page, PAGE);
  await answer(page).fill("Only read about it.");
  await press(page, "No, there is nothing more");
  await told(page, "Chai does not ask this again.");
  await expect(page.getByText("Question 2 of 4")).toBeVisible();
  await slip(page, "Chai does not ask this again.")
    .getByRole("button", { name: "Undo" })
    .click();
  await because(page, "Describe your work at Example Labs.");
  await expect(answer(page)).toHaveValue("Only read about it.");

  await press(page, "I don’t know");
  await because(page, HANDBOOKS);
  // A second press at once was meant for the question before.
  await page.getByRole("button", { name: "I don’t know" }).click();
  await because(page, HANDBOOKS);
  await press(page, "No, leave the line as it is");
  await because(page, "Show who used the service.");
  await press(page, "I don’t know");
  await expect(page.getByText("Question 4 of 4")).toBeVisible();
  await press(page, "Ask me later");
  await expect(page.getByText("That is all for now.")).toBeVisible();
  await expect(
    page.getByText("1 question can wait until you come back."),
  ).toBeVisible();

  for (const count of [1]) {
    await page.reload();
    for (let now = 1; now <= count; now++) {
      await expect(page.getByText(`Question ${now} of ${count}`)).toBeVisible();
      await press(page, "I don’t know");
    }
    await expect(page.getByText("That is all for now.")).toBeVisible();
  }
  await page.reload();
  await expect(
    page.getByText("Chai has no questions about your profile."),
  ).toBeVisible();
  await page.getByRole("link", { name: "Back to Profile" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Alex Morgan",
  );
  await expect(page.getByRole("link", { name: /^Answer / })).toHaveCount(0);
});

test("what was typed survives a reload, a lost answer and a change elsewhere", async ({
  page,
}) => {
  await go(page, PAGE);
  await answer(page).fill(KAFKA);
  await page.reload();
  await expect(answer(page)).toHaveValue(KAFKA);
  await press(page, "Go on");
  await loseAnswerOf(page, "**/career/highlights/batch");
  await press(page, "It is true, keep it");
  await expect(alarm(page)).toContainText("Chai could not confirm");
  await expect(line(page)).toHaveValue(KAFKA);
  // Sent again it is the same line.
  await press(page, "It is true, keep it");
  await told(page, "Kept the line in Profile.");
  expect(await linesOf(page, SENIOR)).toHaveLength(5);

  await answer(page).fill("Timed before and after.");
  await press(page, "Go on");
  const { id, version } = (await linesOf(page, SENIOR))[2];
  await call(
    page,
    `/career/highlights/${id}?expected_version=${version}`,
    "DELETE",
  );
  await press(page, "It is true, keep it");
  await expect(
    page.getByRole("heading", { name: "Chai is not asking this now" }),
  ).toBeVisible();
  // It is still there another day, until the person throws it away.
  await page.reload();
  await expect(page.getByText("Question 1 of 3")).toBeVisible();
  await expect(page.getByLabel("Your answer")).toHaveValue(
    "Timed before and after.",
  );
  await expect(page.getByLabel("Your line")).toHaveValue(
    `${HANDBOOKS} Timed before and after.`,
  );
  await press(page, "Throw it away");
  await because(page, "Show who used the service.");
  await page.reload();
  await expect(page.getByText("Question 1 of 2")).toBeVisible();
  await because(page, "Show who used the service.");
});

test("a line that was rewritten stays when the answer changes", async ({
  page,
}) => {
  const mine = "Ran Kafka for four teams.";
  await go(page, PAGE);
  await answer(page).fill(KAFKA);
  await press(page, "Go on");
  await line(page).fill(mine);
  await page.goBack();
  await page.goForward();
  await expect(line(page)).toHaveValue(mine);
  await page.reload();
  await expect(line(page)).toHaveValue(mine);

  await press(page, "Back to the question");
  await expect(answer(page)).toHaveValue(KAFKA);
  await answer(page).fill(`${KAFKA} Since 2023.`);
  await press(page, "Go on");
  await expect(line(page)).toHaveValue(mine);
  await page.getByRole("button", { name: "Make the line again" }).click();
  await expect(line(page)).toHaveValue(`${KAFKA} Since 2023.`);
  await expect(page.getByText("Your answer has changed")).toHaveCount(0);
});

test("a line of one's own stays when another window says no", async ({
  page,
  context,
}) => {
  const mine = "Ran Kafka for four teams.";
  await go(page, PAGE);
  await answer(page).fill(KAFKA);
  await press(page, "Go on");
  await line(page).fill(mine);
  const other = await context.newPage();
  await go(other, PAGE);
  await expect(line(other)).toHaveValue(mine);
  await press(other, "Back to the question");
  await press(other, "No, there is nothing more");
  await told(other, "Chai does not ask this again.");

  await line(page).press("End");
  await line(page).pressSequentially(" Daily.");
  await expect(line(page)).toHaveValue(`${mine} Daily.`);
  await press(page, "It is true, keep it");
  await expect(
    page.getByRole("heading", { name: "Chai is not asking this now" }),
  ).toBeVisible();
  await expect(page.getByLabel("Your answer")).toHaveValue(KAFKA);
  await expect(page.getByLabel("Your line")).toHaveValue(`${mine} Daily.`);
});

test("a line of one's own is shown also without the answer it came from", async ({
  page,
}) => {
  const mine = "Ran Kafka for four teams.";
  await go(page, PAGE);
  await answer(page).fill(KAFKA);
  await press(page, "Go on");
  await line(page).fill(mine);
  await press(page, "Back to the question");
  await answer(page).fill("");
  await review(page, "entry", await entryByTitle(page, SENIOR), {
    visibility: "hidden",
  });
  await page.reload();
  await expect(page.getByLabel("Your line")).toHaveValue(mine);
  await expect(page.getByLabel("Your answer")).toHaveCount(0);
  await press(page, "Keep it here and go on");
  await page.reload();
  await expect(page.getByLabel("Your line")).toHaveValue(mine);
});

test("a change of the old line is not called a change of the answer", async ({
  page,
}) => {
  await go(page, PAGE);
  await press(page, "Ask me later");
  await answer(page).fill("I wrote them.");
  await press(page, "Go on");
  await line(page).fill("Wrote the handbooks.");
  const { id, version } = (await linesOf(page, SENIOR))[2];
  await call(page, `/career/highlights/${id}`, "PATCH", {
    expected_version: version,
    text: "Introduced handbooks.",
  });
  await press(page, "It is true, keep it");
  await expect(alarm(page)).toContainText("Your profile was changed");
  await because(page, "In place of: “Introduced handbooks.”");
  await because(
    page,
    "Your answer or the old line has changed since you wrote this line.",
  );
  await expect(line(page)).toHaveValue("Wrote the handbooks.");
});

test("a line is kept only at the job that stood on the screen", async ({
  page,
}) => {
  await go(page, PAGE);
  await press(page, "Ask me later");
  await answer(page).fill("I wrote them.");
  await press(page, "Go on");
  const text = `${HANDBOOKS} I wrote them.`;
  // The employer, then the job of the line, change in another window.
  await changeEntry(page, SENIOR, { organization: "Vellum Grid" });
  await press(page, "It is true, keep it");
  await expect(alarm(page)).toContainText("Your profile was changed");
  await expect(
    page.getByRole("heading", { name: `${SENIOR}, Vellum Grid` }),
  ).toBeVisible();
  await expect(line(page)).toHaveValue(text);

  const { id, version } = (await linesOf(page, SENIOR))[2];
  await call(page, `/career/highlights/${id}`, "PATCH", {
    expected_version: version,
    career_id: (await entryByTitle(page, JUNIOR)).id,
  });
  await press(page, "It is true, keep it");
  await expect(alarm(page)).toContainText("Your profile was changed");
  await expect(answer(page)).toHaveValue("I wrote them.");
  await press(page, "Go on");
  await expect(
    page.getByRole("heading", { name: `${JUNIOR}, Sample Grid` }),
  ).toBeVisible();
  expect((await linesOf(page, JUNIOR)).at(-1).text).toBe(HANDBOOKS);
  await press(page, "It is true, keep it");
  await told(page, "Kept the line in Profile.");
  expect((await linesOf(page, JUNIOR)).at(-1).text).toBe(text);
});

test("the last checked fact leads to the questions", async ({ page }) => {
  await go(page, "profile");
  const { entries, lines } = await facts(page);
  const [last, ...rest] = [
    ...lines.map((fact) => ({ type: "highlight", fact, yes: fact.approved })),
    ...entries.map((fact) => ({ type: "entry", fact, yes: fact.verified })),
  ].filter(({ yes }) => !yes);
  const said = ({ type, fact }: typeof last, verified: boolean) => ({
    type,
    id: fact.id,
    expected_version: fact.version,
    verified,
  });
  await call(page, "/career/review", "PATCH", {
    items: [said(last, false), ...rest.map((one) => said(one, true))],
  });
  await go(page, "profile/facts");
  await page.reload();
  await expect(page.getByText("Fact 1 of 1")).toBeVisible();
  await press(page, "Yes, it is true");
  await page.getByRole("link", { name: "Go on to 4 questions" }).click();
  await expect(page.getByText("Question 1 of 4")).toBeVisible();
});

test("the questions fit the window, and can be read and pressed", async ({
  page,
}) => {
  await go(page, PAGE);
  await answer(page).fill(KAFKA);
  for (const step of ["In your own words", "The line"]) {
    for (const theme of themes()) {
      await useTheme(page, theme);
      await page.reload();
      await expect(page.getByLabel(step, { exact: true })).toHaveValue(KAFKA);
      expect(await findings(page)).toEqual([]);
      await fitsViewport(page);
    }
    await read(page);
    await page.getByLabel(step, { exact: true }).press("ControlOrMeta+Enter");
  }
  await told(page, "Kept the line in Profile.");
});
