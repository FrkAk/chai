import { test, expect, type Page } from "./fixtures";
import {
  call,
  comeBack,
  findings,
  fitsViewport,
  go,
  isPhone,
  settled,
  useTheme,
} from "./session";
import { first } from "./areas/screen";
import { antigravity, program, showAi, showChecks } from "./matching";
import type { Schema } from "../src/api/client";

const question = "What does their grid data team work on?";
const answer =
  "They read **power meters**.\n\n- One site\n- Two teams\n\n<img src=x> [ad](https://example.org)";

/** A stored snapshot as the service sends it, with no program running. */
function message(
  number: number,
  text: string,
  state: Schema<"ChatMessage">["state"] = "complete",
): Schema<"ChatMessage"> {
  const person = number % 2 === 1;
  return {
    id: "message-" + number,
    number,
    application_id: "example",
    by: person ? "person" : "chai",
    delivered: person ? true : null,
    text: person ? text : null,
    as_sent: person ? text : null,
    provider: "claude",
    model: "opus",
    state,
    question_id: null,
    created_at: "2026-12-01",
    code: null,
    parts:
      person || !text
        ? []
        : [
            {
              kind: "talk",
              text,
              complete: true,
              checking: false,
              looked: false,
            },
          ],
  };
}

/** The local server supplies the desk. Only the programs and their answers stand in. */
async function setup(page: Page, sent = false) {
  await go(page, "today");
  const id = await first(
    page,
    "/applications?stage=" + (sent ? "applied" : "ready") + "&limit=1",
  );
  const path = "/applications/" + id;
  const talk: Schema<"Conversation"> = {
    version: 0,
    messages: [],
    new_talk: null,
    kept: {},
    read_only: sent,
    search: true,
  };
  const preview: Schema<"ChatPreview"> = {
    account: "reader@example.org",
    model: "opus",
    effort: "medium",
    sent: "Posting and facts",
    search: true,
    search_text: "Public question only",
    search_model: "opus",
    search_effort: "medium",
    notice: null,
    as_sent: "",
    allowed: true,
    code: null,
    message: null,
    ad_cut: false,
    continues: false,
    digest: "a".repeat(64),
    second_look: "Second request with the draft",
  };
  const sends: Schema<"ChatSend">[] = [];
  const programs = await showAi(page);
  await page.route("**" + path + "/chat/preview", (r) => {
    const body: Schema<"ChatQuestion"> = r.request().postDataJSON();
    const allowed = !!programs[body.provider].permission?.current;
    return r.fulfill({ json: { ...preview, allowed, as_sent: body.text } });
  });
  await page.route("**" + path + "/chat{,\?*}", async (r) => {
    if (r.request().method() === "PATCH") {
      const body = r.request().postDataJSON();
      expect(body.expected_version).toBe(talk.version);
      preview.search = talk.search = body.search;
      talk.version++;
      return r.fulfill({ json: talk });
    }
    if (r.request().method() === "DELETE") {
      talk.messages = [];
      talk.kept = {};
      talk.version++;
      return r.fulfill({ json: { deleted: true } });
    }
    if (r.request().method() === "POST") {
      const body = r.request().postDataJSON();
      sends.push(body);
      if (body.retry_id) talk.messages.splice(-2);
      const n = talk.messages.length;
      const { question_id = null } = body;
      talk.messages.push(
        { ...message(n + 1, body.text), question_id },
        { ...message(n + 2, "", "writing"), question_id },
      );
      return r.fulfill({
        status: 202,
        json: { version: ++talk.version, message_id: talk.messages.at(-1)!.id },
      });
    }
    return r.fulfill({ json: talk });
  });
  await page.route("**" + path + "/chat/*/stop?*", (r) => {
    expect(
      new URL(r.request().url()).searchParams.get("expected_version"),
    ).toBe(String(talk.version));
    const current = talk.messages.at(-1)!;
    current.state = "stopped";
    return r.fulfill({ json: current });
  });
  /** Open by its tab, also after a reload. */
  async function open() {
    await go(page, path.slice(1));
    await page.getByRole("tab", { name: "Chai", exact: true }).click();
    await expect(messages).toBeVisible();
  }
  const messages = page.getByRole("region", { name: "Messages" });
  const input = page.getByRole("textbox", { name: "Write to chai" });
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  return {
    id,
    path,
    talk,
    preview,
    sends,
    programs,
    open,
    messages,
    input,
    button,
  };
}

test("the question for the harness stands in the talk, and its yes sends the same words", async ({
  page,
}) => {
  const { path, talk, open, input, messages, button, sends, programs } =
    await setup(page);
  for (const id of ["claude", "codex"] as const)
    programs[id] = program("signed_in", { permission: null });
  await page.route("**" + path + "/chat/message-2", (r) => {
    talk.messages[1] = message(2, answer);
    expect(r.request().headers().accept).toBe("application/x-ndjson");
    return r.fulfill({
      body: [message(2, "First words", "writing"), message(2, answer)]
        .map((m) => JSON.stringify(m) + "\n")
        .join(""),
    });
  });
  await open();
  await input.fill(question);
  await button("Send").press("Enter");
  const asks = messages.getByRole("heading", {
    name: "May chai use Claude Code?",
  });
  await expect(asks).toBeFocused();
  await expect(messages).toContainText(
    "It goes to Anthropic, as reader@example.org.",
  );
  await expect(messages).not.toContainText(/AGENTS|Google/);
  await expect(button("Use Claude Code")).toBeInViewport({ ratio: 1 });
  expect(await findings(page)).toEqual([]);
  await button("Not now").click();
  await expect(asks).toHaveCount(0);
  await expect(input).toBeFocused();
  await expect(input).toHaveValue(question);
  await button("Send").click();
  await expect(asks).toBeFocused();
  expect(sends).toHaveLength(0);
  await button("Use Claude Code").click();
  await expect(
    messages.locator("strong").filter({ hasText: "power meters" }),
  ).toHaveText("power meters");
  await expect(asks).toHaveCount(0);
  await expect(messages.getByRole("listitem")).toHaveCount(2);
  await expect(messages.locator("a,img")).toHaveCount(0);
  await expect(messages).not.toContainText("First words");
  await expect(messages).toContainText("<img src=x>");
  expect(sends).toEqual([
    expect.objectContaining({
      account: "reader@example.org",
      digest: "a".repeat(64),
      text: question,
    }),
  ]);
  await expect(input).toHaveValue("");
  await button("See what goes").click();
  await expect(messages).toContainText("Opus with medium effort");
  await expect(messages).toContainText(
    "Your Writing rules, except those for CVs",
  );
  await expect(messages).toContainText(
    "Chai may send the last complete draft for a second read.",
  );
  await messages.getByText("Show the text chai sends").click();
  await expect(messages).toContainText("Second request with the draft");
  expect(await findings(page)).toEqual([]);
});

test("reopening a writing answer keeps the first word, Stop and a new unsent message", async ({
  page,
}) => {
  const { open, input, messages, button, talk, path } = await setup(page);
  const end = Promise.withResolvers<void>();
  await page.route("**" + path + "/chat/message-2", async (r) => {
    await end.promise;
    await r.abort();
  });
  try {
    talk.messages = [message(1, question), message(2, "", "writing")];
    await open();
    await expect(messages.locator("[data-waiting]")).toHaveCount(1);
    await input.fill("Shorter, please.");
    talk.messages[1] = message(2, "Some words", "writing");
    await page.reload();
    await open();
    await expect(messages).toContainText("Some words");
    await expect(messages.locator("[data-waiting]")).toHaveCount(0);
    await expect(input).toHaveValue("Shorter, please.");
    await button("Stop").click();
    await expect(messages.getByText("Stopped.", { exact: true })).toBeVisible();
    await expect(messages).toBeFocused();
    await expect(input).toHaveValue("Shorter, please.");
  } finally {
    end.resolve();
  }
});

test("a refusal keeps the message, and another account is asked for before anything goes", async ({
  page,
}) => {
  const { open, input, messages, button, preview, path, programs, sends } =
    await setup(page);
  await open();
  await input.fill("ü".repeat(2001));
  await expect(button("Send")).toBeDisabled();
  const background = () =>
    button("Send").evaluate((el) => getComputedStyle(el).backgroundColor);
  const disabled = await background();
  await button("Send").hover();
  expect(await background()).toBe(disabled);
  await input.fill(question);
  await page.route(
    "**" + path + "/chat",
    (r) =>
      r.fulfill({
        status: 409,
        json: {
          error: {
            code: "conflict",
            message: "What goes changed. Try again.",
          },
        },
      }),
    { times: 1 },
  );
  await button("Send").click();
  await expect(
    page.getByRole("alert").filter({ hasText: "What goes changed." }),
  ).toBeInViewport({ ratio: 1 });
  await expect(input).toHaveValue(question);
  await button("See what goes").click();
  await button("Ask Codex").click();
  preview.account = {
    email: "second@example.org",
    workspace: "Forest",
    user_digest: "private id",
  };
  preview.sent = "New checked facts";
  preview.model = "gpt-6.2-sol";
  preview.search_model = "gpt-6-luna";
  preview.search_effort = null;
  await button("Read again").click();
  await expect(messages).toContainText("second@example.org, Forest");
  await expect(messages).toContainText("Codex uses Sol with medium effort");
  await expect(messages).toContainText("Codex can use Luna to search");
  await expect(messages).not.toContainText("private id");
  await messages.getByText("Show the text chai sends").click();
  await expect(messages).toContainText("New checked facts");
  programs.codex = program("signed_in", {
    account: "second@example.org",
    permission: {
      account: "reader@example.org",
      at: "2026-12-01T09:00:00+00:00",
      current: false,
    },
  });
  await button("Send").click();
  await expect(
    messages.getByRole("heading", {
      name: "Codex is now signed in as second@example.org",
    }),
  ).toBeFocused();
  expect(sends).toHaveLength(0);
  await button("Use this account").click();
  await expect
    .poll(() => sends)
    .toMatchObject([{ provider: "codex", text: question }]);
});

test("plan, busy, sign-in and restart messages stay readable at the end of 30 turns", async ({
  page,
}) => {
  const { open, talk, button, input, messages } = await setup(page);
  for (let n = 1; n < 60; n += 2)
    talk.messages.push(message(n, question), message(n + 1, "", "stopped"));
  for (const [i, code] of [
    "pending_quota",
    "busy",
    "signed_out",
    "account_changed",
  ].entries())
    Object.assign(talk.messages[59 - 2 * i], {
      state: "failed",
      code,
      message: [
        "Check your plan limit.",
        "Chai is busy.",
        "Sign in again.",
        "The account changed.",
      ][i],
    });
  await open();
  for (const word of [
    "plan limit",
    "busy",
    "Sign in",
    "account changed",
    "restarts",
  ])
    await expect(messages).toContainText(word);
  await expect(input).toBeVisible();
  await button("See what goes").click();
  await button("Delete the talk").click();
  await expect(
    page.getByText(
      "Chai deletes it here and in the harness. Your kept answers stay.",
    ),
  ).toBeVisible();
  const confirm = page.getByRole("dialog", {
    name: "Delete the talk",
  });
  await expect(confirm.getByRole("button", { name: "Keep it" })).toBeFocused();
  await expect(
    confirm.getByRole("heading", {
      name: "Delete this talk?",
    }),
  ).toBeVisible();
  await expect(
    confirm.getByRole("button", { name: "Delete the talk" }),
  ).toBeInViewport({ ratio: 1 });
  await page.keyboard.press("Escape");
  await expect(button("Delete the talk")).toBeFocused();
  await button("Delete the talk").click();
  expect(talk.messages).toHaveLength(60);
  await confirm.getByRole("button", { name: "Delete the talk" }).click();
  await expect(input).toBeVisible();
  await expect(messages).toContainText("Ask about this job");
});

test("the page says what the harness has of this talk and where a new one begins", async ({
  page,
}) => {
  const { talk, preview, open, messages, input, button } = await setup(page);
  const keeps = "The harness keeps this talk on this computer";
  const rest = "The harness already has the rest. This is what is new.";
  talk.messages = [message(1, "Which routes?"), message(2, "City routes.")];
  await open();
  await expect(messages).not.toContainText("New talk.");
  await input.fill("Shorter?");
  await button("See what goes").click();
  await expect(messages).toContainText(keeps);
  await expect(messages).not.toContainText(rest);
  await button("Back").click();
  preview.continues = true;
  await button("See what goes").click();
  await expect(messages).toContainText(rest);
  await button("Back").click();
  talk.new_talk = 3;
  await button("Send").click();
  await expect(messages).toContainText(
    /City routes\..*New talk\. The harness does not know the messages above\.Shorter\?/s,
  );
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
});

test("sent applications show only their existing talk", async ({ page }) => {
  const { talk, preview, open, messages, input, button } = await setup(
    page,
    true,
  );
  preview.code = "sent";
  talk.messages = [message(1, question), message(2, answer)];
  await open();
  await expect(messages).toContainText("power meters");
  await expect(input).toHaveCount(0);
  await button("See what goes").click();
  await expect(messages).toContainText("Anthropic");
  await expect(messages).not.toContainText("The harness keeps this talk");
  await expect(button("Delete the talk")).toHaveCount(0);
  if (isPhone(page)) {
    await page.keyboard.press("Escape");
    await expect(page.getByRole("tab", { name: "Now" })).toBeFocused();
  }
});

test("without a signed-in harness the desk still explains how to go on", async ({
  page,
}) => {
  const { open, messages, programs, button } = await setup(page);
  programs.claude = program("not_installed");
  programs.antigravity = program("signed_out");
  programs.codex = program("signed_out");
  await open();
  await expect(button("Ask Claude Code")).toHaveCount(0);
  await expect(messages).toContainText("Codex is signed out");
  await button("Ask Antigravity").click();
  await expect(messages).toContainText("Antigravity is signed out");
  await expect(button("Look again")).toBeVisible();
});

const formQuestion = "Tell us about a hard technical problem you solved.";
const example =
  "I checked 𝟛 paths and found one lookup per row. I put the result in Redis.";

/** A mark after a character with two UTF-16 code units. */
function draft(text = example) {
  const reply = message(2, "");
  reply.question_id = "problem";
  const start = [...text.split("Redis")[0]].length;
  reply.parts = [
    {
      kind: "draft",
      text,
      length: text.length,
      complete: true,
      checking: false,
      looked: true,
      marks: text.includes("Redis")
        ? [
            {
              start,
              end: start + 5,
              reason: "unsaid",
              text: "Redis",
              why: "You did not mention a cache.",
            },
          ]
        : [],
    },
  ];
  return reply;
}

/** Keep the real application's version, validation and undo, with a stand-in for the draft. */
async function withForm(page: Page) {
  const scene = await setup(page);
  const { path, talk } = scene;
  const before = await call(page, path);
  const questions = [
    { id: "problem", label: formQuestion, max_length: 600 },
    { id: "short", label: "Why us?", max_length: 10 },
  ];
  const app = await call(page, path, "PATCH", {
    expected_version: before.version,
    questions,
    answers: { problem: "My earlier answer." },
  });
  const commits: Schema<"ChatKeep">[] = [];
  await page.route("**" + path + "/chat/keep", async (route) => {
    const body = route.request().postDataJSON();
    commits.push(body);
    if (body.question_id === "problem" && !body.replace)
      return route.fulfill({
        status: 409,
        json: {
          error: {
            code: "has_answer",
            message: "This question has an answer. Replace it?",
          },
        },
      });
    const id = body.question_id ?? "new";
    const part = talk.messages[1].parts[body.part];
    const changed = await route.fetch({
      url: route.request().url().replace("/chat/keep", ""),
      method: "PATCH",
      postData: {
        expected_version: body.expected_version,
        answers: { ...app.answers, [id]: part.text },
        questions: body.label
          ? [...questions, { id, label: body.label }]
          : questions,
      },
    });
    expect(changed.ok()).toBe(true);
    talk.kept = { [id]: { message_id: body.message_id, part: body.part } };
    await route.fulfill({ response: changed });
  });
  await page.route("**" + path, async (route) => {
    if (route.request().method() === "PATCH") {
      expect(route.request().postDataJSON().expected_version).toBe(
        app.version + 1,
      );
      talk.kept = {};
    }
    await route.continue();
  });
  return { ...scene, commits, app };
}

test("Ask chai sends a form question by itself, keeps only after a yes and undoes that version", async ({
  page,
}) => {
  const { talk, path, messages, button, commits, sends } = await withForm(page);
  await page.route("**" + path + "/chat/message-2", (route) => {
    talk.messages[1] = draft();
    return route.fulfill({ body: JSON.stringify(talk.messages[1]) + "\n" });
  });
  await go(page, path.slice(1));
  await page
    .getByRole("button", { name: "Ask chai: " + formQuestion })
    .press("Enter");
  await expect(
    page.locator(".chat-write").getByText("Up to 600"),
  ).toBeVisible();
  await button("Send").click();
  await expect(messages.locator(".q.no")).toHaveText("Redis");
  expect(sends[0]).toMatchObject({
    text: "",
    question_id: "problem",
  });
  await expect(messages).toContainText(example.length + " of 600");
  await button("Keep it").click();
  const dialog = page.getByRole("dialog", { name: "Keep this answer" });
  await expect(dialog.getByRole("button", { name: "Cancel" })).toBeVisible();
  const destination = dialog.getByLabel("Which question?");
  await expect(destination).toHaveValue("problem");
  await expect(
    dialog.getByText(formQuestion, { exact: true }).filter({ visible: true }),
  ).toBeVisible();
  await expect(dialog.locator(".q.no")).toHaveText("Redis");
  await destination.selectOption("short");
  await expect(dialog).toContainText("characters too long");
  await expect(dialog.getByRole("button", { name: "Keep it" })).toBeDisabled();
  await destination.selectOption("problem");
  await dialog.getByRole("button", { name: "Keep it" }).click();
  await expect(
    dialog.getByText("My earlier answer.", { exact: false }),
  ).toBeFocused();
  await expect(
    dialog.getByText("My earlier answer.", { exact: false }),
  ).toBeInViewport();
  await dialog.getByRole("button", { name: "Replace it" }).click();
  await expect(messages).toContainText("Kept with your answers");
  await expect(messages.getByRole("button", { name: "Undo" })).toBeFocused();
  await expect(messages.locator(".ch-note")).toHaveCount(0);
  await expect(page.locator(".chat-write").getByText("Up to 600")).toHaveCount(
    0,
  );
  expect(commits.map((c) => c.replace)).toEqual([false, true]);
  await button("See what goes").click();
  await button("Back").click();
  await expect(messages.getByRole("button", { name: "Undo" })).toBeVisible();
  if (!isPhone(page)) {
    const list = page.getByRole("region", { name: "Questions on their form" });
    await expect(list).toContainText(example);
    await expect(list.locator(".q.no")).toHaveCount(0);
    await expect(list).not.toContainText("You did not mention a cache.");
    await list.getByRole("button", { name: /^Copy the answer/ }).click();
    await expect(list.getByRole("button", { name: "Copied" })).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
  }
  await messages.getByRole("button", { name: "Undo" }).click();
  await expect(messages.getByRole("button", { name: "Keep it" })).toBeVisible();
  expect((await call(page, path)).answers.problem).toBe("My earlier answer.");
});

/** The chosen question above the field. */
const attached = (page: Page) => page.locator(".chat-write .chat-question");

test("a question stays with the message and its follow-ups after a reload, until Remove", async ({
  page,
}) => {
  const { talk, path, open, input, button, messages, sends } =
    await withForm(page);
  await page.route(/\/chat\/message-\d+$/, (route) => {
    const reply = talk.messages.at(-1)!;
    Object.assign(reply, {
      state: "complete",
      parts: message(2, "Tell me more.").parts,
    });
    return route.fulfill({ body: JSON.stringify(reply) + "\n" });
  });
  /** Send these words and wait for the answer to them. */
  const say = async (words: string) => {
    const before = sends.length;
    await input.fill(words);
    await button("Send").click();
    await expect(messages.getByText("Tell me more.")).toHaveCount(before + 1);
    return sends[before];
  };
  /** Load the page again and open the talk. */
  const again = async () => {
    await page.reload();
    await open();
  };
  await go(page, path.slice(1));
  await button("Ask chai: Why us?").click();
  await input.fill("Name their trams.");
  await again();
  await expect(input).toHaveValue("Name their trams.");
  await expect(attached(page)).toContainText("Why us?");
  expect((await say("Name their trams.")).question_id).toBe("short");

  await again();
  await expect(attached(page)).toContainText("Why us?");
  await expect(attached(page)).toContainText("Up to 10");
  await expect(button("Send")).toBeDisabled();
  expect((await say("Shorter.")).question_id).toBe("short");

  await again();
  await button("Remove").click();
  await expect(attached(page)).toHaveCount(0);
  await again();
  await expect(input).toBeVisible();
  await expect(attached(page)).toHaveCount(0);
  expect(await say("What do they build?")).not.toHaveProperty("question_id");
  await again();
  await expect(messages).toContainText("What do they build?");
  await expect(attached(page)).toHaveCount(0);
});

test("a question is no longer attached by itself once it has an answer", async ({
  page,
}) => {
  const { talk, path, input, button, messages } = await withForm(page);
  await page.route("**" + path + "/chat/message-2", (route) => {
    Object.assign(talk.messages[1], message(2, "Tell me more."), {
      question_id: "short",
    });
    return route.fulfill({ body: JSON.stringify(talk.messages[1]) + "\n" });
  });
  await go(page, path.slice(1));
  await button("Ask chai: Why us?").click();
  await button("Send").click();
  await expect(messages).toContainText("Tell me more.");
  await expect(attached(page)).toContainText("Why us?");
  await expect(button("Send")).toBeDisabled();
  await input.fill("And now?");
  await page.unroute("**" + path);
  if (isPhone(page)) await button("Close").click();
  await button("Write it: Why us?").click();
  const own = page.getByRole("dialog", { name: "Your answer" });
  await own.getByRole("textbox", { name: "Why us?" }).fill("Trams.");
  await own.getByRole("button", { name: "Keep it", exact: true }).click();
  await expect(own).toHaveCount(0);
  await page.getByRole("tab", { name: "Chai", exact: true }).click();
  await expect(input).toHaveValue("And now?");
  await expect(attached(page)).toHaveCount(0);
});

test("Keep it offers the last question of the talk, then the only one without an answer", async ({
  page,
}) => {
  const { talk, path, open, messages, button, commits } = await withForm(page);
  const keep = page.getByRole("dialog", { name: "Keep this answer" });
  const destination = keep.getByLabel("Which question?");
  /** The question that the sheet offers for the last draft. */
  const offers = async (id: string) => {
    await page.reload();
    await open();
    await messages.getByRole("button", { name: "Keep it" }).last().click();
    await expect(destination).toHaveValue(id);
  };
  const reply = { ...draft("Your trams."), question_id: null };
  talk.messages = [message(1, "Why us?"), reply];
  await offers("short");

  talk.messages = [
    { ...message(1, ""), question_id: "problem" },
    { ...message(2, "Which one?"), question_id: "problem" },
    message(3, "The lookups."),
    { ...reply, id: "message-4", number: 4 },
  ];
  await offers("problem");
  await keep.getByRole("button", { name: "Keep it" }).click();
  await expect(keep).toContainText("My earlier answer.");
  await expect(button("Replace it")).toBeVisible();
  expect(commits.map((c) => c.replace)).toEqual([false]);

  const { version, questions } = await call(page, path);
  await page.unroute("**" + path);
  await call(page, path, "PATCH", {
    expected_version: version,
    questions: [...questions, { id: "start", label: "When can you start?" }],
  });
  talk.messages = [message(1, "Why us?"), reply];
  await offers("");
});

test("an unchecked draft warns in the chat, and the kept answer is only its words", async ({
  page,
}) => {
  const { open, talk, messages, button, commits } = await withForm(page);
  const reply = draft("I checked each lookup.");
  Object.assign(reply.parts[0], {
    looked: false,
    look_reason: "The plan is used up.",
  });
  reply.question_id = null;
  talk.messages = [message(1, question), reply];
  await open();
  await expect(messages).toContainText("The plan is used up.");
  await expect(messages.getByText(/^Checked by /)).toHaveCount(0);
  await messages.getByRole("button", { name: "Copy", exact: true }).click();
  const copy = page.getByRole("dialog", { name: "Check before copying" });
  await expect(copy).toContainText("Not checked.");
  await copy.getByRole("button", { name: "Copy anyway" }).click();
  await expect(copy).toContainText("Copied");
  await page.keyboard.press("Escape");
  await button("Keep it").click();
  const keep = page.getByRole("dialog", { name: "Keep this answer" });
  await keep.getByLabel("Which question?").selectOption("A new question");
  await keep.getByLabel("Their question").fill("What did you do?");
  await keep.getByRole("button", { name: "Keep it" }).click();
  await expect(messages).toContainText("Kept with your answers. Not checked.");
  expect(commits[0].label).toBe("What did you do?");
  await button("See what goes").click();
  await button("Delete the talk").click();
  await page
    .getByRole("dialog", { name: "Delete the talk" })
    .getByRole("button", { name: "Delete the talk" })
    .click();
  await expect(messages).toContainText("Ask about this job");
  if (isPhone(page)) await page.keyboard.press("Escape");
  const list = page.getByRole("region", { name: "Questions on their form" });
  await expect(list).toContainText("I checked each lookup.");
  await expect(list).not.toContainText("Not checked.");
  await list
    .getByRole("button", { name: "Copy the answer to What did you do?" })
    .click();
  await expect(list.getByRole("button", { name: "Copied" })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

/** An unchecked draft in which a second look finds one doubt. */
async function withDoubt(page: Page) {
  const scene = await withForm(page);
  const { path, talk } = scene;
  const text = "I checked each lookup.";
  const reply = draft(text);
  const part = reply.parts[0];
  part.looked = false;
  talk.messages = [message(1, question), reply];
  await page.route("**" + path + "/chat/recheck", (route) => {
    part.checking = true;
    return route.fulfill({
      status: 202,
      json: { message_id: reply.id, version: ++talk.version },
    });
  });
  await page.route("**" + path + "/chat/message-2", (route) => {
    const why = "You said you checked two.";
    Object.assign(part, {
      checking: false,
      looked: true,
      checked_by: "claude",
      marks: [{ start: 0, end: text.length, text, reason: "unsaid", why }],
    });
    return route.fulfill({ body: JSON.stringify(reply) + "\n" });
  });
  return { ...scene, text };
}

test("a doubt found by Look again after Keep stands below the kept line until the next Keep", async ({
  page,
}) => {
  const { open, messages, button, text } = await withDoubt(page);
  await open();
  const keep = page.getByRole("dialog", { name: "Keep this answer" });
  const note = messages.locator(".ch-note");
  await button("Keep it").click();
  await keep.getByRole("button", { name: "Keep it" }).click();
  await keep.getByRole("button", { name: "Replace it" }).click();
  await expect(messages).toContainText("Kept with your answers. Not checked.");
  await button("Look again").click();
  await expect(note).toHaveText(
    "Is this sentence true?“I checked each lookup.”You said you checked two.",
  );
  await expect(messages.locator(".chat-kept")).toContainText(
    "Kept with your answers",
  );
  if (!isPhone(page)) {
    const list = page.getByRole("region", { name: "Questions on their form" });
    await expect(list).toContainText(text);
    await expect(list.locator(".q.no, .ch-note")).toHaveCount(0);
  }
  await messages.getByRole("button", { name: "Undo" }).click();
  await expect(messages.locator(".chat-draft .ch-note")).toBeVisible();
  await settled(page);
  await button("Keep it").click();
  await keep.getByRole("button", { name: "Keep it" }).click();
  await keep.getByRole("button", { name: "Replace it" }).click();
  await expect(messages.locator(".chat-kept")).toBeVisible();
  await expect(note).toHaveCount(0);
});

test("a doubt found after Keep is there on return, also when Look again was pressed before Keep", async ({
  page,
}) => {
  const { open, talk, messages, button, programs } = await withDoubt(page);
  programs.claude = program("signed_in", { permission: null });
  await open();
  await button("Look again").click();
  await expect(button("Use Claude Code")).toBeVisible();
  await button("Keep it").click();
  const keep = page.getByRole("dialog", { name: "Keep this answer" });
  await keep.getByRole("button", { name: "Keep it" }).click();
  await keep.getByRole("button", { name: "Replace it" }).click();
  await expect(messages).toContainText("Kept with your answers. Not checked.");
  await expect(messages.locator(".ch-note")).toHaveCount(0);
  await button("Use Claude Code").click();
  await expect(messages.locator(".ch-note")).toContainText(
    "You said you checked two.",
  );
  await page.reload();
  await open();
  expect(Object.keys(talk.kept)).toEqual(["problem"]);
  await expect(messages.locator(".chat-kept + .ch-note")).toContainText(
    "You said you checked two.",
  );
});

test("the checker appears under only the draft with a recorded second read", async ({
  page,
}) => {
  const { open, talk, messages } = await setup(page);
  const reply = draft();
  reply.parts = [
    { ...reply.parts[0], text: "An older draft.", marks: [] },
    { ...reply.parts[0], checked_by: "codex" },
  ];
  talk.messages = [message(1, question), reply];
  await open();
  const bylines = messages.getByText(/^Checked by /);
  await expect(bylines).toHaveCount(1);
  await expect(bylines).toHaveText("Checked by Codex.");
  await expect(messages.locator(".chat-draft").last()).toContainText(
    "Checked by Codex.",
  );
});

test("a second look goes at one press and has its own Stop and marks, leaving a complete draft available", async ({
  page,
}) => {
  const { open, talk, messages, button, path, input } = await setup(page);
  const reply = draft();
  const part = reply.parts[0];
  part.looked = false;
  talk.messages = [message(1, question), reply];
  const end = Promise.withResolvers<void>();
  await page.route("**" + path + "/chat/message-2", async (route) => {
    await end.promise;
    await route.abort();
  });
  await page.route("**" + path + "/chat/recheck", (route) => {
    const body = route.request().postDataJSON();
    expect(body).toMatchObject({
      message_id: reply.id,
      part: 0,
      expected_version: 0,
    });
    expect(body.text).toBe("");
    expect(body).not.toHaveProperty("question_id");
    expect(body).not.toHaveProperty("retry_id");
    part.checking = true;
    return route.fulfill({
      status: 202,
      json: { message_id: reply.id, version: ++talk.version },
    });
  });
  await page.route("**" + path + "/chat/message-2/stop?*", (route) => {
    expect(
      new URL(route.request().url()).searchParams.get("expected_version"),
    ).toBe("1");
    part.checking = false;
    return route.fulfill({ json: reply });
  });
  try {
    await open();
    await input.fill("Another question");
    await button("Look again").click();
    await expect(messages).toContainText("Being checked");
    await expect(messages.getByText(/^Checked by /)).toHaveCount(0);
    await expect(
      messages.getByRole("button", { name: /Keep it|Copy/ }),
    ).toHaveCount(0);
    await expect(messages.locator(".q.no")).toHaveText("Redis");
    await button("Stop").click();
    await expect(messages).toContainText("Not checked.");
    await expect(messages.getByText(/^Checked by /)).toHaveCount(0);
    await expect(button("Keep it")).toBeVisible();
    await expect(input).toHaveValue("Another question");
  } finally {
    end.resolve();
  }
});

test("an undelivered message returns to the field and can go again", async ({
  page,
}) => {
  const { open, talk, messages, input, button, preview, sends, path } =
    await setup(page);
  talk.messages = [
    { ...message(1, question), delivered: false },
    Object.assign(message(2, "", "failed"), { message: "Check your sign-in." }),
  ];
  await page.route("**" + path + "/chat/message-2", (route) =>
    route.fulfill({ body: JSON.stringify(message(2, "Done")) + "\n" }),
  );
  Object.assign(preview, { code: "busy", account: null });
  await open();
  await expect(input).toHaveValue(question);
  await expect(messages).not.toContainText(question);
  await expect(messages).toContainText("Not sent.");
  await expect(button("Send again")).toBeVisible();
  await button("See what goes").click();
  await expect(messages).toContainText("could not read the account");
  Object.assign(preview, { code: null, account: "new@example.org" });
  await button("Read again").click();
  expect(sends).toHaveLength(0);
  await expect(messages).toContainText("new@example.org");
  await button("Send again").click();
  await expect.poll(() => sends.length).toBe(1);
  expect(sends[0]).toMatchObject({
    retry_id: "message-1",
    text: question,
  });
});

test("a reader further up stays there as the final words arrive, including long words in large type", async ({
  page,
}) => {
  await useTheme(page, "dark");
  const { open, talk, path, messages } = await setup(page);
  const long =
    "Energieversorgungsunternehmen".repeat(12) + "\n" + "database".repeat(30);
  talk.messages = [message(1, long), message(2, long.repeat(8), "writing")];
  const end = Promise.withResolvers<void>();
  await page.route("**" + path + "/chat/message-2", async (route) => {
    await end.promise;
    talk.messages[1] = message(2, long.repeat(8) + "\nFinished.");
    return route.fulfill({ body: JSON.stringify(talk.messages[1]) + "\n" });
  });
  try {
    await open();
    await page.evaluate(() => {
      const style = new CSSStyleSheet();
      style.replaceSync(
        "* {font-size:20px!important;line-height:1.5!important;letter-spacing:0.12em!important;word-spacing:0.16em!important}",
      );
      document.adoptedStyleSheets = [style];
    });
    await fitsViewport(page);
    await messages.press("Home");
    await expect.poll(() => messages.evaluate((el) => el.scrollTop)).toBe(0);
    expect(
      await messages.evaluate((el) => el.scrollWidth - el.clientWidth),
    ).toBe(0);
    end.resolve();
    await expect(messages).toContainText("Finished.");
    expect(await messages.evaluate((el) => el.scrollTop)).toBe(0);
    expect(await findings(page)).toEqual([]);
  } finally {
    end.resolve();
  }
});

test("an interrupted delivery stays in the talk without a retry until the program confirms it", async ({
  page,
}) => {
  const { talk, open, messages, input, button } = await setup(page);
  const person: Schema<"ChatMessage"> = {
    ...message(1, question),
    delivered: null,
    as_sent: "Shorter",
  };
  talk.messages.push(person, message(2, "", "stopped"));
  const unknown = "Chai does not know whether your message arrived.";
  await open();
  await expect(messages).toContainText(unknown);
  await expect(
    page.getByRole("status").filter({ hasText: unknown }),
  ).toHaveCount(1);
  await expect(messages.getByText(question)).toHaveCount(1);
  await expect(messages).not.toContainText("Not sent.");
  await expect(messages).not.toContainText("What went");
  await expect(input).toHaveValue("");
  await expect(button("Send again")).toHaveCount(0);
  person.delivered = true;
  await page.reload();
  await open();
  await expect(messages).not.toContainText(unknown);
  await expect(messages).toContainText("What went: Shorter");
});

test("only confirmed delivery offers a new try after a failure, separate from the first request", async ({
  page,
}) => {
  const { path, talk, open, messages, input, button, sends } =
    await setup(page);
  talk.messages = [
    { ...message(1, question), delivered: null },
    message(2, "First words", "writing"),
  ];
  const finish = Promise.withResolvers<void>();
  const reading = Promise.withResolvers<void>();
  const release = Promise.withResolvers<void>();
  await page.route("**" + path + "/chat/message-2", async (route) => {
    await finish.promise;
    talk.messages[0].delivered = true;
    const result = {
      ...message(2, "First words", "failed"),
      code: "pending_quota",
      message: "Check your plan limit.",
    };
    talk.messages[1] = result;
    await route.fulfill({ body: JSON.stringify(result) + "\n" });
  });
  try {
    await open();
    await expect(messages).toContainText("First words");
    await page.route("**" + path + "/chat", async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      reading.resolve();
      await release.promise;
      await route.fulfill({ json: talk });
    });
    finish.resolve();
    await reading.promise;
    await expect(messages.getByText(question)).toBeVisible();
    await expect(input).toHaveValue("");
    release.resolve();
    await expect(messages).toContainText("Check your plan limit.");
    await expect(messages).not.toContainText("Not sent.");
    await expect(input).toHaveValue(question);
    await expect(messages.getByText(question)).toHaveCount(1);
    expect(sends).toHaveLength(0);
    await page.route("**" + path + "/chat/message-4", (route) =>
      route.fulfill({ body: JSON.stringify(message(4, "Done.")) + "\n" }),
    );
    await button("Try again").click();
    await expect.poll(() => sends.length).toBe(1);
    expect(sends[0].text).toBe(question);
    expect(sends[0]).not.toHaveProperty("retry_id");
  } finally {
    finish.resolve();
    release.resolve();
  }
});

test("every Ask chai opens the question and focuses the field, including a repeated press below the fold", async ({
  page,
}) => {
  const { path, input, button } = await setup(page);
  const before = await call(page, path);
  const questions = Array.from({ length: 9 }, (_, i) => ({
    id: "q" + i,
    label: "Which dispatch team did you help on day " + (i + 1) + "?",
    max_length: 60,
  }));
  await call(page, path, "PATCH", {
    expected_version: before.version,
    questions,
  });
  await go(page, path.slice(1));
  for (const [step, index] of [8, 6, 6].entries()) {
    if (step && isPhone(page)) await page.keyboard.press("Escape");
    const { label } = questions[index];
    const ask = button("Ask chai: " + label);
    await ask.scrollIntoViewIfNeeded();
    await ask.click();
    await expect(input).toBeFocused();
    await page.keyboard.type("x");
    await expect(input).toHaveValue("x".repeat(step + 1));
    await expect(page.locator(".chat-write .chat-question")).toContainText(
      label,
    );
    for (const control of [
      isPhone(page)
        ? button("Close")
        : page.getByRole("tab", { name: "Chai", exact: true }),
      button("See what goes"),
      page.locator(".chat-write .chat-question"),
      input,
      button("Send"),
    ])
      await expect(control).toBeInViewport({ ratio: 1 });
  }
});

test("the question, message and Send fit above the keyboard and the dock", async ({
  page,
}) => {
  const { path, messages, input, button } = await withForm(page);
  const phone = isPhone(page);
  if (!phone) await page.setViewportSize({ width: 768, height: 1024 });
  await go(page, path.slice(1));
  await button("Ask chai: " + formQuestion).click();
  await expect(input).toBeFocused();
  const summary = page.locator(".chat-write summary");
  await summary.click();
  await expect(summary).toHaveText(formQuestion);
  await expect(page.locator(".chat-write details")).toHaveAttribute("open", "");
  await summary.click();
  for (const [width, height] of phone
    ? [
        [390, 844],
        [390, 422],
        [360, 640],
        [360, 320],
      ]
    : [[768, 1024]]) {
    await page.setViewportSize({ width, height });
    if (phone && height >= 640)
      expect((await messages.boundingBox())!.height).toBeGreaterThanOrEqual(
        0.7 * height,
      );
    for (const control of [button("Remove"), input, button("Send")])
      await expect(control).toBeInViewport({ ratio: 1 });
    await button("Send").click({ trial: true });
  }
  if (phone) {
    await button("Close").click();
    await expect(page.getByRole("tab", { name: "Steps" })).toBeFocused();
  }
});

test("several doubts are one question with every sentence and reason, also beside Copy anyway", async ({
  page,
}) => {
  const { talk, open, messages, button } = await setup(page);
  const reply = draft("Seven routes. Five people.");
  reply.parts[0].marks = [
    {
      start: 0,
      end: 13,
      text: "Seven routes.",
      reason: "unsaid",
      why: "You said six.",
    },
    {
      start: 14,
      end: 26,
      text: "Five people.",
      reason: "unsaid",
      why: "You named no team.",
    },
  ];
  talk.messages = [message(1, question), reply];
  await open();
  await expect(messages.locator(".q.no")).toHaveText([
    "Seven routes.",
    "Five people.",
  ]);
  const doubts =
    "Are these sentences true?“Seven routes.”You said six.“Five people.”You named no team.";
  await expect(messages.locator(".ch-note")).toHaveText(doubts);
  await button("Copy").click();
  const check = page.getByRole("dialog", { name: "Check before copying" });
  await expect(check.locator(".ch-note")).toHaveText(doubts);
});

test("a doubt without an explanation still asks and says what is missing", async ({
  page,
}) => {
  const { talk, open, messages } = await setup(page);
  const text = "Seven routes.";
  const reply = draft(text);
  reply.parts[0].marks = [
    { start: 0, end: text.length, text, reason: "unsaid", why: "" },
  ];
  talk.messages = [message(1, question), reply];
  await open();
  await expect(messages.locator(".ch-note")).toHaveText(
    "Is this sentence true?“Seven routes.”Your facts and messages do not say this.",
  );
});

test("an address chai took out is no question about the person", async ({
  page,
}) => {
  const { talk, open, messages } = await setup(page);
  const reply = draft("See [address removed]");
  reply.parts[0].marks = [
    {
      start: 4,
      end: 21,
      text: "[address removed]",
      reason: "nowhere",
      why: "chai does not know this address.",
    },
  ];
  talk.messages = [message(1, question), reply];
  await open();
  await expect(messages.locator(".ch-note")).toHaveText(
    "Check “[address removed]”. chai does not know this address.",
  );
});

test("a kept answer asks nothing more in the talk of a sent application", async ({
  page,
}) => {
  const { talk, open, messages, path } = await setup(page, true);
  const app = await call(page, path);
  const [id, text] = Object.entries<string>(app.answers)[0];
  const reply = draft(text);
  Object.assign(reply.parts[0], {
    marks: [{ start: 0, end: 3, text, reason: "unsaid", why: "You said six." }],
    looked: false,
    look_reason: "The check stopped.",
  });
  talk.messages = [message(1, question), reply, message(3, "And?"), draft()];
  talk.messages[3].id = "message-4";
  talk.kept = { [id]: { message_id: reply.id, part: 0 } };
  await open();
  const drafts = messages.locator(".chat-draft");
  await expect(drafts.first()).toContainText(text);
  await expect(drafts.first().locator(".q.no, .ch-note")).toHaveCount(0);
  await expect(drafts.first()).not.toContainText(/Not checked|check stopped/);
  await expect(drafts.last().locator(".ch-note")).toHaveCount(1);
});

test("the message field grows, scrolls and shrinks without hiding Send", async ({
  page,
}) => {
  const { open, input, button } = await setup(page);
  await open();
  const height = () => input.evaluate((field) => field.clientHeight);
  const start = await height();
  if (!isPhone(page)) {
    await expect(input).toHaveAccessibleDescription(
      "Enter sends. Shift+Enter starts a new line.",
    );
    await input.fill("One\nTwo");
    expect(await height()).toBe(start);
  }
  await input.fill("One\nTwo\nThree\nFour");
  expect(await height()).toBeGreaterThan(start);
  await input.fill("Bewerbungsformular ".repeat(60));
  const full = await height();
  expect(await input.evaluate((field) => field.scrollHeight)).toBeGreaterThan(
    full,
  );
  await input.fill("Bewerbungsformular ".repeat(95));
  expect(await height()).toBe(full);
  await expect(button("Send")).toBeInViewport({ ratio: 1 });
  await input.fill("");
  expect(await height()).toBe(start);
});

test("Enter sends from the field, except for composition, a line break and the question for the harness", async ({
  page,
}) => {
  const { open, input, messages, button, sends, path, talk, programs } =
    await setup(page);
  for (const id of ["claude", "codex"] as const)
    programs[id] = program("signed_in", { permission: null });
  await page.route("**" + path + "/chat/message-2", (route) => {
    talk.messages[1] = message(2, "All done.");
    return route.fulfill({ body: JSON.stringify(talk.messages[1]) + "\n" });
  });
  await open();
  await input.fill("One");
  await input.press("Shift+Enter");
  await page.keyboard.type("Two");
  await input.dispatchEvent("keydown", { key: "Enter", isComposing: true });
  await expect(input).toHaveValue("One\nTwo");
  await expect(button("Send")).toBeEnabled();
  await input.press("Enter");
  await expect(button("Use Claude Code")).toBeVisible();
  await expect(button("Send")).toBeDisabled();
  await input.press("Enter");
  await expect(input).toHaveValue("One\nTwo");
  expect(sends).toHaveLength(0);
  await button("Use Claude Code").press("Enter");
  await expect(messages).toContainText("All done.");
  expect(sends.map((s) => s.text)).toEqual(["One\nTwo"]);
  await expect(input).toBeFocused();
});

test("words typed for a form question stay while the question for the harness stands, and after a refusal", async ({
  page,
}) => {
  await page.clock.install();
  const { path, input, button, sends, programs } = await withForm(page);
  for (const id of ["claude", "codex"] as const)
    programs[id] = program("signed_in", { permission: null });
  await go(page, path.slice(1));
  await button("Ask chai: " + formQuestion).click();
  await input.fill("Keep it short.");
  await button("Send").click();
  await expect(button("Use Claude Code")).toBeVisible();
  await expect(input).not.toBeEditable();
  await input.press("End");
  await page.keyboard.type(" Or not.");
  await button("See what goes").click();
  await expect(input).not.toBeEditable();
  await button("Back").click();
  await expect(input).toHaveValue("Keep it short.");

  // Signed out meanwhile, the question goes and the field is free.
  const read = async (state: "signed_in" | "signed_out") => {
    programs.claude = program(state, { permission: null });
    await page.clock.fastForward(31_000);
    await comeBack(page);
  };
  await read("signed_out");
  await expect(button("Use Claude Code")).toHaveCount(0);
  const long = "ü".repeat(2001);
  await input.fill(long);
  await read("signed_in");
  const refused = page.waitForRequest("**" + path + "/chat/preview");
  await page.route("**" + path + "/chat/preview", (route) =>
    route.request().postDataJSON().text.length > 2000
      ? route.fulfill({
          status: 422,
          json: { error: { code: "validation", message: "Too long." } },
        })
      : route.fallback(),
  );
  await button("Use Claude Code").click();
  expect((await refused).postDataJSON().text).toBe(long);
  await expect(page.getByRole("alert")).toContainText(["Too long."]);
  await expect(input).toHaveValue(long);
  expect(sends).toHaveLength(0);
});

test("a new talk offers the program picked in Settings when both are ready", async ({
  page,
}) => {
  await showChecks(page, "nothing_waiting", { harness: "codex" });
  const { open, input, button, messages, path, programs } = await setup(page);
  programs.codex = program("signed_in", { permission: null });
  await open();
  await expect(
    page.getByText("Chai, with Codex", { exact: true }),
  ).toBeVisible();
  await input.fill(question);
  const preview = page.waitForRequest("**" + path + "/chat/preview");
  await button("Send").click();
  expect((await preview).postDataJSON().provider).toBe("codex");
  await expect(messages).toContainText("May chai use Codex?");
  await expect(messages).toContainText("your own AGENTS.md");
});

test("list numbers survive a continuation, a sub-list and a skipped number", async ({
  page,
}) => {
  const { open, talk, messages } = await setup(page);
  talk.messages = [
    message(1, question),
    message(
      2,
      "1. One\nMore about it\n2. Two\n- Detail\n3. Three\n4. Four\n7. Seven",
    ),
  ];
  await open();
  await expect(messages.locator("ol")).toHaveCount(4);
  expect(
    await messages
      .locator("ol")
      .evaluateAll((lists) =>
        lists.map((list) => (list as HTMLOListElement).start),
      ),
  ).toEqual([1, 2, 3, 7]);
  await expect(messages.locator("ol").nth(2).getByRole("listitem")).toHaveText([
    "Three",
    "Four",
  ]);
});

test("the desk still offers another tab if the chat script cannot load", async ({
  page,
}) => {
  const { path } = await setup(page);
  await go(page, path.slice(1));
  await page.route("**/assets/Chat-*.js", (route) => route.abort());
  await page.route("**/health", (route) => route.abort());
  await page.getByRole("tab", { name: "Chai", exact: true }).click();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Job ad" })).toBeVisible();
  await page.getByRole("tab", { name: "Job ad" }).click();
  await expect(page.getByRole("tab", { name: "Job ad" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});

test("the globe stays in the field and the talk remembers its setting", async ({
  page,
}) => {
  const { open, input, messages, button, sends } = await setup(page);
  await open();
  const globe = button("Search the web");
  await expect(globe).toHaveAttribute("aria-pressed", "true");
  await expect(
    messages.getByText("Leave out private details."),
  ).toBeInViewport();
  if (isPhone(page))
    expect((await messages.boundingBox())!.height).toBeGreaterThanOrEqual(
      0.78 * 844,
    );
  await input.fill("What do they build?\nWhich products?");
  const field = (await input.boundingBox())!;
  const icon = (await globe.boundingBox())!;
  expect(icon.width).toBeGreaterThanOrEqual(44);
  expect(icon.height).toBeGreaterThanOrEqual(44);
  expect(icon.x).toBeGreaterThanOrEqual(field.x);
  expect(icon.x + icon.width).toBeLessThanOrEqual(field.x + field.width);
  expect(icon.y + icon.height).toBeLessThanOrEqual(field.y + field.height);
  await button("See what goes").click();
  await expect(messages).toContainText("Search words can reach other sites");
  await messages.getByText("Show the search text").click();
  await expect(messages).toContainText("Public question only");
  await button("Turn search off").click();
  await expect(globe).toHaveAttribute("aria-pressed", "false");
  await expect(messages).toContainText("Search is off");
  expect(sends).toHaveLength(0);
  await page.reload();
  await open();
  await expect(input).toHaveValue("What do they build?\nWhich products?");
  await expect(globe).toHaveAttribute("aria-pressed", "false");
  await globe.press("Space");
  await expect(
    messages.getByText("Search is on", { exact: true }),
  ).toBeInViewport();
  await expect(input).toHaveValue("What do they build?\nWhich products?");
  await expect(globe).toHaveAttribute("aria-pressed", "true");
  await button("See what goes").click();
  await expect(messages).toContainText("Search is on.");
  expect(sends).toHaveLength(0);
});

test("reload shows the quiet search line and Stop still ends the same answer", async ({
  page,
}) => {
  const { open, path, talk, messages, button } = await setup(page);
  talk.messages = [
    message(1, question),
    { ...message(2, "", "writing"), search_state: "searching" },
  ];
  const end = Promise.withResolvers<void>();
  await page.route("**" + path + "/chat/message-2", async (r) => {
    await end.promise;
    await r.abort();
  });
  try {
    await open();
    await expect(messages).toContainText("Chai is searching the web");
    await expect(messages.locator("[data-waiting]")).toHaveCount(0);
    await page.reload();
    await open();
    await expect(messages).toContainText("Chai is searching the web");
    await button("Stop").click();
    await expect(messages).toContainText("Stopped.");
    await expect(messages).not.toContainText("Chai is searching");
  } finally {
    end.resolve();
  }
});

test("only reported pages are links and empty and failed searches leave the replies", async ({
  page,
}) => {
  const { open, talk, messages } = await setup(page);
  const url = "https://news.example.org/jobs?id=3";
  talk.messages = [
    message(1, question),
    {
      ...message(2, "News. https://example.net/fake"),
      search_state: "found",
      sources: [url, "https://example.net/another", "javascript:alert(1)"],
    },
    message(3, "More?"),
    { ...message(4, "From the ad."), search_state: "empty" },
    message(5, "And now?"),
    { ...message(6, "Still from the ad."), search_state: "failed" },
  ];
  await open();
  const links = messages.getByRole("link");
  await expect(links).toHaveCount(2);
  const link = links.first();
  await expect(links.last()).toHaveText("2 example.net");
  await expect(link).toHaveCSS("font-weight", "400");
  const firstLine = (await link.boundingBox())!;
  expect(
    (await links.last().boundingBox())!.y - firstLine.y,
  ).toBeLessThanOrEqual(firstLine.height + 2);
  await expect(link).toHaveText("1 news.example.org");
  await expect(link).toHaveAttribute("href", url);
  await expect(link).toHaveAttribute("rel", /noreferrer/);
  await expect(messages).toContainText("Nothing found");
  await expect(messages).toContainText("The search failed");
  await expect(messages).toContainText("Still from the ad.");
});

test("a busy search and a stopped reply keep the words already shown", async ({
  page,
}) => {
  const { open, talk, messages } = await setup(page);
  talk.messages = [
    message(1, question),
    { ...message(2, "From the ad."), search_state: "busy" },
    message(3, "More?"),
    {
      ...message(4, "Your experience fits.", "stopped"),
      code: "material_changed",
      message: "Stopped. What goes changed. Try again.",
    },
  ];
  await open();
  await expect(messages).toContainText("Web search was busy.");
  await expect(messages).not.toContainText(/search failed|Chai is searching/);
  await expect(messages).toContainText("Your experience fits.");
  await expect(messages).toContainText("What goes changed.");
});

test("the question for Antigravity names what starts with it now and allows that account", async ({
  page,
}) => {
  const { open, input, button, programs, messages, preview, sends } =
    await setup(page);
  programs.claude = program("not_installed");
  programs.codex = program("not_installed");
  programs.antigravity = antigravity({ permission: null });
  const account = {
    email: "reader@example.org",
    workspace_digest: "w".repeat(64),
    login_version: "b".repeat(64),
  };
  Object.assign(preview, { account, model: "gemini-helium-medium" });
  await open();
  await input.fill(question);
  programs.antigravity = antigravity({
    login_version: account.login_version,
    startup: { hooks: ["AfterTool"], servers: ["Notes"], plugins: [] },
    permission: null,
  });
  await button("Send").press("Enter");
  await expect(messages).toContainText(
    "Google may use it to improve its products, and people there may read it.",
  );
  await expect(messages).toContainText("hook “AfterTool”");
  await expect(messages).not.toContainText(/BeforeTool|Claude Code|Codex|wwww/);
  await fitsViewport(page);
  const yes = page.waitForRequest((r) => r.method() === "PATCH");
  await button("Use Antigravity").press("Enter");
  expect((await yes).postDataJSON()).toEqual({
    provider: "antigravity",
    allowed: true,
    account: account.email,
    login_version: account.login_version,
  });
  await expect
    .poll(() => sends[0])
    .toMatchObject({ account, provider: "antigravity", text: question });
});
