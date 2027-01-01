import { test, expect, type Page } from "./fixtures";
import {
  call,
  drawLate,
  findings,
  fitsViewport,
  go,
  isPhone,
  settled,
  themes,
  upload,
  useTheme,
} from "./session";

// Profile (#profile): the whole career, read. Its sheets are in
// profile.spec.ts, and the facts to check in profile-verify.spec.ts.

const SENIOR = "Senior data engineer";
const ENTRIES = /\/api\/v1\/career\/entries\?/;
const main = (page: Page) => page.locator("#content");
const entry = (page: Page, title: string) =>
  page.getByRole("article", { name: title, exact: true });

/** The first entry of the workspace with this title. */
async function entryByTitle(page: Page, title: string) {
  const { items } = await call(
    page,
    `/career/entries?summary=false&q=${encodeURIComponent(title)}`,
  );
  return items.find((item: { title: string }) => item.title === title);
}

/** Set everything that is on record about one entry, as the owner. */
const change = async (page: Page, title: string, body: object) => {
  const { id, version } = await entryByTitle(page, title);
  await call(page, `/career/entries/${id}`, "PATCH", {
    expected_version: version,
    ...body,
  });
  return id as string;
};

/** The entries cannot be read, until the returned function is called. */
async function refuseEntries(page: Page) {
  let refuse = true;
  await page.route(ENTRIES, (route) =>
    refuse ? route.fulfill({ status: 422, json: {} }) : route.fallback(),
  );
  return () => {
    refuse = false;
  };
}

/** Nothing is known about the person yet. */
async function emptyCv(page: Page) {
  await page.route(/\/api\/v1\/career\/(entries|highlights)\?/, (route) =>
    route.fulfill({ json: { items: [], total: 0 } }),
  );
  await page.route("**/api/v1/career/profile", async (route) => {
    const response = await route.fetch();
    const nobody = { name: "", headline: "", summary: "" };
    await route.fulfill({ json: { ...(await response.json()), ...nobody } });
  });
}

test("Profile reads as one career, with what is left to check", async ({
  page,
}) => {
  await page.goto("/");
  const { id } = await entryByTitle(page, SENIOR);
  await upload(page, "career", id, "reference.pdf", Buffer.from("%PDF-1.4\n"));
  await call(page, "/career/entries", "POST", {
    kind: "language",
    title: "español",
  });
  await go(page, "profile");
  await expect(
    page.getByRole("heading", { name: "Español", exact: true }),
  ).toBeVisible();
  expect((await entryByTitle(page, "español")).title).toBe("español");
  await expect(
    page.getByRole("heading", { level: 1, name: "Alex Morgan" }),
  ).toBeVisible();
  const senior = entry(page, SENIOR);
  await expect(senior.getByText("February 2022 to now")).toBeVisible();
  await expect(senior.getByText("Always in my CV").first()).toBeVisible();
  await expect(senior.getByText("Checked", { exact: true })).not.toHaveCount(0);
  await expect(senior.getByText("Not checked")).toHaveCount(1);
  await expect(
    senior.getByRole("link", { name: "reference.pdf" }),
  ).toHaveAttribute("href", /\/api\/v1\/files\/.+\/content$/);
  await expect(main(page).locator("input, textarea")).toHaveCount(0);
  // The skills of the whole career, once each.
  await expect(
    page
      .getByRole("region", { name: "Skills" })
      .getByText("Python", { exact: true }),
  ).toHaveCount(1);
  // A long part shows its first entries, then all.
  const last = page.getByRole("heading", { name: "Synthetic project 34" });
  await expect(last).toHaveCount(0);
  await page.getByRole("button", { name: "Show all 35" }).click();
  await expect(last).toBeVisible();

  await senior.getByRole("link", { name: /^Check 1 fact/ }).click();
  await expect(page).toHaveURL(new RegExp(`#profile/facts\\?entry=${id}$`));
});

for (const [part, button, title] of [
  ["EditMe", "Edit about me", "Edit about me"],
  ["EditEntry", `Edit ${SENIOR}`, "Edit work"],
  ["EditSkills", "Edit skills", "Edit skills"],
]) {
  test(`Profile loads ${part} only on request and retries it in place`, async ({
    page,
  }) => {
    const requested: string[] = [];
    page.on("request", (request) => {
      const match = request
        .url()
        .match(/\/assets\/(EditEntry|EditMe|EditSkills)-.*\.js$/);
      if (match) requested.push(match[1]);
    });
    await go(page, "profile");
    const open = main(page).getByRole("button", { name: button, exact: true });
    await expect(open).toBeVisible();
    expect(requested).toEqual([]);

    const script = `**/assets/${part}-*.js`;
    await page.route(script, (route) => route.abort());
    await open.press("Enter");
    const retry = page.getByRole("button", { name: "Try again" });
    await expect(retry).toBeVisible();
    expect(requested).toEqual([part]);
    await expect(entry(page, SENIOR)).toBeVisible();
    await page.unroute(script);
    await retry.click();
    await expect(page.getByRole("dialog", { name: title })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(open).toBeFocused();
  });
}

test("every Edit and Add opens what it names", async ({ page }) => {
  const cases = [
    ["Edit about me", "Edit about me"],
    [`Edit ${SENIOR}`, "Edit work"],
    ["Edit skills", "Edit skills"],
    ["Add work", "Add work"],
    ["Add education", "Add education"],
    ["Add a project", "Add a project"],
    ["Add something else", "Add something else"],
  ];
  for (const [button, opens] of cases) {
    await go(page, "profile");
    await page.getByRole("button", { name: button, exact: true }).click();
    const dialog = page.getByRole("dialog", { name: opens });
    await expect(dialog).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
  }
  for (const [link, address] of [
    ["Bring in a CV", "profile/import"],
    ["Start checking", "profile/facts"],
    ["How to write for me", "preferences/writing"],
    ["How my papers look", "templates"],
  ]) {
    await go(page, "profile");
    if (isPhone(page) && link.startsWith("How "))
      await main(page)
        .getByRole("button", { name: "More", exact: true })
        .click();
    await page.getByRole("link", { name: link }).click();
    await expect(page).toHaveURL(new RegExp(`#${address}$`));
  }
});

test("a part is reached from the list of parts, with the focus on it", async ({
  page,
}) => {
  await go(page, "profile");
  const open = main(page).getByRole("button", {
    name: isPhone(page) ? "More" : "Jump to a part",
    exact: true,
  });
  if (isPhone(page)) {
    await expect(
      page.getByRole("link", { name: "How to write for me" }),
    ).toBeHidden();
    await expect(open).toHaveAttribute("aria-expanded", "false");
    await open.press("Enter");
  } else await expect(open).toBeHidden();
  await page.getByRole("link", { name: "Skills" }).press("Enter");
  const skills = page.getByRole("heading", { name: "Skills", exact: true });
  await expect(skills).toBeFocused();
  await expect(skills).toBeInViewport();
  await expect(page).toHaveURL(/#profile$/);
  if (isPhone(page))
    await expect(open).toHaveAttribute("aria-expanded", "false");
});

test("an entry that is asked for first or hidden says so", async ({ page }) => {
  /** Say how the entry may be used, as the review of facts does. */
  const use = async (visibility: string) => {
    const { id, version } = await entryByTitle(page, SENIOR);
    await call(page, "/career/review", "PATCH", {
      items: [{ type: "entry", id, expected_version: version, visibility }],
    });
  };
  await page.goto("/");
  await use("ask");
  await go(page, "profile");
  const senior = entry(page, SENIOR);
  await expect(senior.getByText("Ask first")).toBeVisible();
  await use("hidden");
  await page.reload();
  await expect(senior.getByText("Hidden")).toBeVisible();
  // What is hidden never reaches a CV, so nothing of it is left to check.
  await expect(senior.getByRole("link", { name: /^Check/ })).toHaveCount(0);
});

test("Skills keeps one heading and shows where a skill was used across the profile", async ({
  page,
}) => {
  await page.goto("/");
  for (const [kind, title, skills] of [
    ["project", "Rail map", ["python", "Mapping"]],
    ["education", "Cartography", ["PYTHON", "Geography"]],
    ["skill", "Skills", ["Python", "SQL"]],
    ["skill", "Tools", Array.from({ length: 100 }, (_, i) => `Tool ${i + 1}`)],
  ])
    await call(page, "/career/entries", "POST", { kind, title, skills });
  await go(page, "profile");
  const part = page.getByRole("region", { name: "Skills", exact: true });
  await expect(
    part.getByRole("heading", { name: "Skills", exact: true }),
  ).toHaveCount(1);
  await expect(part.getByRole("heading", { name: "Tools" })).toBeVisible();
  await expect(part.getByText("Python", { exact: true })).toHaveCount(1);
  await expect(
    part.getByRole("heading", { name: /From my jobs, projects and studies/ }),
  ).toBeVisible();
  const boxes = await part.locator(".ch-word").evaluateAll((words) =>
    words.map((word) => {
      const style = getComputedStyle(word);
      return [style.height, style.fontWeight, style.borderWidth].join(" ");
    }),
  );
  expect(new Set(boxes).size).toBe(1);
  await expect(part.getByText("Tool 100", { exact: true })).toHaveCount(0);
  await part.getByRole("button", { name: "Show all 100 skills" }).click();
  await expect(part.getByText("Tool 100", { exact: true })).toBeVisible();
  await fitsViewport(page);
  const python = part.getByRole("button", { name: /Python/ });
  await python.press("Enter");
  const where = page.getByRole("dialog", { name: /Python/ });
  for (const name of [
    SENIOR,
    "Rail map",
    "Cartography",
    "Project",
    "Education",
  ])
    await expect(where).toContainText(name);
  await expect(where).not.toContainText("Tools");
  await page.keyboard.press("Escape");
  await expect(python).toBeFocused();
});

test("a list of skills keeps its words, lines, files and state in Skills", async ({
  page,
}) => {
  await page.goto("/");
  const { id } = await call(page, "/career/entries", "POST", {
    kind: "skill",
    title: "At the bedside",
    narrative: "Learned on three wards.",
    skills: ["Wound care"],
  });
  await call(page, "/career/highlights", "POST", {
    career_id: id,
    text: "Trained eight colleagues.",
  });
  await upload(page, "career", id, "course.pdf", Buffer.from("%PDF-1.4\n"));
  await go(page, "profile");
  const list = page
    .getByRole("region", { name: "Skills" })
    .getByRole("article", { name: "At the bedside" });
  await expect(list.getByText("Wound care", { exact: true })).toBeVisible();
  for (const words of ["Learned on three wards.", "Trained eight colleagues."])
    await expect(list.getByText(words)).toBeVisible();
  await expect(list.getByRole("link", { name: "course.pdf" })).toBeVisible();
  await list
    .getByRole("button", { name: "Edit the list At the bedside" })
    .click();
  const edit = page.getByRole("dialog", { name: "Edit this entry" });
  await expect(
    edit.getByRole("button", { name: "Delete this entry" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(edit).toHaveCount(0);
  const { version } = await entryByTitle(page, "At the bedside");
  await call(page, "/career/review", "PATCH", {
    items: [
      { type: "entry", id, expected_version: version, visibility: "hidden" },
    ],
  });
  await page.reload();
  await expect(list.getByText("Hidden", { exact: true })).toBeVisible();
});

test("with every fact checked nothing asks for attention", async ({ page }) => {
  await page.route(ENTRIES, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    for (const item of body.items) item.visibility = "hidden";
    return route.fulfill({ response, json: body });
  });
  await go(page, "profile");
  await expect(page.getByText("You have checked every fact.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Start checking" })).toHaveCount(
    0,
  );
});

/** Every page that reads the whole profile, and what it shows with `none` of it. */
const READERS = [
  { name: "Profile", hash: "profile", shows: SENIOR },
  { name: "Profile", hash: "profile", shows: "an old CV?", none: true },
  {
    name: "Is this true?",
    hash: "profile/facts",
    shows: "Fact 1 of",
  },
  {
    name: "Is this true?",
    hash: "profile/facts",
    shows: "There are no facts to check yet.",
    none: true,
  },
  {
    name: "Bring in an old CV",
    hash: "profile/import",
    shows: "A connected harness can read your CV.",
  },
];
for (const { name, hash, shows, none } of READERS)
  for (const late of [false, true])
    test(`${name}${none ? " of a new person" : ""}: a profile that cannot be read is there after Try again, and the page has the focus${late ? ", also when it is drawn late" : ""}`, async ({
      page,
    }) => {
      if (late) await drawLate(page);
      if (none) await emptyCv(page);
      const answer = await refuseEntries(page);
      await go(page, hash);
      const again = page.getByRole("button", { name: "Try again" });
      await expect(again).toBeVisible();
      answer();
      await again.press("Enter");
      await expect(main(page)).toContainText(shows);
      await expect(main(page)).toBeFocused();
    });

test("Profile: Try again leads to the page also when the press gives no focus", async ({
  page,
}) => {
  const answer = await refuseEntries(page);
  await go(page, "profile");
  await expect(
    page.getByText("Chai could not open your profile"),
  ).toBeVisible();
  answer();
  await page.getByRole("button", { name: "Try again" }).dispatchEvent("click");
  await expect(page.getByRole("heading", { name: SENIOR })).toBeVisible();
  await expect(main(page)).toBeFocused();
});

test("files that cannot be read do not take the profile away", async ({
  page,
}) => {
  let refuse = true;
  await page.route(/\/api\/v1\/files\?/, (route) =>
    refuse ? route.fulfill({ status: 422, json: {} }) : route.fallback(),
  );
  await go(page, "profile");
  await expect(page.getByRole("heading", { name: SENIOR })).toBeVisible();
  const alert = page.getByRole("alert").filter({ hasText: "Not all of your" });
  await expect(alert).toBeVisible();
  refuse = false;
  await alert.getByRole("button", { name: "Try again" }).click();
  await expect(alert).toHaveCount(0);
});

test("long names stay inside a narrow window, and axe is content", async ({
  page,
}) => {
  await page.goto("/");
  const name =
    "Donaudampfschifffahrtselektrizitätenhauptbetriebswerkbauunterbeamter";
  const { version } = await call(page, "/career/profile");
  await call(page, "/career/profile", "PATCH", {
    expected_version: version,
    name: `Maximiliane-Alexandra ${name}`,
    headline: name,
    email: `${name.toLowerCase().replace("ä", "a")}@example.org`,
    links: [{ label: "", url: `https://example.org/${name}` }],
  });
  await change(page, SENIOR, {
    title: name,
    organization: `${name} GmbH`,
    skills: [name],
  });
  for (const theme of themes()) {
    await useTheme(page, theme);
    await go(page, "profile");
    await page.reload();
    await settled(page);
    expect(await findings(page), theme).toEqual([]);
  }
  await page.setViewportSize({ width: 320, height: 640 });
  await fitsViewport(page);
});
