import { test, expect, type Page } from "./fixtures";
import { answerAt, findings, fitsViewport, go, useTheme } from "./session";
import { program, showAi } from "./matching";
import type { Schema } from "../src/api/client";

const path = "/api/v1/career/chat";
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const input = (page: Page) =>
  page.getByRole("textbox", { name: "Write to chai" });
const messages = (page: Page) => page.getByRole("region", { name: "Messages" });

/** The real profile, with only the program and its conversation replaced. */
async function setup(page: Page) {
  const programs = await showAi(page, { codex: program() });
  const data: Schema<"ProfileConversation"> = {
    version: 0,
    messages: [],
    new_talk: null,
  };
  const seen: Schema<"ProfilePreview"> = {
    sent: "I used SQL.",
    continues: false,
    unchecked: 0,
    account: "reader@example.org",
    maker: "OpenAI",
    model: "gpt-6.2-sol",
    effort: "medium",
    digest: "a".repeat(64),
    allowed: true,
    code: null,
    message: null,
  };
  const sent: Schema<"ProfileSend">[] = [];
  await page.route("**" + path + "/preview", (r) => {
    const allowed = !!programs.codex.permission?.current;
    return r.fulfill({ json: { ...seen, allowed } });
  });
  await page.route("**" + path, (r) => {
    if (r.request().method() === "POST") {
      const body = r.request().postDataJSON();
      sent.push(body);
      const n = data.messages.length + 1;
      const common = {
        state: "complete",
        model: seen.model,
        provider: body.provider,
        code: null,
        created_at: "2026-01-01",
        changes: [],
      } as const;
      data.messages.push(
        {
          ...common,
          id: "p" + n,
          number: n,
          by: "person",
          text: body.text,
          delivered: true,
          changes: [],
        },
        {
          ...common,
          id: "m" + n,
          number: n + 1,
          by: "chai",
          text: "Chai left out a change it could not check.",
          delivered: null,
          changes: [],
        },
      );
      data.version += 2;
      return r.fulfill({
        status: 202,
        json: { message_id: "m" + n, version: data.version - 1 },
      });
    }
    return r.fulfill({ json: data });
  });
  return { seen, sent, data, programs };
}

/** Open from the first row on a phone or from beside the profile. */
async function open(page: Page) {
  await go(page, "profile");
  await button(page, "Chat with chai").press("Enter");
  await expect(input(page)).toBeFocused();
}

test("the contact edit is absent from both views of the Profile chat", async ({
  page,
}) => {
  await setup(page);
  await open(page);
  const edit = button(page, "Edit my name and contact details");
  await expect.soft(edit).toHaveCount(0);
  await button(page, "See what goes").press("Enter");
  await expect(messages(page)).toContainText(
    "Chai takes your saved name, email, phone and links out of its text.",
  );
  await expect(edit).toHaveCount(0);
});

test("the one question comes once for all messages, and a refused change stays out", async ({
  page,
}) => {
  const { seen, sent, programs } = await setup(page);
  programs.codex = program("signed_in", { permission: null });
  await open(page);
  await input(page).fill("I used SQL. lea@example.org");
  await button(page, "See what goes").click();
  await expect(messages(page)).toBeFocused();
  await expect(messages(page)).toContainText("What goes to OpenAI");
  await expect(messages(page)).toContainText("Saved pay, notes, files");
  await page.getByText("Show the text before any web results").click();
  await expect(messages(page)).toContainText(seen.sent);
  await expect(messages(page)).not.toContainText("lea@example.org");
  await button(page, "Send").click();
  await expect(
    page.getByRole("heading", { name: "May chai use Codex?" }),
  ).toBeFocused();
  expect(sent).toHaveLength(0);
  await button(page, "Use Codex").click();
  await expect(messages(page)).toContainText("left out a change");
  await expect(input(page)).toBeFocused();
  expect(sent[0]).toMatchObject({
    digest: seen.digest,
    account: seen.account,
  });
  await input(page).fill("What else?");
  await button(page, "Send").click();
  await expect(messages(page)).toContainText("What else?");
  await expect(button(page, "Use Codex")).toHaveCount(0);
  expect(sent).toHaveLength(2);
  await fitsViewport(page);
});

test("the page says what the harness still knows and where a new talk begins", async ({
  page,
}) => {
  const { seen, data } = await setup(page);
  await open(page);
  const told = "The harness already has the rest. This is what is new.";
  const hidden = "Hidden and unchecked facts";
  const line = "New talk. The harness does not know the messages above.";
  await input(page).fill("I used SQL.");
  await button(page, "See what goes").click();
  await expect(messages(page)).toContainText(
    "The harness keeps this talk on this computer, so that it can go on. Chai deletes it there when you delete the talk.",
  );
  await expect(messages(page)).not.toContainText(told);
  await expect(messages(page)).toContainText(hidden);
  await button(page, "Send").click();
  await expect(messages(page)).toContainText("left out a change");
  seen.continues = true;
  await input(page).fill("Daily, for reports.");
  await button(page, "See what goes").click();
  await expect(messages(page)).toContainText(told);
  await expect(messages(page)).not.toContainText(hidden);
  seen.continues = false;
  data.new_talk = 3;
  await button(page, "Send").click();
  await expect(messages(page)).toContainText(line);
  await expect(messages(page)).toHaveText(
    /I used SQL\..*New talk\..*messages above\.Daily, for reports\./s,
  );
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  await button(page, "See what goes").click();
  await button(page, "Delete the talk").click();
  await expect(
    page.getByText(
      "Chai deletes it here and in the harness. Your saved profile changes stay.",
    ),
  ).toBeVisible();
});

test("a busy preview sends nothing and Escape keeps the draft", async ({
  page,
}) => {
  const { seen, sent } = await setup(page);
  seen.code = "busy";
  seen.message = "Chai is busy. Try again in a moment.";
  await open(page);
  await input(page).fill("I used SQL.");
  await button(page, "Send").click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Chai is busy" }),
  ).toBeVisible();
  await input(page).focus();
  await page.keyboard.press("Escape");
  await expect(button(page, "Chat with chai")).toBeFocused();
  await button(page, "Chat with chai").click();
  await expect(input(page)).toHaveValue("I used SQL.");
  expect(sent).toHaveLength(0);
});

test("an empty profile opens chat even without an installed harness", async ({
  page,
}) => {
  await setup(page);
  await showAi(page, {});
  await page.route("**/api/v1/career/entries?*", (r) =>
    r.fulfill({ json: { items: [], total: 0 } }),
  );
  await page.route("**/api/v1/career/profile", async (r) => {
    const current = await (await r.fetch()).json();
    await r.fulfill({
      json: { ...current, name: "", headline: "", summary: "" },
    });
  });
  await open(page);
  await expect(button(page, "Look again")).toBeVisible();
  await expect(button(page, "Send")).toBeDisabled();
  await expect(messages(page)).toContainText("rewrite or organize");
});

test("a new entry needs a type, edits are compared again, and a conflict takes a fresh press", async ({
  page,
}) => {
  const { data } = await setup(page);
  await useTheme(page, "dark");
  const change: Schema<"ProfileProposal"> = { status: "pending", quotes: [] };
  const message = {
    state: "complete",
    model: "sol",
    provider: "codex",
    code: null,
    created_at: "2026-01-01",
  } as const;
  data.messages.push(
    {
      ...message,
      by: "person",
      number: 1,
      id: "p",
      text: "Add a course.",
      delivered: true,
      changes: [],
    },
    {
      ...message,
      by: "chai",
      number: 2,
      id: "a",
      text: "",
      delivered: null,
      changes: [change],
    },
  );
  data.version = 2;
  const entry: Schema<"ProfileReplacement"> = {
    kind: "entry",
    text: "Data",
    organization: null,
    place: null,
    start: "2021",
    end: null,
    ongoing: false,
    entry_kind: null,
    destination: "new:0",
  };
  let saved = 0;
  let compared = 0;
  await page.route("**" + path + "/a/compare", (r) => {
    const into = r.request().postDataJSON().edits ?? [entry];
    return r.fulfill({
      json: {
        before: { entries: {}, sections: {} },
        from: [],
        targets: {},
        message_id: "a",
        index: 0,
        into,
        digest: String(++compared).padStart(64, "0"),
      },
    });
  });
  await page.route("**" + path + "/a/save", (r) => {
    const { digest, edits } = r.request().postDataJSON();
    expect(digest).toEqual(String(compared).padStart(64, "0"));
    expect(edits[0]).toMatchObject({
      entry_kind: "course",
      text: "Data systems",
    });
    if (!saved++)
      return r.fulfill({
        status: 409,
        json: { error: { code: "conflict", message: "Changed." } },
      });
    change.status = "saved";
    data.version++;
    return r.fulfill({ json: { saved: true } });
  });
  await page.route("**" + path + "/a/undo", (r) => {
    change.status = "undone";
    data.version++;
    return r.fulfill({ json: { undone: true } });
  });
  await open(page);
  const region = page.getByRole("region", { name: "Change 1" });
  const save = region.getByRole("button", { name: "Add entry" });
  await expect(save).toBeDisabled();
  const kind = region.getByLabel("Type of entry");
  await expect(kind).toHaveValue("");
  await kind.selectOption("course");
  await expect(save).toBeEnabled();
  await region.getByRole("button", { name: "Edit", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Edit the change" })
    .getByLabel("Title")
    .fill("Data systems");
  await button(page, "Compare").click();
  await expect(region).toContainText("Data systems");
  await save.click();
  await expect(region).toContainText("Check the comparison again");
  await expect(save).toBeEnabled();
  expect(saved).toBe(1);
  await save.click();
  await region.getByRole("button", { name: "Undo" }).click();
  await expect(region).toContainText("Put back");
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
});

test("the old place, star, attached facts and files are visible before a decision", async ({
  page,
}) => {
  const { data } = await setup(page);
  const old = { kind: "entry", id: "work", index: null, parent_id: null };
  const job = {
    kind: "experience",
    title: "Developer",
    organization: "Example",
    place: "Hamburg, DE",
    dates: null,
    narrative: "",
    skills: ["SQL"],
    facts: { f: { text: "Checked the reports.", always_include: true } },
    files: { a: "Evidence.pdf" },
  };
  const line = {
    kind: "entry",
    entry_kind: "experience",
    destination: "work",
    text: "Developer",
    organization: "Example",
    place: "Berlin",
    start: null,
    end: null,
    ongoing: false,
  };
  data.messages.push({
    state: "complete",
    model: "sol",
    provider: "codex",
    code: null,
    created_at: "2026-01-01",
    by: "chai",
    number: 2,
    id: "a",
    text: "",
    delivered: null,
    changes: [
      { status: "pending", quotes: [] },
      { status: "pending", quotes: [] },
    ],
  });
  data.version = 2;
  await page.route("**" + path + "/a/compare", (r) => {
    const { index } = r.request().postDataJSON();
    return r.fulfill({
      json: {
        before: { entries: { work: job }, sections: {} },
        from: ["E1"],
        targets: { E1: old },
        message_id: "a",
        index,
        into: index === 0 ? [line] : [],
        digest: "a".repeat(64),
      },
    });
  });
  await page.route("**" + path + "/a/skip", (r) => {
    data.messages[0].changes[r.request().postDataJSON().index].status =
      "skipped";
    data.version++;
    return r.fulfill({ json: { skipped: true } });
  });
  await open(page);
  const first = page.getByRole("region", { name: "Change 1" });
  const second = page.getByRole("region", { name: "Change 2" });
  await expect(first).toContainText("Hamburg, DE");
  await expect(first).not.toContainText('"city"');
  await expect(first).toContainText("Berlin");
  await expect(second).toContainText("Checked the reports.");
  await expect(second).toContainText("Always in my CV");
  await expect(second).toContainText("Evidence.pdf");
  await first.getByRole("button", { name: "Leave out" }).click();
  await expect(first).toContainText("Left out.");
  await expect(second.getByRole("button", { name: "Hide" })).toBeEnabled();
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  await fitsViewport(page);
});

test("a disconnected phone keeps its message and never queues a send", async ({
  page,
  context,
}) => {
  await go(page, "profile");
  const origin = "http://localhost.example.test";
  await answerAt(page, origin);
  const { sent } = await setup(page);
  await page.goto(origin + "/#profile");
  await button(page, "Chat with chai").click();
  await input(page).fill("I write test plans.");
  await context.setOffline(true);
  await expect(page.locator(".profile-talk")).toContainText("offline");
  await expect(button(page, "Send")).toBeDisabled();
  await context.setOffline(false);
  await expect(input(page)).toHaveValue("I write test plans.");
  await expect(button(page, "Send")).toBeEnabled();
  expect(sent).toHaveLength(0);
  await page.unrouteAll({ behavior: "wait" });
});

/** One proposal ready to compare, with the answer available for later saves. */
function proposal(data: Schema<"ProfileConversation">) {
  const change: Schema<"ProfileProposal"> = { status: "pending", quotes: [] };
  data.messages.push({
    state: "complete",
    model: "sol",
    provider: "codex",
    code: null,
    created_at: "2026-01-01",
    by: "chai",
    number: 2,
    id: "a",
    text: "",
    delivered: null,
    changes: [change],
  });
  data.version = 2;
  return change;
}

test("two spells in the same job show their dates in profile order even when the facts are reversed", async ({
  page,
}) => {
  const { data } = await setup(page);
  proposal(data);
  const job = {
    kind: "experience",
    title: "Developer",
    organization: "Fir",
    place: null,
    narrative: "",
    skills: [],
    files: {},
  };
  const entries = {
    a: {
      ...job,
      dates: { kind: "single", start: "2018" },
      facts: { first: { text: "Used SQL" } },
    },
    z: {
      ...job,
      dates: { kind: "period", start: "2024", current: true },
      facts: { second: { text: "Used Go" } },
    },
  };
  await page.route("**" + path + "/a/compare", (r) => {
    const edits = r.request().postDataJSON().edits;
    return r.fulfill({
      json: {
        before: { entries, sections: {} },
        from: ["F1", "F2"],
        targets: {
          F1: { kind: "fact", id: "first", parent_id: "a" },
          F2: { kind: "fact", id: "second", parent_id: "z" },
        },
        message_id: "a",
        index: 0,
        into: [
          {
            kind: "fact",
            text: "Used SQL and Go",
            options: ["z", "a"],
            destination: edits?.[0].destination ?? null,
          },
        ],
        digest: "a".repeat(64),
      },
    });
  });
  await open(page);
  const region = page.getByRole("region", { name: "Change 1" });
  const jobs = ["Developer at Fir, 2024 to now", "Developer at Fir, 2018"];
  const where = region.getByLabel("Where to save it");
  await expect(where.getByRole("option")).toHaveText(["Choose where", ...jobs]);
  await expect(
    region.locator("strong").filter({ hasText: "Developer" }),
  ).toHaveText(jobs);
  await where.selectOption("a");
  await expect(region).toContainText("Fact for " + jobs[1]);
  await fitsViewport(page);
});

test("one heading edit moves all its skills, keeps job skills and saves the compared groups once", async ({
  page,
}) => {
  const { data } = await setup(page);
  const change = proposal(data);
  const entry = {
    kind: "skill",
    title: "Tools",
    organization: "",
    place: null,
    dates: null,
    narrative: "",
    skills: ["SQL", "Git"],
    facts: {},
    files: {},
  };
  const job = {
    ...entry,
    kind: "experience",
    title: "Developer",
    organization: "Fir",
    skills: ["Python", "Linux", "On-call"],
  };
  const words = ["SQL", "Python", "Linux"].map((text, i) => ({
    kind: "skill",
    text,
    heading: i === 2 ? "Operations" : "Backend",
    place: null,
    organization: null,
    start: null,
    end: null,
    ongoing: null,
    options: [],
    destination: null,
  }));
  await page.route("**" + path + "/a/compare", (r) => {
    const into = r.request().postDataJSON().edits ?? words;
    const target = { kind: "skill", index: 0, parent_id: null };
    return r.fulfill({
      json: {
        before: { entries: { tools: entry, job }, sections: {} },
        from: ["S1", "S2"],
        targets: {
          S1: { ...target, id: "tools" },
          S2: { ...target, id: "job" },
        },
        message_id: "a",
        index: 0,
        into,
        digest: "b".repeat(64),
        skill_groups: [
          {
            heading: into[0].heading,
            destination: null,
            skills: ["SQL", "Python"],
          },
          { heading: "Operations", destination: null, skills: ["Linux"] },
        ],
      },
    });
  });
  let saves = 0;
  await page.route("**" + path + "/a/save", (r) => {
    const body = r.request().postDataJSON();
    expect(body.edits.map((x: Schema<"Choice">) => x.heading)).toEqual([
      "Data",
      "Data",
      "Operations",
    ]);
    expect(body.edits[0]).not.toHaveProperty("options");
    saves++;
    change.status = "saved";
    data.version++;
    return r.fulfill({ json: { saved: true } });
  });
  await open(page);
  const region = page.getByRole("region", { name: "Change 1" });
  await expect(region).toContainText("Backend");
  await expect(region).toContainText("SQL, Python");
  await expect(region).toContainText("Tools");
  await expect(region).toContainText("On-call");
  await expect(region).toContainText("Operations");
  await region.getByRole("button", { name: "Edit", exact: true }).click();
  const heading = page
    .getByRole("dialog", { name: "Edit the change" })
    .getByLabel("Heading");
  await expect(heading).toHaveCount(2);
  await heading.first().fill("Data");
  await button(page, "Compare").click();
  await expect(region).toContainText("Data");
  await expect(region).not.toContainText("Backend");
  await fitsViewport(page);
  await region.getByRole("button", { name: "Save groups" }).click();
  await expect(region.getByRole("button", { name: "Undo" })).toBeVisible();
  expect(saves).toBe(1);
});

test("a long Profile message fits in full or goes to CV import without sending", async ({
  page,
}) => {
  const { sent } = await setup(page);
  await open(page);
  const text = "Made APIs.\n".repeat(1818) + "𐐀.";
  expect([...text]).toHaveLength(20000);
  await input(page).fill(text);
  await expect(page.getByText("20,000 of 20,000 characters")).toBeVisible();
  await expect(button(page, "Send")).toBeEnabled();
  await input(page).fill(text + "x");
  await expect(button(page, "Send")).toBeDisabled();
  await expect(input(page)).toHaveValue(text + "x");
  await expect(
    page.getByText("Write at most 20,000 characters."),
  ).toBeVisible();
  await fitsViewport(page);
  await button(page, "Bring this in as a CV").click();
  const cv = page.getByLabel("The text of your CV");
  await expect(cv).toHaveValue(text + "x");
  await open(page);
  await expect(input(page)).toHaveValue(text + "x");
  await input(page).fill("Different. ".repeat(201));
  await button(page, "Bring this in as a CV").click();
  await page.getByRole("link", { name: "Open it", exact: true }).click();
  await expect(cv).toHaveValue(text + "x");
  expect(sent).toHaveLength(0);
});

/** One saved job, with only the fields needed for the comparison. */
function compared(
  title: string,
  fields: Partial<Schema<"ComparedEntry">> = {},
): Schema<"ComparedEntry"> {
  return {
    title,
    organization: "River Works",
    kind: "experience",
    verified: true,
    visibility: "visible",
    job: null,
    separate: false,
    work: {},
    skills: [],
    facts: {},
    files: {},
    dates: null,
    narrative: "",
    place: null,
    ...fields,
  };
}

/** Only the comparison and presses cross this boundary. */
async function organize(
  page: Page,
  rows: Schema<"ComparedRow">[],
  stale = false,
  source = { cv: false, pages: [] as string[] },
) {
  const { data } = await setup(page);
  proposal(data);
  const summary: Schema<"OrganizationSummary"> = {
    status: "pending",
    entries: rows.length,
    facts: 0,
    skills: 0,
    hide: 0,
    quotes: [],
  };
  const answer = data.messages[0];
  answer.changes = [];
  answer.organization = summary;
  const url = "**" + path + "/a/organization";
  const saves: Schema<"OrganizationSave">[] = [];
  let reads = 0;
  await page.route(url, (r) => {
    reads++;
    return r.fulfill({
      json: { ...source, rows, digest: String(reads).repeat(64) },
    });
  });
  await page.route(url + "/save", (r) => {
    saves.push(r.request().postDataJSON());
    if (stale && saves.length === 1) {
      rows[0].before!.title = "Designer";
      return r.fulfill({
        status: 409,
        json: { error: { code: "conflict", status: 409 } },
      });
    }
    summary.status = "saved";
    return r.fulfill({ json: { saved: true } });
  });
  await page.route(url + "/undo", (r) => {
    summary.status = "undone";
    return r.fulfill({ json: { undone: true } });
  });
  await open(page);
  await expect(button(page, "Compare changes")).toBeVisible();
  expect(reads).toBe(0);
  await button(page, "Compare changes").click();
  const sheet = page.getByRole("dialog", { name: "Compare changes" });
  await expect(sheet.getByRole("button", { name: /^Save / })).toBeVisible();
  return { sheet, saves };
}

test("a stale comparison needs a fresh decision before saving and Undo", async ({
  page,
}) => {
  const { sheet, saves } = await organize(
    page,
    [
      {
        key: "job",
        linked: false,
        before: compared("Developer"),
        after: compared("Engineer"),
      },
      {
        key: "study",
        linked: false,
        before: compared("College", { kind: "education" }),
        after: compared("Academy", { kind: "education" }),
      },
    ],
    true,
  );
  await sheet.getByRole("checkbox", { name: /College/ }).uncheck();
  await button(page, "Save 1 entry").click();
  await expect(sheet.getByRole("alert")).toContainText("Your profile changed");
  expect(saves).toEqual([{ digest: "1".repeat(64), omit: ["study"] }]);
  await button(page, "Compare again").click();
  await expect(sheet).toContainText("Designer");
  await expect(
    sheet.getByRole("checkbox", { name: /College/ }),
  ).not.toBeChecked();
  await button(page, "Save 1 entry").click();
  await button(page, "Undo").click();
  await expect(messages(page)).toContainText("Put back.");
  expect(saves[1]).toEqual({ digest: "2".repeat(64), omit: ["study"] });
});

test("joined entries keep their facts and hidden files visible for review", async ({
  page,
}) => {
  const fact = {
    text: "Made maps.",
    position: 0,
    approved: true,
    always_include: true,
    visibility: "visible",
  };
  const left = {
    h: { ...fact, text: "Drew borders.", visibility: "hidden" },
    u: { ...fact, text: "Led surveys.", approved: false },
  };
  const old = compared("Cartographer", {
    files: { a: "Training.pdf" },
    facts: { f: fact, ...left },
  });
  const job = compared("Surveyor");
  const { sheet } = await organize(page, [
    {
      key: "a",
      linked: true,
      group: "group:join",
      before: old,
      after: { ...old, visibility: "hidden", facts: left },
    },
    {
      key: "b",
      linked: true,
      group: "group:join",
      before: job,
      after: { ...job, facts: { f: fact } },
    },
  ]);
  const join = sheet.getByRole("checkbox", {
    name: "Two job entries become one.",
  });
  await expect(sheet.getByRole("checkbox")).toHaveCount(1);
  await join.uncheck();
  await expect(sheet.getByRole("button", { name: /^Save / })).toBeDisabled();
  await join.check();
  for (const text of [
    "Always in my CV",
    "Training.pdf",
    "Drew borders.",
    "Led surveys.",
    "Not checked",
    "Hidden, you can bring it back",
    "Two job entries become one.",
  ])
    await expect(sheet).toContainText(text);
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
});

test("fifteen entries keep the folded changes in the count and the decision", async ({
  page,
}) => {
  const rows = Array.from({ length: 15 }, (_, i) => ({
    key: String(i),
    linked: false,
    before: compared("Job " + i),
    after: compared("Role " + i),
  }));
  const { sheet, saves } = await organize(page, rows);
  await expect(sheet.getByRole("checkbox")).toHaveCount(4);
  await sheet.getByText("11 more changes").click();
  await sheet.getByRole("checkbox", { name: /Job 14/ }).uncheck();
  await sheet.getByText("11 more changes").click();
  await button(page, "Save 14 entries").click();
  await expect(button(page, "Undo")).toBeVisible();
  expect(saves[0].omit).toEqual(["14"]);
});

test("one tick leaves out all the new titles while a skill group stays", async ({
  page,
}) => {
  const before = compared("Workshop team");
  const rows = ["Assistant", "Technician", "Shift lead", "Manager"].map(
    (title, i) => ({
      key: String(i),
      before: i === 0 ? before : null,
      after: compared(title),
      linked: true,
      group: "group:split",
    }),
  );
  const { sheet, saves } = await organize(page, [
    ...rows,
    {
      key: "tools",
      before: null,
      after: compared("Tools", {
        kind: "skill",
        organization: "",
        skills: ["Git", "Docker"],
      }),
      linked: false,
    },
  ]);
  await expect(sheet.getByRole("checkbox")).toHaveCount(2);
  await expect(sheet).not.toContainText("Type of entry");
  await expect(sheet).not.toContainText("Checked");
  await sheet
    .getByRole("checkbox", {
      name: "Workshop team becomes 4 titles at River Works.",
    })
    .uncheck();
  await expect(sheet).not.toContainText("Shift lead");
  await expect(sheet).toContainText("Tools · Git, Docker");
  await button(page, "Save 1 skill group").click();
  await expect(button(page, "Undo")).toBeVisible();
  expect(saves[0].omit).toEqual(["group:split"]);
});

test("a project moves between namesake jobs", async ({ page }) => {
  const parent = { title: "Designer", organization: "Elm", dates: null };
  const project = compared("Map", { kind: "project", organization: "" });
  const { sheet } = await organize(page, [
    {
      key: "map",
      linked: false,
      before: { ...project, job: { ...parent, id: "a", detail: "Berlin" } },
      after: { ...project, job: { ...parent, id: "b", detail: "Munich" } },
    },
  ]);
  await expect(sheet).toContainText("Designer · Elm · Berlin");
  await expect(sheet).toContainText("Designer · Elm · Munich");
  await fitsViewport(page);
});

/** A checked Profile line with its saved ordering key. */
function drawing(text: string, position: number) {
  return {
    text,
    position,
    approved: true,
    always_include: false,
    visibility: "visible",
  };
}

test("a linked move names the destination kind and section", async ({
  page,
}) => {
  const line = drawing("Drew maps.", 0),
    study = drawing("Studied rivers.", 1);
  const old = compared("Designer", { facts: { line, study } });
  const { sheet } = await organize(page, [
    {
      key: "a",
      group: "chain",
      linked: true,
      before: old,
      after: { ...old, facts: {} },
    },
    {
      key: "p",
      group: "chain",
      linked: true,
      before: null,
      after: compared("Mapping", {
        kind: "project",
        organization: "",
        facts: { line },
      }),
    },
    {
      key: "s",
      group: "chain",
      linked: true,
      before: null,
      after: compared("Mapping", {
        kind: "education",
        organization: "",
        facts: { study },
      }),
    },
  ]);
  await expect(sheet.getByRole("checkbox")).toHaveCount(1);
  for (const heading of ["Work", "Education", "Projects"])
    await expect(
      sheet.getByRole("heading", { name: heading, exact: true }),
    ).toBeVisible();
  await expect(sheet).toContainText("New project");
  await expect(sheet).toContainText("New education entry");
  await fitsViewport(page);
});

test("insertions and reordered facts use the words of their neighbors", async ({
  page,
}) => {
  const a = drawing("Sketch plans", 10),
    b = drawing("Check roads", 20);
  const job = compared("Designer", { facts: { a, b } });
  const { sheet } = await organize(page, [
    {
      key: "designer",
      linked: false,
      before: job,
      after: {
        ...job,
        facts: {
          a,
          b,
          c: drawing("Draw maps", 2),
          d: drawing("Color maps", 15),
        },
      },
    },
    {
      key: "painter",
      linked: false,
      before: null,
      after: compared("Painter"),
    },
    {
      key: "survey",
      linked: false,
      before: compared("Surveyor", { facts: { a, b } }),
      after: compared("Surveyor", {
        facts: { a: { ...a, position: 30 }, b: { ...b, position: 3 } },
      }),
    },
  ]);
  await expect(sheet).toContainText("First");
  await expect(sheet).toContainText("After “Sketch plans”");
  await expect(sheet).not.toContainText("After “Designer");
  const painter = sheet.getByRole("checkbox", { name: /Painter/ });
  await painter.uncheck();
  await expect(sheet).toContainText("Draw maps · First");
  await expect(sheet).toContainText("Color maps · After “Sketch plans”");
  await painter.check();
  await expect(sheet).toContainText("New order");
  await expect(sheet).not.toContainText("Position");
  await fitsViewport(page);
});

/** Check the words beside the tick before and after the owner changes it. */
async function checkNewFacts(page: Page, cv: boolean) {
  const fact = {
    visibility: "visible",
    approved: true,
    always_include: false,
    position: 0,
  };
  const { sheet, saves } = await organize(
    page,
    [
      {
        text: "Led a team.",
        proof: { message: 1, text: "Led a team" },
        warning: "You hid this fact before",
      },
      {
        text: "Worked in Bonn.",
        proof: { message: 2, text: "Bonn" },
        warning: "This fact hasn’t been checked yet",
      },
      cv
        ? {
            text: "Repaired pumps.",
            proof: { message: 3, text: "Service" },
            warning: "You hid this fact before",
          }
        : { text: "Repaired pumps.", web: true },
      { text: "Made maps.", proof: { message: 3, text: "Maps" } },
    ].map((details, i) => ({
      key: "fact:" + i,
      linked: false,
      before: compared("Engineer"),
      after: compared("Engineer", { facts: { f: { ...fact, ...details } } }),
    })),
    false,
    { cv, pages: cv ? [] : ["https://example.org/work"] },
  );
  const checks = sheet.getByRole("checkbox");
  await expect(checks).toHaveCount(4);
  for (const i of [0, 1, 2]) await expect(checks.nth(i)).not.toBeChecked();
  await expect(checks.nth(3)).toBeChecked();
  await checks.nth(3).uncheck();
  await expect(checks.nth(3)).toHaveAccessibleName("Made maps.");
  await expect(checks.nth(3)).toHaveAccessibleDescription(
    cv ? "From your CV: “Maps”" : "You wrote: “Maps”",
  );
  await expect(sheet.getByRole("heading", { name: "Engineer" })).toHaveCount(1);
  await expect(sheet).not.toContainText("Proposed");
  await checks.nth(3).check();
  await expect(sheet).toContainText("“Bonn”");
  if (!cv)
    await expect(checks.nth(2)).toHaveAccessibleDescription(
      "Page to check: https://example.org/work",
    );
  await expect(sheet).toContainText("You hid this fact before");
  await fitsViewport(page);
  await checks.nth(1).check();
  await button(page, "Save 2 changes").click();
  await expect(button(page, "Undo")).toBeVisible();
  expect(saves[0].omit).toEqual(["fact:0", "fact:2"]);
}

for (const cv of [true, false])
  test(`each new fact has a choice and its own proof from ${cv ? "a CV" : "chat"}`, async ({
    page,
  }) => checkNewFacts(page, cv));

test("Group skills starts at one press and opens the comparison in Profile chat", async ({
  page,
}) => {
  const { seen, sent } = await setup(page);
  seen.sent = "Group my skills.";
  await page.route("**/api/v1/career/entries?*", async (r) => {
    const { items } = await (await r.fetch()).json();
    await r.fulfill({
      json: {
        total: 2,
        items: ["Go", "SQL"].map((title, i) => ({
          ...items[0],
          id: "skill" + i,
          kind: "skill",
          title,
          skills: [],
          verified: true,
          visibility: "visible",
          highlights: [],
        })),
      },
    });
  });
  await go(page, "profile");
  const see = button(page, "See what goes to group skills");
  await see.click();
  const dialog = page.getByRole("dialog", { name: "Group skills" });
  await expect(dialog).toContainText("It goes to");
  await expect(dialog).toContainText(seen.sent);
  await fitsViewport(page);
  await button(page, "Not now").click();
  await expect(see).toBeFocused();
  expect(sent).toHaveLength(0);
  await button(page, "Group skills").click();
  await expect(input(page)).toBeVisible();
  expect(sent).toMatchObject([{ group_skills: true, text: seen.sent }]);
});
