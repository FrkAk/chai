import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { test, expect, type Locator, type Page } from "./fixtures";
import { goTimed } from "./ads";
import { alarm, fromMenu, sheet, slip, told } from "./cv";
import {
  answersAgain,
  call,
  findings,
  fitsViewport,
  go,
  loseAnswerOf,
  oldLine,
  stopAnswering,
} from "./session";

// How my papers look (#templates): every look with a page made with it, and
// the code, the files and the limits of one (#templates/ID). Each test starts
// from the seeded workspace (fixtures.ts).
const ROOT = resolve(import.meta.dirname, "../..");
const LETTER = "Synthetic letter";
const LOOK = "Synthetic CV 05";
const PDF = {
  name: "sample.pdf",
  mimeType: "application/pdf",
  buffer: Buffer.from("%PDF-1.4\n% synthetic sample\n%%EOF"),
};

type Look = {
  id: string;
  name: string;
  kind: string;
  version: number;
  is_default: boolean;
  tex?: string;
  rules?: Record<string, unknown>;
};
const named = async (page: Page, name: string): Promise<Look> =>
  (await call(page, "/templates?summary=false&limit=200")).items.find(
    (look: Look) => look.name === name,
  );
const card = (page: Page, name: string) =>
  page.getByRole("article", { name, exact: true });
/** Choose something from the menu of a look. */
async function more(page: Page, name: string, item: string) {
  await fromMenu(page, `More for ${name}`, item);
}
/** Open the page of the code of a look. */
async function open(page: Page, name: string) {
  await page.goto("/");
  await go(page, `templates/${(await named(page, name)).id}`);
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
}
/** Choose files with this button. */
async function choose(
  page: Page,
  button: Locator,
  files: (typeof PDF)[] | typeof PDF,
) {
  const chooser = page.waitForEvent("filechooser");
  await button.click();
  await (await chooser).setFiles(files);
}
const code = (page: Page) => page.getByLabel(/^(cv|letter)\.tex$/);
const keep = (page: Page) => page.getByRole("button", { name: "Keep it" });

/** Whether the browser shows a PDF inside a page. */
const viewer = (page: Page, shows: boolean) =>
  page.addInitScript((shows) => {
    Object.defineProperty(navigator, "pdfViewerEnabled", { get: () => shows });
  }, shows);

test("a first look starts with an example, or with an own file", async ({
  page,
}) => {
  await page.goto("/");
  /** The looks as they are now: one that goes can change another. */
  const looks = async () => (await call(page, "/templates?limit=200")).items;
  for (let left = await looks(); left.length; left = await looks())
    await call(
      page,
      `/templates/${left[0].id}?expected_version=${left[0].version}`,
      "DELETE",
    );
  await go(page, "templates");
  await expect(
    page.getByText("There is no look for agents yet."),
  ).toBeVisible();
  await page.getByRole("button", { name: "Start with the example CV" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Example CV",
  );
  await expect(code(page)).toHaveValue(/^\\documentclass\[10pt,a4paper\]/);
  const cv = await named(page, "Example CV");
  expect(cv).toMatchObject({ kind: "cv", is_default: true });
  expect(cv.tex).toBe(readFileSync(resolve(ROOT, "examples/cv.tex"), "utf8"));

  const back = page.getByRole("link", { name: "Back to how my papers look" });
  const add = page.getByRole("button", { name: "Add a look" });
  await back.click();
  await add.click();
  await page
    .getByRole("menuitem", { name: "Start with the example letter" })
    .click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Example letter",
  );
  expect((await named(page, "Example letter")).kind).toBe("letter");
  await back.click();
  await add.click();
  await choose(
    page,
    page.getByRole("menuitem", { name: "Choose a .tex file" }),
    {
      name: "my-cover-letter.tex",
      mimeType: "text/x-tex",
      buffer: Buffer.from("\\documentclass{letter}\n"),
    },
  );
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "My cover letter",
  );
  expect((await named(page, "My cover letter")).kind).toBe("letter");
});

test("a look is used, renamed, copied, downloaded and deleted", async ({
  page,
}) => {
  await go(page, "templates");
  await card(page, LOOK)
    .getByRole("button", { name: `Use this one: ${LOOK}` })
    .click();
  await told(page, `Agents use ${LOOK} for every new CV now.`);
  await expect(card(page, LOOK)).toContainText("CV. Agents use this one.");
  expect((await named(page, LOOK)).is_default).toBe(true);

  await more(page, LOOK, "Rename");
  const rename = sheet(page, "Rename a look");
  await rename.getByLabel("Name").fill(" ");
  await rename.getByRole("button", { name: "Keep it" }).click();
  await expect(rename.getByRole("alert")).toHaveText("This cannot be empty.");
  await rename.getByLabel("Name").fill("My look");
  await rename.getByRole("button", { name: "Keep it" }).click();
  await expect(card(page, "My look")).toBeVisible();

  const download = page.waitForEvent("download");
  await more(page, "My look", "Download");
  expect((await download).suggestedFilename()).toBe("my-look.tex");

  await more(page, "My look", "Copy it");
  await told(page, "Copied it as My look copy.");
  expect((await named(page, "My look copy")).is_default).toBe(false);
  await slip(page, "Copied it")
    .getByRole("button", { name: "Open the copy" })
    .click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "My look copy",
  );
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  const ask = sheet(page, "Delete a look");
  await expect(ask).toContainText("Its code");
  await expect(ask).toContainText(
    "CVs and letters you already made keep their copy",
  );
  await ask.getByRole("button", { name: "Delete it" }).click();
  await told(page, "Deleted: My look copy.");
  await expect(page).toHaveURL(/#templates$/);
  expect(await named(page, "My look copy")).toBeUndefined();
});

test("after a lost answer a look is added and copied once", async ({
  page,
}) => {
  await go(page, "templates");
  const count = async (start: string) =>
    (await call(page, "/templates?limit=200")).items.filter(({ name }: Look) =>
      name.startsWith(start),
    ).length;
  const add = async () => {
    await page.getByRole("button", { name: "Add a look" }).click();
    await page
      .getByRole("menuitem", { name: "Start with the example letter" })
      .click();
  };
  const refused = page.locator(".ch-slip").last();
  const before = await count("Example letter");
  await loseAnswerOf(page, "**/api/v1/templates");
  await add();
  await expect(refused).toContainText("could not confirm");
  await add();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Example letter",
  );
  expect(await count("Example letter")).toBe(before + 1);

  await go(page, "templates");
  const copies = await count(LOOK);
  await loseAnswerOf(page, "**/api/v1/templates");
  await more(page, LOOK, "Copy it");
  await expect(refused).toContainText("could not confirm");
  await more(page, LOOK, "Copy it");
  await told(page, "Copied it as");
  expect(await count(LOOK)).toBe(copies + 1);
});

test("a PDF is the page people see of a look, small and large", async ({
  page,
}) => {
  await viewer(page, true);
  await go(page, "templates");
  const letter = card(page, LETTER);
  await expect(letter).toContainText("There is no page to show yet.");
  await choose(page, letter.getByRole("button", { name: "Add a PDF" }), PDF);
  await told(page, "Added sample.pdf.");
  await expect(
    letter.locator(`iframe[title="A page of ${LETTER}"]`),
  ).toBeVisible();
  await letter.getByRole("button", { name: `See ${LETTER} large` }).click();
  const large = sheet(page, LETTER);
  await expect(large.locator("iframe")).toBeVisible();
  await expect(
    large.getByRole("link", { name: "Open it in a new tab" }),
  ).toHaveAttribute("href", /\/api\/v1\/files\/.+\/content\?inline=true$/);
});

test("a PDF added while the files are still being read shows at once", async ({
  page,
}) => {
  await viewer(page, true);
  await page.goto("/");
  const { id } = await named(page, LETTER);
  let answer = () => {};
  const late = new Promise<void>((resolve) => (answer = resolve));
  await page.route(
    ({ pathname, searchParams }) =>
      pathname === "/api/v1/files" && searchParams.get("owner_id") === id,
    async (route) => {
      const before = await route.fetch();
      await late;
      // The page has given this read up, so it may take no answer.
      await route.fulfill({ response: before }).catch(() => undefined);
    },
    { times: 1 },
  );
  await go(page, "templates");
  const letter = card(page, LETTER);
  await choose(page, letter.getByRole("button", { name: "Add a PDF" }), PDF);
  await told(page, "Added sample.pdf.");
  answer();
  await expect(
    letter.locator(`iframe[title="A page of ${LETTER}"]`),
  ).toBeVisible();
});

test("a browser that shows no PDF in a page opens it on its own", async ({
  page,
}) => {
  await viewer(page, false);
  await go(page, "templates");
  const letter = card(page, LETTER);
  await choose(page, letter.getByRole("button", { name: "Add a PDF" }), PDF);
  await expect(letter).toContainText("cannot show the page here");
  const [address] = await Promise.all([
    page.context().waitForEvent("request", {
      predicate: (request) => request.url().includes("/content?inline=true"),
    }),
    letter.getByRole("button", { name: `See ${LETTER} large` }).click(),
  ]);
  expect(address.isNavigationRequest()).toBe(true);
  await expect(page.locator("iframe")).toHaveCount(0);
});

test("the code and the limits are kept together; other settings stay", async ({
  page,
}) => {
  await page.goto("/");
  const { id, version } = await named(page, LOOK);
  await call(page, `/templates/${id}`, "PATCH", {
    expected_version: version,
    rules: { engine: "lualatex" },
  });
  await open(page, LOOK);
  await expect(page.getByText("Everything is kept")).toBeVisible();
  await expect(page.getByPlaceholder("No limit")).toHaveCount(3);
  await expect(
    page.locator(".ch-row").filter({ hasText: "Engine" }),
  ).toContainText("lualatex");
  await expect(
    page.getByText("You can’t change these settings here."),
  ).toBeVisible();
  const before = await code(page).inputValue();
  await code(page).fill("% thrown away");
  await page.getByRole("button", { name: "Throw it away" }).click();
  await expect(code(page)).toHaveValue(before);
  await slip(page, "Threw away 1 change.")
    .getByRole("button", { name: "Undo" })
    .click();
  await expect(code(page)).toHaveValue("% thrown away");

  await code(page).fill("\\documentclass{article}\n% v2");
  await page.getByLabel("Pages").fill("21");
  await page.getByLabel("Characters per line").fill("180");
  await expect(page.getByText("3 changes not kept yet")).toBeVisible();
  await keep(page).click();
  await expect(alarm(page)).toContainText(
    "Write a whole number from 1 to 20, or nothing.",
  );
  await expect(page.getByLabel("Pages")).toBeFocused();
  await page.getByLabel("Pages").fill("2");
  await page.getByLabel("Pages").press("ControlOrMeta+Enter");
  await told(page, "Kept your changes.");
  await expect(page.getByText("Everything is kept")).toBeVisible();
  expect(await named(page, LOOK)).toMatchObject({
    tex: "\\documentclass{article}\n% v2",
    rules: { engine: "lualatex", max_pages: 2, max_bullet_chars: 180 },
  });
});

test("a draft of the code waits, also under a change from elsewhere", async ({
  page,
}) => {
  await open(page, LOOK);
  await code(page).fill("% mine");
  await page.reload();
  await expect(code(page)).toHaveValue("% mine");
  /** Another window changes the look. */
  const change = async (body: object) => {
    const { id, version } = await named(page, LOOK);
    await call(page, `/templates/${id}`, "PATCH", {
      expected_version: version,
      ...body,
    });
  };
  await change({ rules: { max_pages: 3 } });
  await keep(page).click();
  await told(page, "Kept your changes.");
  expect(await named(page, LOOK)).toMatchObject({
    tex: "% mine",
    rules: { max_pages: 3 },
  });

  await code(page).fill("% mine again");
  await change({ tex: "% theirs" });
  await keep(page).click();
  const both = sheet(page, "Changed somewhere else");
  await expect(both).toContainText("% mine again");
  await expect(both).toContainText("% theirs");
  await both.getByRole("button", { name: "Take the other one" }).click();
  await expect(code(page)).toHaveValue("% theirs");
  await expect(page.getByText("Everything is kept")).toBeVisible();
});

test("files are added, changed and removed", async ({ page }) => {
  await open(page, LOOK);
  const files = page.getByRole("region", { name: "Files" });
  await choose(page, files.getByRole("button", { name: "Add a file" }), [
    {
      name: "resume.cls",
      mimeType: "text/plain",
      buffer: Buffer.from("% synthetic class"),
    },
    PDF,
  ]);
  await told(page, "Added 2 files.");
  await expect(files).toContainText("The picture people see");
  // Another PDF takes the place of the one people see.
  await choose(page, files.getByRole("button", { name: "Change sample.pdf" }), {
    ...PDF,
    name: "newer.pdf",
  });
  await expect(files.getByRole("link", { name: "newer.pdf" })).toBeVisible();
  await expect(files.getByRole("link", { name: "sample.pdf" })).toHaveCount(0);
  await files.getByRole("button", { name: "Remove resume.cls" }).click();
  const ask = sheet(page, "Remove a file");
  await expect(ask).toContainText("Delete resume.cls?");
  await ask.getByRole("button", { name: "Delete it" }).click();
  await expect(files.getByRole("link")).toHaveCount(1);
});

test("when chai stops, the looks say from when they are", async ({ page }) => {
  await goTimed(page, "templates");
  await expect(card(page, LOOK)).toBeVisible();
  await expect(oldLine(page)).toHaveCount(0);
  await stopAnswering(page);
  await expect(oldLine(page)).toBeVisible();
  await expect(card(page, LOOK)).toBeVisible();
  await answersAgain(page);
});

test("an older address opens the look it names", async ({ page }) => {
  await page.goto("/");
  const { id } = await named(page, LOOK);
  await page.goto(`/#templates?template=${id}&tab=source`);
  await expect(page).toHaveURL(new RegExp(`#templates/${id}$`));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(LOOK);
  await page.goto("/#templates?tab=limits");
  await expect(page).toHaveURL(/#templates\/[^?]+$/);
  await page.goto("/#templates/unknown");
  await expect(page.getByText("This look is gone")).toBeVisible();
});

test("both pages pass axe and fit a narrow window", async ({ page }) => {
  await go(page, "templates");
  await expect(card(page, LETTER)).toBeVisible();
  expect(await findings(page)).toEqual([]);
  await page.setViewportSize({ width: 320, height: 640 });
  await fitsViewport(page);
  await open(page, LETTER);
  // What a program wrote about the look is read here.
  await expect(page.getByText("Three short paragraphs.")).toBeVisible();
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
});
