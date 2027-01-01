import {
  unique,
  ads,
  ad,
  titleOf,
  slip,
  sayWhy,
  groups,
  group,
  sign,
  triageOf,
  keptAt,
  job,
  jobs,
  rule,
  search,
  goTimed,
  decisionsOf,
  loseAnswer,
  hold,
} from "./ads";
import { test, expect, type Locator, type Page } from "./fixtures";
import { CHECKING, showChecks } from "./matching";
import {
  answerAt,
  call,
  findings,
  fitsViewport,
  go,
  isPhone,
  judge,
  judgedJobs,
  outdate,
  settled,
  themes,
  useTheme,
  poll,
} from "./session";

// Jobs: the new ads as a page. A decision moves on to the next ad and has
// its Undo, the keys do it all, a group holds its own ads, and nothing is
// claimed that chai did not confirm. Each test starts from the seeded
// workspace (fixtures.ts).
test.beforeEach(async ({ page }) => {
  await go(page, "today");
});

/** The button of an order of the new jobs. */
const order = (page: Page, name: string) =>
  page
    .getByRole("group", { name: "Sort by" })
    .getByRole("button", { name, exact: true });

test("by the day found a new job stands first, and the choice stays", async ({
  page,
}) => {
  const tag = unique("Order");
  const posted = { metadata: { date_posted: "2026-01-02" } };
  const maybe = await job(page, `${tag} maybe`);
  const fits = await job(page, `${tag} fits`);
  await rule(page, [fits.id], "fits");
  const old = await job(page, `${tag} old`, posted);
  await rule(page, [maybe.id, old.id], "maybe");
  await goTimed(page, search(tag));
  const titles = ads(page).getByRole("heading");
  await expect(order(page, "Best match")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(titles).toHaveText([fits.title, old.title, maybe.title]);
  await expect(ad(page, old.title)).not.toContainText("Found today");
  await fitsViewport(page);

  await order(page, "Date found").click();
  await expect(titles).toHaveText([old.title, fits.title, maybe.title]);
  // The day that orders the list, before the day of the ad.
  await expect(ad(page, old.title)).toContainText("Found today. Posted on");
  const fresh = await job(page, `${tag} fresh`, posted);
  await rule(page, [fresh.id], "maybe");
  await poll(page);
  await page.getByRole("button", { name: "Show them" }).click();
  const found = [fresh, old, fits, maybe].map(({ title }) => title);
  await expect(titles).toHaveText(found);

  // One job after the other, another group and a new load keep the choice.
  await titleOf(page, fresh.title).click();
  await expect(page).toHaveURL(/sort=found/);
  await page.keyboard.press("j");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(old.title);
  await page.reload();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(old.title);
  await page.goBack();
  await expect(titles).toHaveText(found);
  await group(page, "Hidden").click();
  await expect(order(page, "Date found")).toHaveCount(0);
  await group(page, "All new").click();
  await expect(order(page, "Date found")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(titles).toHaveText(found);
  // An order that is gone opens the best match.
  await go(page, `${search(tag)}&sort=company`);
  await expect(titles).toHaveText([
    fits.title,
    fresh.title,
    old.title,
    maybe.title,
  ]);
});

test("the page stays still while jobs arrive, and Show them brings them in", async ({
  page,
}) => {
  test.skip(isPhone(page), "The keyboard flow is the desktop's.");
  const tag = unique("Still");
  const made = await jobs(page, tag, 3);
  await goTimed(page, search(tag));
  await expect(ads(page)).toHaveCount(3);
  const arrived = [
    await job(page, `${tag} arrival 1`),
    await job(page, `${tag} arrival 2`),
  ];
  await poll(page);
  const bar = page.getByRole("status").filter({ hasText: "came in" });
  await expect(bar).toContainText("2 new jobs came in while you were reading.");
  await expect(ads(page)).toHaveCount(3);
  await expect(ads(page).first()).toContainText(made[0].title);
  // d puts aside the ad on the screen, never one that arrived.
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${made[0].title}.`);
  await expect.poll(() => triageOf(page, made[0].id)).toBe("dismissed");
  for (const item of arrived) expect(await triageOf(page, item.id)).toBe("new");
  await expect(titleOf(page, made[1].title)).toBeFocused();
  await bar.getByRole("button", { name: "Show them" }).click();
  await expect(bar).toHaveCount(0);
  await expect(ads(page)).toHaveCount(4);
  await expect(ads(page).first()).toContainText(`${tag} arrival 2`);
  // The keys are still with the ad that was read.
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${made[1].title}.`);
});

test("twenty ads are decided by keyboard in at most 25 keys, each with its next ad and Undo", async ({
  page,
}) => {
  test.skip(isPhone(page), "The keyboard flow is the desktop's.");
  const tag = unique("Keys");
  const made = await jobs(page, tag, 20);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(20);
  let keys = 0;
  const press = async (key: string) => {
    keys += 1;
    await page.keyboard.press(key);
  };
  await press("j");
  const decided = new Map<string, string>();
  for (const [index, { title }] of made.entries()) {
    await expect(titleOf(page, title)).toBeFocused();
    await press(index % 2 ? "d" : "s");
    decided.set(title, index % 2 ? "dismissed" : "shortlisted");
    if (index === 3) {
      await expect(slip(page)).toContainText(`Put aside ${title}.`);
      await press("z");
      await expect(titleOf(page, title)).toBeFocused();
      await press("d");
    }
    await expect(titleOf(page, title)).toHaveCount(0);
  }
  await expect(sign(page, "No ad matches")).toBeVisible();
  expect(keys).toBeLessThanOrEqual(25);
  for (const item of made)
    await expect
      .poll(() => triageOf(page, item.id))
      .toBe(decided.get(item.title));
  // To circle a job starts its application.
  const circled = await call(page, `/jobs/${made[0].id}`);
  expect(circled.application).not.toBeNull();
});

test("a decision by hand: circle, put aside with a reason in the slip, and Undo", async ({
  page,
}) => {
  const tag = unique("By hand");
  const made = await jobs(page, tag, 3);
  await go(page, search(tag));
  await ad(page, made[0].title)
    .getByRole("button", { name: "Circle it" })
    .click();
  await expect(slip(page)).toContainText(`Circled ${made[0].title}.`);
  await expect.poll(() => triageOf(page, made[0].id)).toBe("shortlisted");
  const aside = (title: string) =>
    ad(page, title).getByRole("button", { name: "Put aside" }).click();
  await aside(made[1].title);
  await expect(slip(page)).toContainText(`Put aside ${made[1].title}.`);
  // The line for the reason comes when it is asked for, ready to type in.
  const why = slip(page).getByLabel("Why?");
  await expect(why).toHaveCount(0);
  await sayWhy(page);
  await expect(why).toBeFocused();
  await why.fill("Too far from home.");
  await page.keyboard.press("Enter");
  await expect(slip(page)).toContainText("Your reason is saved.");
  const { dismissal } = await call(page, `/jobs/${made[1].id}`);
  expect(dismissal).toMatchObject({
    reason: "Too far from home.",
    by: "owner",
  });
  // The last ad: the list is empty, and Undo brings it back.
  await aside(made[2].title);
  await expect(sign(page, "No ad matches")).toBeVisible();
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(slip(page)).toContainText(`${made[2].title} is new again.`);
  await expect(ads(page)).toHaveCount(1);
  expect(await triageOf(page, made[2].id)).toBe("new");
});

test("a reason that was typed waits until it is saved", async ({ page }) => {
  const tag = unique("Reason waits");
  const made = await jobs(page, tag, 2);
  await page.clock.install();
  await go(page, search(tag));
  const why = slip(page).getByLabel("Why?");
  const button = (name: string) => slip(page).getByRole("button", { name });
  const aside = () =>
    ad(page, made[0].title).getByRole("button", { name: "Put aside" }).click();
  await aside();
  await sayWhy(page);
  await why.fill("Too far");
  // A slip nobody works in goes by itself, but not with words in it.
  await page.getByRole("heading", { name: "Jobs", exact: true }).click();
  await page.mouse.move(0, 0);
  await page.clock.runFor(10_000);
  await expect(why).toHaveValue("Too far");
  await button("Close").click();
  await expect(slip(page)).toContainText("Your draft stays in this browser.");
  await button("Go on writing").click();
  await expect(why).toBeFocused();
  await why.fill("Too far from");
  await why.press("Escape");
  await expect(why).toHaveCount(0);
  // It belongs to this job, also after its decision was taken back.
  await button("Go on writing").click();
  await button("Undo").click();
  await expect(slip(page)).toContainText(`${made[0].title} is new again.`);
  await ad(page, made[1].title)
    .getByRole("button", { name: "Put aside" })
    .click();
  await expect(slip(page)).toContainText(made[1].title);
  await sayWhy(page);
  await expect(why).toHaveValue("");
  await button("Close").click();
  await expect(slip(page)).toHaveCount(0);
  await aside();
  await expect(slip(page)).toContainText(made[0].title);
  await expect(why).toHaveValue("Too far from");
  await why.fill("Too far from home.");

  // A refused save keeps the words.
  const decisions = "**/api/v1/jobs/bulk";
  await page.route(decisions, (route) => route.abort());
  await button("Save").click();
  await expect(slip(page)).toContainText("whether your reason was saved");
  await page.unroute(decisions);
  await button("Go on writing").click();
  await expect(why).toHaveValue("Too far from home.");
  // Nobody knows what an Undo would take back now.
  await expect(button("Undo")).toHaveCount(0);
  await why.fill("  Too far from home.  ");
  await button("Save").click();
  await expect(slip(page)).toContainText("Your reason is saved.");
  const { dismissal } = await call(page, `/jobs/${made[0].id}`);
  expect(dismissal).toMatchObject({ reason: "Too far from home." });
  expect(
    await page.evaluate(() =>
      Object.keys(localStorage).filter((key) => key.includes("reason")),
    ),
  ).toEqual([]);
});

test("a reload before the reason reaches chai keeps the draft", async ({
  page,
}) => {
  const tag = unique("Reload");
  const [made] = await jobs(page, tag, 1);
  await go(page, search(tag));
  await ad(page, made.title).getByRole("button", { name: "Put aside" }).click();
  await sayWhy(page);
  const why = slip(page).getByLabel("Why?");
  await why.fill("Not in Munich");
  const bulk = "**/api/v1/jobs/bulk";
  const { held, release } = hold();
  await page.route(bulk, async (route) => {
    await held;
    await route.abort();
  });
  const sent = page.waitForRequest(bulk);
  await why.press("Enter");
  await sent;
  await page.reload();
  release();
  const draft = await page.evaluate(
    (id) => localStorage.getItem(`chai-draft:job-reason:${id}`),
    made.id,
  );
  expect(draft).toBe(JSON.stringify("Not in Munich"));
  expect((await call(page, `/jobs/${made.id}`)).dismissal.reason).toBeFalsy();
});

test("words typed after reopening a reason survive the earlier answer", async ({
  page,
}) => {
  const tag = unique("Later words");
  const [made] = await jobs(page, tag, 1);
  await go(page, search(tag));
  await ad(page, made.title).getByRole("button", { name: "Put aside" }).click();
  await sayWhy(page);
  const why = slip(page).getByLabel("Why?");
  await why.fill("Too far");
  const { held, release } = hold();
  await page.route(
    "**/api/v1/jobs/bulk",
    async (route) => {
      await held;
      await route.continue();
    },
    { times: 1 },
  );
  await why.press("Enter");
  await why.press("Escape");
  await slip(page).getByRole("button", { name: "Go on writing" }).click();
  await why.fill("Too far from home");
  release();
  await settled(page);
  expect((await call(page, `/jobs/${made.id}`)).dismissal.reason).toBe(
    "Too far",
  );
  await expect(why).toHaveValue("Too far from home");
  await why.press("Escape");
  await slip(page).getByRole("button", { name: "Go on writing" }).click();
  await expect(why).toHaveValue("Too far from home");
});

test("a refused retry cannot settle whether a reason was saved", async ({
  page,
}) => {
  const tag = unique("Lost reason");
  const made = await jobs(page, tag, 2);
  await go(page, search(tag));
  await titleOf(page, made[0].title).focus();
  await page.keyboard.press("x");
  await ad(page, made[1].title).getByRole("checkbox").check();
  await page
    .getByRole("group", { name: "With what is picked" })
    .getByRole("button", { name: "Put aside", exact: true })
    .click();
  await sayWhy(page);
  const why = slip(page).getByLabel("Why?");
  await why.fill("Not in Munich");
  await loseAnswer(page);
  for (let attempt = 0; attempt < 2; attempt++) {
    await slip(page).getByRole("button", { name: "Save" }).click();
    await expect(slip(page)).toContainText("whether your reason was saved");
    await slip(page).getByRole("button", { name: "Go on writing" }).click();
    await expect(why).toHaveValue("Not in Munich");
  }
  for (const job of made) {
    const { dismissal } = await call(page, `/jobs/${job.id}`);
    expect(dismissal.reason).toBe("Not in Munich");
  }
});

test("a reason saved for one job is retried only for the other", async ({
  page,
}) => {
  const tag = unique("Partial");
  const [first, second] = await jobs(page, tag, 2);
  await go(page, search(tag));
  await titleOf(page, first.title).focus();
  await page.keyboard.press("x");
  await ad(page, second.title).getByRole("checkbox").check();
  await page
    .getByRole("group", { name: "With what is picked" })
    .getByRole("button", { name: "Put aside", exact: true })
    .click();
  await sayWhy(page);
  const why = slip(page).getByLabel("Why?");
  await why.fill("Too far");
  const { version } = await call(page, `/jobs/${second.id}`);
  await call(page, "/jobs/bulk", "POST", {
    action: "new",
    items: [{ id: second.id, expected_version: version }],
  });
  const save = slip(page).getByRole("button", { name: "Save" });
  await save.click();
  await expect(slip(page)).toContainText(
    "Your reason was saved for 1 job. Try again for 1 job.",
  );
  expect((await call(page, `/jobs/${first.id}`)).dismissal.reason).toBe(
    "Too far",
  );
  expect(await triageOf(page, second.id)).toBe("new");
  await slip(page).getByRole("button", { name: "Go on writing" }).click();
  await expect(why).toHaveValue("Too far");
  await expect(slip(page)).toContainText("Reason for 1 job.");
  const retries: string[] = [];
  await page.route("**/api/v1/jobs/bulk", (route) => {
    for (const item of route.request().postDataJSON().items)
      retries.push(item.id);
    return route.continue();
  });
  await save.click();
  await expect(slip(page)).toContainText("Your reason was not saved.");
  expect(retries).toEqual([second.id]);
});

test("the slip of a circled job leads to its own desk, not to the last one", async ({
  page,
}) => {
  const tag = unique("Its desk");
  const [made, other] = await jobs(page, tag, 2);
  const [earlier] = (
    await call(page, "/applications/batch", "POST", {
      items: [{ job_id: other.id }],
    })
  ).items;
  await go(page, `applications/${earlier.id}`);
  await expect(page.getByRole("main")).toContainText(other.title);
  await go(page, search(tag));
  await ad(page, made.title).getByRole("button", { name: "Circle it" }).click();
  await slip(page).getByRole("button", { name: "Open its desk" }).click();
  const { application } = await call(page, `/jobs/${made.id}`);
  await expect(page).toHaveURL(new RegExp(`#applications/${application.id}$`));
  await expect(page.getByRole("main")).toContainText(made.title);
  await expect(slip(page)).toHaveCount(0);
});

test("two quick presses put aside one ad, not the next one too", async ({
  page,
}) => {
  const tag = unique("Twice");
  const [first, second] = await jobs(page, tag, 2);
  await go(page, search(tag));
  await ad(page, first.title)
    .getByRole("button", { name: "Put aside" })
    .dblclick();
  await expect(slip(page)).toContainText("Put aside");
  await settled(page);
  const states = [
    await triageOf(page, first.id),
    await triageOf(page, second.id),
  ];
  expect(states).toEqual(["dismissed", "new"]);
});

test("a decision answered late never replaces the slip of the next one", async ({
  page,
}) => {
  test.skip(isPhone(page), "The keyboard flow is the desktop's.");
  const tag = unique("Late");
  const [first, second] = await jobs(page, tag, 2);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/v1/jobs/bulk", async (route) => {
    if (route.request().postDataJSON()?.action === "shortlisted") await held;
    await route.continue();
  });
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(2);
  await page.keyboard.press("s");
  await expect(ads(page)).toHaveCount(1);
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${second.title}.`);
  release();
  await settled(page);
  await expect.poll(() => triageOf(page, first.id)).toBe("shortlisted");
  await expect(slip(page)).toContainText(`Put aside ${second.title}.`);
});

test("a refused decision brings the ad back and says so", async ({ page }) => {
  const tag = unique("Refused");
  const [made] = await jobs(page, tag, 2);
  await page.route("**/api/v1/jobs/bulk", (route) =>
    route.fulfill({ status: 403, json: { error: { code: "forbidden" } } }),
  );
  await go(page, search(tag));
  await ad(page, made.title).getByRole("button", { name: "Circle it" }).click();
  await expect(slip(page)).toContainText(
    `${made.title} was not circled. Try again.`,
  );
  await expect(ads(page)).toHaveCount(2);
  await expect(slip(page).getByRole("button", { name: "Undo" })).toHaveCount(0);
});

test("after a decision without an answer nothing is claimed, and z leaves the one before alone", async ({
  page,
}) => {
  test.skip(isPhone(page), "The keyboard flow is the desktop's.");
  const tag = unique("Unknown");
  const [first, second] = await jobs(page, tag, 3);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(3);
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${first.title}.`);
  await loseAnswer(page);
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(
    `Chai did not answer. Check the list to see whether ${second.title} was put aside.`,
  );
  await settled(page);
  const sent = decisionsOf(page);
  await page.keyboard.press("z");
  await settled(page);
  expect(sent).toEqual([]);
  expect(await triageOf(page, first.id)).toBe("dismissed");
});

test("offline no decision is taken, and none is sent on reconnect", async ({
  page,
  context,
}) => {
  const tag = unique("Offline");
  const [made] = await jobs(page, tag, 2);
  // On its own computer chai is always there.
  await answerAt(page, "http://chai.example.test");
  await page.goto(`http://chai.example.test/#${search(tag)}`);
  await expect(ads(page)).toHaveCount(2);
  const sent = decisionsOf(page);
  await context.setOffline(true);
  const circle = ad(page, made.title).getByRole("button", {
    name: "Circle it",
  });
  await expect(circle).toBeDisabled();
  // A key does no more than the button.
  await titleOf(page, made.title).focus();
  await page.keyboard.press("s");
  await expect(slip(page)).toContainText(
    "You are offline. Nothing was changed.",
  );
  await expect(ads(page)).toHaveCount(2);
  await context.setOffline(false);
  await settled(page);
  expect(sent).toEqual([]);
  expect(await triageOf(page, made.id)).toBe("new");
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("a first search acts on its own first ad: d never reaches the last one", async ({
  page,
}) => {
  test.skip(isPhone(page), "The keyboard flow is the desktop's.");
  const tag = unique("Trees");
  const birch = await job(page, `Birch ${tag}`);
  const alder = await job(page, `Alder ${tag}`);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(2);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/v1\/jobs\?.*Birch/, async (route) => {
    await held;
    await route.continue();
  });
  await page.keyboard.press("/");
  const field = page.getByRole("searchbox", { name: "Search the ads" });
  await expect(field).toBeFocused();
  await field.fill(birch.title);
  await expect(page).toHaveURL(/Birch/);
  await field.press("Escape");
  await page.keyboard.press("d");
  release();
  await expect(ads(page)).toHaveCount(1);
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${birch.title}.`);
  await expect.poll(() => triageOf(page, birch.id)).toBe("dismissed");
  expect(await triageOf(page, alder.id)).toBe("new");
});

test("without a verdict the new jobs are one list, with a line about checking", async ({
  page,
}) => {
  const { total } = await call(page, "/jobs?triage=new&limit=1");
  await go(page, "jobs?verdict=hidden");
  await expect(ads(page)).toHaveCount(total);
  await expect(groups(page)).toHaveCount(0);
  await expect(page.getByText("Chai can check new jobs")).toBeVisible();
  await page.getByRole("link", { name: "See how" }).click();
  await expect(page).toHaveURL(/#settings/);
});

/** Name the job titles the person looks for. */
async function nameTitles(page: Page, titles: string) {
  const { sections } = await call(page, "/preferences");
  await call(page, "/preferences/looking_for", "PUT", {
    expected_version: sections.find(
      (item: { section: string }) => item.section === "looking_for",
    ).version,
    items: [{ text: `Roles: ${titles}` }],
  });
}

/** More jobs than one page holds, in the order the list shows them. */
async function manyJobs(page: Page, tag: string, count = 110) {
  await Promise.all(
    Array.from({ length: count }, (_, index) => job(page, `${tag} ${index}`)),
  );
  const { items } = await call(
    page,
    `/jobs?triage=new&sort=found&limit=${count}&q=${encodeURIComponent(tag)}`,
  );
  return items as { id: string; title: string; version: number }[];
}

test("ads with a title like the person's stand first once the titles are named", async ({
  page,
}) => {
  const tag = unique("Titles");
  await job(page, `Lighthouse keeper ${tag}`);
  await job(page, `Baker ${tag}`);
  await go(page, "jobs");
  const main = page.getByRole("main");
  await expect(ads(page).first()).toContainText(`Baker ${tag}`);
  const total = await ads(page).count();
  await expect(main).toContainText(`${total} jobs, last found first`);
  await expect(main).toContainText(
    "Name your job titles, and ads like them stand first.",
  );
  await page.getByRole("link", { name: "Name them" }).click();
  await page.getByLabel("In your own words").fill("Lighthouse keeper");
  await page.getByRole("button", { name: "Go on" }).click();
  await expect(page).toHaveURL(/ask=place/);

  // Street and Jobs begin with the same ad.
  await go(page, "today");
  await expect(page.locator(".paper-jobs > *").first()).toContainText(
    `Lighthouse keeper ${tag}`,
  );
  await go(page, "jobs");
  await expect(ads(page).first()).toContainText(`Lighthouse keeper ${tag}`);
  await expect(ads(page)).toHaveCount(total);
  await expect(main).toContainText(`${total} jobs, your job titles first`);
  const line = page.getByText(
    `1 of ${total} has a title like yours. It stands first.`,
  );
  await expect(line).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Change your job titles" }),
  ).toHaveAttribute("href", "#setup?step=about&ask=work");

  // In another order it would not be true.
  await order(page, "Date found").click();
  await expect(line).toHaveCount(0);
  await expect(ads(page).first()).toContainText(`Baker ${tag}`);
});

test("the first verdict leaves the ads as they are read until a new load", async ({
  page,
}) => {
  const tag = unique("Same order");
  const keeper = await job(page, `Lighthouse keeper ${tag}`);
  const baker = await job(page, `Baker ${tag}`);
  const driver = await job(page, `Bus driver ${tag}`);
  const order = [keeper, driver, baker].map(({ title }) => title);
  const inOrder = (titles: string[]) =>
    expect(ads(page).getByRole("heading")).toHaveText(titles);
  await nameTitles(page, "Lighthouse keeper");
  await goTimed(page, search(tag));
  await inOrder(order);
  await rule(page, [baker.id], "maybe");
  await nameTitles(page, "Lighthouse keeper");
  await poll(page);
  await expect(group(page, "All new")).toHaveAttribute("aria-selected", "true");
  await inOrder(order);
  await expect(page.getByText("a title like yours")).toHaveCount(0);
  // Then what was checked stands first.
  await page.reload();
  await inOrder([baker, keeper, driver].map(({ title }) => title));
  // Not checked has the same order, and says how many of its own ads it is.
  await group(page, "Not checked").click();
  await inOrder(order.slice(0, 2));
  await expect(page.getByRole("main")).toContainText(
    "1 of 2 has a title like yours. It stands first. AI",
  );
  await expect(page).not.toHaveURL(/sort=/);
});

for (const { size, bakers, pages } of [
  { size: "short", bakers: 2, pages: 1 },
  { size: "long", bakers: 100, pages: 3 },
])
  test(`job titles named elsewhere leave the ads of a ${size} list as they are read until the person asks`, async ({
    page,
  }) => {
    const tag = unique("Elsewhere");
    // The oldest have the title that is named later.
    const keepers = (await jobs(page, `Lighthouse keeper ${tag}`, 3)).map(
      ({ title }) => title,
    );
    await Promise.all(
      Array.from({ length: bakers }, (_, index) =>
        job(page, `Baker ${tag} ${index}`),
      ),
    );
    await nameTitles(page, "Astronaut");
    await goTimed(page, search(tag));
    const main = page.getByRole("main");
    const titles = main.getByRole("link", { name: tag });
    const line = main.getByText("a title like yours");
    const changed = main.getByText(
      "What you look for changed while you were reading.",
    );
    await expect(line).toContainText("None of these has a title like yours.");
    const before = await titles.allTextContents();
    expect(before[0]).toContain("Baker");
    await nameTitles(page, "Lighthouse keeper");
    await poll(page);
    await expect(changed).toBeVisible();
    await expect(line).toHaveCount(0);
    await expect(main).not.toContainText("came in");
    await expect(titles).toHaveText(before);

    // The next page is in the new order, so it says the same.
    const next = page.getByRole("button", { name: "Next page" });
    if (pages > 1) {
      await next.click();
      await expect(page).toHaveURL(/page=2/);
      await expect(changed).toBeVisible();
    }
    await page.getByRole("button", { name: "Show the new order" }).click();
    await expect(changed).toHaveCount(0);
    await expect(line).toContainText(
      `3 of ${bakers + 3} have a title like yours.`,
    );
    await expect(titles.first()).toHaveText(keepers[0]);
    const met: string[] = [];
    for (let at = 1; at <= pages; at++) {
      if (at > 1) {
        await next.click();
        await expect(titles.filter({ hasText: met.at(-1) })).toHaveCount(0);
      }
      met.push(...(await titles.allTextContents()));
    }
    expect(met.slice(0, 3)).toEqual(keepers);
    expect(met).toHaveLength(bakers + 3);
    expect(new Set(met).size).toBe(bakers + 3);
  });

for (const [name, address] of [
  ["Best match", "&verdict=all"],
  ["Date found", "&verdict=unchecked&sort=found"],
])
  test(`a long list by ${name} is read to its end while jobs are checked, come in and leave`, async ({
    page,
  }) => {
    const tag = unique("Long");
    const made = await manyJobs(page, tag);
    await rule(page, [made[109].id], "maybe");
    await goTimed(page, search(tag) + address);
    const main = page.getByRole("main");
    const titles = main.getByRole("link", { name: tag });
    await expect(titles).toHaveCount(36);
    const met = await titles.allTextContents();
    await rule(page, [made[50].id], "fits");
    await call(page, "/jobs/bulk", "POST", {
      action: "dismissed",
      items: [{ id: made[5].id, expected_version: made[5].version }],
    });
    const late = await job(page, `${tag} late`);
    await poll(page);
    await expect(titles).toHaveText(met);
    const next = page.getByRole("button", { name: "Next page" });
    for (let at = 2; at <= 4; at++) {
      await next.click();
      await expect(main.getByText(`${(at - 1) * 36 + 1} to`)).toBeVisible();
      await settled(page);
      met.push(...(await titles.allTextContents()));
    }
    await expect(next).toHaveCount(0);
    expect(new Set(met).size).toBe(met.length);
    const there = made.map(({ title }) => title);
    // The one that had a verdict before is not in Not checked.
    if (name === "Date found") there.pop();
    expect(met.filter((title) => title !== late.title).sort()).toEqual(
      there.sort(),
    );
    // It is said, and one press shows the list as it is now, from its start.
    const line = main.getByText("1 new job came in");
    await expect(line).toBeVisible();
    await main.getByRole("button", { name: "Show them" }).click();
    await expect(page.getByRole("group", { name: "Jobs" })).toBeFocused();
    await expect(page).not.toHaveURL(/page=/);
    await expect(titles.first()).toHaveText(
      name === "Best match" ? made[50].title : late.title,
    );
    await expect(line).toHaveCount(0);
  });

test("the first evening: each change is said once, and a press gives rest", async ({
  page,
}) => {
  test.setTimeout(90_000);
  test.skip(isPhone(page), "The lines are the same on a phone.");
  const tag = unique("Evening");
  const checks = await showChecks(page, "judging", CHECKING);
  await outdate(page);
  const made = await manyJobs(page, tag, 150);
  await goTimed(page, "jobs");
  const main = page.getByRole("main");
  const list = page.getByRole("group", { name: "Jobs" });
  const titles = main.getByRole("link", { name: tag });
  await expect(titles).toHaveCount(36);
  const line = main.getByRole("status").filter({ hasText: "were reading" });
  // What the page said, and the line beside its name.
  const said: string[] = [];
  /** Read the list again, and write down what the page says if it is new. */
  const hear = async (when: string) => {
    await poll(page);
    await settled(page);
    const words = (await line.locator(".grow").allTextContents()).join();
    const mast = await main.locator(".mast > span").textContent();
    const now = `${words || "nothing"} (${mast})`;
    if (!said.at(-1)?.endsWith(now)) said.push(`${when}: ${now}`);
  };
  let checked = 0;
  const check = async (jobs: number) => {
    for (let at = 0; at < jobs; at++, checked++) {
      const verdict = (["maybe", "no_fit", "fits"] as const)[checked % 3];
      await rule(page, [made[(checked * 7) % 150].id], verdict);
      await hear(`check ${checked + 1}`);
    }
  };
  const next = page.getByRole("button", { name: "Next page" });
  await hear("open");
  const first = await titles.allTextContents();
  await check(4);
  await expect(titles).toHaveText(first);
  await manyJobs(page, `${tag} late`, 120);
  await hear("120 came");
  await next.click();
  await check(3);
  await next.click();
  await check(3);
  await expect(page).toHaveURL(/page=3/);
  await main.getByRole("button", { name: "Show them" }).click();
  await expect(list).toBeFocused();
  await expect(page).not.toHaveURL(/page=/);
  await hear("Show them");
  await check(4);
  // The checks rest.
  Object.assign(checks, {
    state: "nothing_waiting",
    checking: false,
    runs: [],
    waiting: 0,
  });
  await hear("rest");
  await main.getByRole("button", { name: "Show the new order" }).click();
  await expect(list).toBeFocused();
  await hear("Show the new order");
  await hear("later");
  const came = "120 new jobs came in while you were reading.";
  const moved = "The list changed while you were reading.";
  expect(said).toEqual([
    "open: nothing (163 jobs, last found first)",
    "check 1: nothing (163 new jobs)",
    `120 came: ${came} (163 new jobs)`,
    "Show them: nothing (283 new jobs)",
    `rest: ${moved} (283 new jobs)`,
    "Show the new order: nothing (283 new jobs)",
  ]);
});

test("jobs with an answer from before a change are said in one line, except where none is", async ({
  page,
}) => {
  const tag = unique("Before a change");
  const [fits, hidden] = await manyJobs(page, tag, 3);
  await rule(page, [fits.id], "fits");
  await rule(page, [hidden.id], "no_fit");
  await page.setViewportSize({ width: 320, height: 700 });
  const checks = await showChecks(page, "judging", {
    again: { jobs: 2, now: 2, next_at: null, settling: false },
    resume_at: null,
  });
  const line = page.getByText("2 jobs have an answer from before a change.");
  await goTimed(page, `jobs?verdict=relevant&q=${encodeURIComponent(tag)}`);
  await expect(line).toHaveText(
    "2 jobs have an answer from before a change. Claude checks them again, those worth a look first.",
  );
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  Object.assign(checks, { enabled: false, state: "off" });
  await poll(page);
  await expect(line).toContainText("Claude is off for new jobs.");
  await expect(page.getByRole("link", { name: "Turn it on" })).toBeVisible();
  // The hidden ones have no second line on the same thing.
  await group(page, "Hidden").click();
  await expect(line).toBeVisible();
  await expect(page.getByText("1 was checked before the ad")).toHaveCount(0);
  // Jobs that were never checked have a line of their own.
  await group(page, "Not checked").click();
  await expect(
    page.getByText("1 ad is waiting for a first check."),
  ).toBeVisible();
  // One way at a time: the titles wait until the AI is on.
  await expect(page.getByRole("link", { name: "Turn it on" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Name them" })).toHaveCount(0);
  await expect(line).toHaveCount(0);
  checks.again.jobs = 0;
  await group(page, "Worth a look").click();
  await poll(page);
  await expect(line).toHaveCount(0);
});

for (const sort of ["", "&sort=found"])
  test(`the first verdict leaves the reader on page 2${sort && " by the day found"}`, async ({
    page,
  }) => {
    const tag = unique("Second page");
    const made = await manyJobs(page, tag);
    await goTimed(page, search(tag) + sort);
    const titles = page.getByRole("main").getByRole("link", { name: tag });
    await expect(titles).toHaveCount(36);
    await page.getByRole("button", { name: "Next page" }).click();
    await expect(titles.first()).toHaveText(made[36].title);
    const before = await titles.allTextContents();
    await rule(page, [made[80].id], "fits");
    await poll(page);
    await expect(group(page, "All new")).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await expect(page).toHaveURL(/page=2/);
    await expect(titles).toHaveText(before);
  });

test("the page opens on Worth a look with the reasons, and each group holds its own ads", async ({
  page,
}) => {
  const tag = unique("Mixed");
  const made = await judgedJobs(page, tag);
  await go(page, "jobs");
  await expect(group(page, "Worth a look")).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(ads(page)).toHaveCount(2);
  const credit = page.getByText("Checked by Claude laptop.", { exact: true });
  await expect(credit).toBeVisible();
  await expect(ads(page).filter({ hasText: "Claude laptop" })).toHaveCount(0);
  await expect(ads(page).first()).toContainText(made.office.title);
  await expect(ad(page, made.office.title)).toContainText(
    "Office work in Bonn for exactly the 25 hours",
  );
  await expect(ad(page, made.reception.title)).toContainText("Maybe");
  // A search narrows the group and every count.
  await go(page, search(tag));
  await expect(group(page, "All new")).toHaveText(/5/);
  await group(page, "Not checked").click();
  await expect(ads(page)).toHaveCount(1);
  await expect(ads(page)).toContainText(made.bakery.title);
  await expect(credit).toHaveCount(0);
  await group(page, "Hidden").click();
  await expect(page).toHaveURL(/verdict=hidden/);
  await expect(ads(page)).toHaveCount(2);
  await expect(credit).toBeVisible();
  await expect(ad(page, made.warehouse.title)).toContainText(
    "The work is at night",
  );
  await group(page, "All new").click();
  await expect(ads(page)).toHaveCount(5);
  await group(page, "Worth a look").click();
  await expect(ads(page)).toHaveCount(2);
  await expect(page).not.toHaveURL(/verdict=/);
});

test("a kept ad leaves Hidden, is worth a look again, and Undo hides it", async ({
  page,
}) => {
  const tag = unique("Keep");
  const [made, other] = await jobs(page, tag, 2);
  await rule(page, [made.id, other.id], "no_fit");
  await go(page, `${search(tag)}&verdict=hidden`);
  await expect(ads(page)).toHaveCount(2);
  await ad(page, made.title).getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText(`Kept ${made.title}.`);
  await expect(ads(page)).toHaveCount(1);
  expect(await keptAt(page, made.id)).not.toBeNull();
  await expect(group(page, "Worth a look")).toHaveText(/1/);
  await expect(group(page, "Hidden")).toHaveText(/1/);
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(slip(page)).toContainText(`${made.title} is hidden again.`);
  await expect(ads(page)).toHaveCount(2);
  expect(await keptAt(page, made.id)).toBeNull();
});

test("the first verdict arrives while the ads are read: the list stays, as All new", async ({
  page,
}) => {
  const tag = unique("First verdict");
  const made = await jobs(page, tag, 3);
  await goTimed(page, search(tag));
  await expect(ads(page)).toHaveCount(3);
  await expect(groups(page)).toHaveCount(0);
  await rule(page, [made[1].id], "maybe");
  await poll(page);
  await expect(group(page, "All new")).toHaveAttribute("aria-selected", "true");
  await expect(ads(page)).toHaveCount(3);
  await expect(ad(page, made[1].title)).toContainText("Maybe");
  await group(page, "Worth a look").click();
  await expect(ads(page)).toHaveCount(1);
});

test("counts that fail to load are an error with a way to try again", async ({
  page,
}) => {
  await judgedJobs(page);
  const counts = (url: URL) =>
    url.pathname === "/api/v1/jobs" &&
    url.searchParams.get("limit") === "1" &&
    url.searchParams.get("include_counts") === "true";
  await page.route(counts, (route) =>
    route.fulfill({ status: 403, json: { error: { code: "forbidden" } } }),
  );
  await page.goto("about:blank");
  await go(page, "jobs?verdict=hidden");
  await expect(page.getByRole("main").getByRole("alert")).toContainText(
    "Could not load your jobs",
  );
  await expect(ads(page)).toHaveCount(0);
  await page.unroute(counts);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(group(page, "Hidden")).toHaveAttribute("aria-selected", "true");
  await expect(ads(page)).toHaveCount(2);
});

test("an empty page says that a source could not be read, until it is read again", async ({
  page,
}) => {
  const { counts } = await call(
    page,
    "/jobs?triage=new&limit=1&include_counts=true",
  );
  await page.route(
    (url) =>
      url.pathname === "/api/v1/jobs" &&
      url.searchParams.get("triage") === "new",
    (route) => route.fulfill({ json: { items: [], total: 0, counts } }),
  );
  const collection = await call(page, "/collection");
  collection.source_count = 1;
  collection.sources_failing = 1;
  collection.source_failures = [
    { name: "Data roles, Europe", reason: "blocked" },
  ];
  await page.route("**/api/v1/collection", (route) =>
    route.fulfill({ json: collection }),
  );
  await goTimed(page, "jobs");
  const missing = page.getByText(
    "1 source could not be read. Data roles, Europe was blocked by the site.",
  );
  await expect(sign(page, "That is all for today")).toBeVisible();
  await expect(missing).toBeVisible();
  collection.sources_failing = 0;
  collection.next_run_at = "2030-01-02T10:00:00Z";
  await poll(page);
  await expect(missing).toBeHidden();
  await expect(page.getByText(/Your sources are checked next/)).toBeVisible();
});

test("hostile words of an ad and a verdict stay plain words that fit the screen", async ({
  page,
}) => {
  const long = "Nachtschicht".repeat(15);
  const made = await job(page, `<b>${long}</b> ${unique("Hostile")}`);
  await judge(page, [
    {
      job: made,
      verdict: "fits",
      reason: `\u202eمرحبا <b>${long}</b> <a href='//example.org'>Apply</a>`,
      quotes: ["a small team in Zurich"],
    },
  ]);
  await go(page, "jobs");
  await expect(ads(page)).toHaveCount(1);
  await expect(ads(page)).toContainText(`<b>${long}</b>`);
  await expect(ads(page).locator("h2 b, bdi b, bdi a")).toHaveCount(0);
  await fitsViewport(page);
});

test("an ad opens from its title, and Back returns to the group", async ({
  page,
}) => {
  const made = await judgedJobs(page, unique("Open"));
  await go(page, "jobs?verdict=hidden");
  await titleOf(page, made.warehouse.title).click();
  await expect(page).toHaveURL(new RegExp(`job=${made.warehouse.id}`));
  await page.goBack();
  await expect(group(page, "Hidden")).toHaveAttribute("aria-selected", "true");
  await expect(ad(page, made.warehouse.title)).toBeVisible();
});

/** Open what the page of ads is narrowed by. */
async function openFilters(page: Page) {
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  return isPhone(page) ? page.getByRole("dialog") : page.locator(".filters");
}

test("filters narrow the ads, say so above them and are taken back", async ({
  page,
}) => {
  const tag = unique("Filter");
  const [near] = await jobs(page, tag, 2);
  const stored = await call(page, `/jobs/${near.id}`);
  await call(page, `/jobs/${near.id}`, "PATCH", {
    expected_version: stored.version,
    location: "Bonn (hybrid)",
  });
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(2);
  const filters = await openFilters(page);
  const place = filters.getByRole("combobox", { name: "Place", exact: true });
  await place.fill("Bonn");
  await place.press("Enter");
  await expect(place).toHaveValue("Bonn");
  if (isPhone(page))
    await filters.getByRole("button", { name: "Show 1 job" }).click();
  await expect(ads(page)).toHaveCount(1);
  await expect(page).toHaveURL(/location=Bonn/);
  const only = page.getByRole("group", { name: "Showing only" });
  await expect(only).toContainText(tag);
  await only.getByRole("button", { name: "Remove Bonn" }).click();
  await expect(ads(page)).toHaveCount(2);
  await only.getByRole("button", { name: "Clear all" }).click();
  await expect(only).toHaveCount(0);
  await expect(page).not.toHaveURL(/q=/);
});

test("a saved pay filter shows how to see the ads with unknown pay", async ({
  page,
}) => {
  const title = unique("Baker");
  await job(page, title, { posting: "Bake bread. Salary: €60,000 per year." });
  await go(page, search(title) + "&verdict=all&only_with_pay=true");
  await expect(sign(page, "No ad matches")).toBeVisible();
  await expect(page.getByText(/the job site’s fields/)).toBeVisible();
  await page
    .getByRole("button", { name: "Show 1 job with unknown pay" })
    .click();
  await expect(page).toHaveURL(/only_with_pay=unknown/);
  await expect(ad(page, title)).toBeVisible();
});

test("the language filter counts hidden jobs even when none are left", async ({
  page,
}) => {
  const title = unique("Baker");
  const baker = await job(page, title, {
    posting: "Bake bread. French required.",
  });
  await judge(page, [
    {
      job: baker,
      verdict: "maybe",
      reason: "The team speaks French.",
      quotes: ["French required"],
      ad: {
        languages: [
          {
            language: "French",
            need: "required",
            level: null,
            quote: "French required",
          },
        ],
      },
    },
  ]);
  await go(page, search(title) + "&verdict=all&hide_unspoken=true");
  await expect(sign(page, "No ad matches")).toBeVisible();
  const only = page.getByRole("group", { name: "Showing only" });
  await expect(only).toContainText("Only languages I speak (hides 1)");
  await only
    .getByRole("button", { name: "Remove Only languages I speak" })
    .click();
  await expect(ad(page, title)).toBeVisible();
});

test("unknown fields survive a saved address without guessing from the ad", async ({
  page,
}) => {
  const title = unique("Shop");
  await job(page, title, {
    posting:
      "Fully remote. Full time. German required. Salary: €60,000 per year.",
  });
  await go(page, search(title));
  const filters = await openFilters(page);
  for (const label of ["Work place", "Job type", "Needs a language", "Pay"]) {
    await filters.getByLabel(label, { exact: true }).selectOption("unknown");
  }
  if (isPhone(page))
    await filters.getByRole("button", { name: "Show 1 job" }).click();
  await expect(page).toHaveURL(/only_with_pay=unknown/);
  await page.reload();
  await expect(ad(page, title)).toBeVisible();
  await expect(page.getByRole("group", { name: "Showing only" })).toContainText(
    "Pay not known",
  );
});

test("a label and a needed language narrow the ads together", async ({
  page,
}) => {
  const made = await job(page, unique("Clerk"), {
    posting: "Yoruba required.",
  });
  await judge(page, [
    {
      job: made,
      verdict: "maybe",
      reason: "You need Yoruba.",
      ad: {
        languages: [
          {
            language: "Yoruba",
            tag: "yo",
            choice: 1,
            need: "required",
            level: null,
            quote: "Yoruba required.",
          },
        ],
      },
    },
  ]);
  await go(page, "jobs");
  const filters = await openFilters(page);
  await filters.getByLabel("Label").selectOption({ index: 1 });
  await filters
    .getByLabel("Needs a language")
    .selectOption({ label: "Yoruba" });
  await expect(page).toHaveURL(/requires=yo/);
  await expect(page).toHaveURL(/signal=/);
  await expect(filters.getByLabel("Label")).not.toHaveValue("");
});

test("checked languages narrow the list and an unchecked ad stays visible", async ({
  page,
}) => {
  const tag = unique("Timetable");
  const german = { tag: "de", quote: "Wir planen den Fahrplan." };
  const english = { tag: "en", quote: "We plan the timetable." };
  const both = await job(page, tag + " clerk", {
    posting: german.quote + " " + english.quote,
  });
  const one = await job(page, tag + " planner", {
    posting: "Planejamos o horário.",
  });
  const pending = await job(page, tag + " inspector", {
    posting:
      "We are looking for a new member of our team who can work with us at the station.",
  });
  await judge(page, [
    {
      job: both,
      verdict: "maybe",
      reason: "The shifts are open.",
      ad: { written_in: [german, english] },
    },
    {
      job: one,
      verdict: "maybe",
      reason: "The hours are open.",
      ad: { written_in: [{ tag: "pt-BR", quote: "Planejamos o horário." }] },
    },
  ]);
  await go(page, search(tag) + "&verdict=all");
  const filters = await openFilters(page);
  const language = filters.getByLabel("Language of the ad");
  await expect(language.locator("option")).toHaveText([
    "Any",
    "English",
    "German",
    "Portuguese",
  ]);
  await language.selectOption("en");
  if (isPhone(page))
    await filters.getByRole("button", { name: "Show 2 jobs" }).click();
  await expect(ad(page, pending.title)).toBeVisible();
  await expect(ad(page, one.title)).toHaveCount(0);
  await titleOf(page, both.title).click();
  const main = page.getByRole("main");
  await expect(main).toContainText("The ad is in German and English");
  await expect(main.locator(".job-text")).not.toHaveAttribute("lang");
  await go(page, `jobs?job=${one.id}`);
  await expect(main.locator(".job-text")).toHaveAttribute("lang", "pt");
  await expect(main).toContainText("The ad is in Portuguese");
  await go(page, `jobs?job=${pending.id}`);
  await expect(main.locator(".job-text")).not.toHaveAttribute("lang");
  await expect(main).not.toContainText("The ad is in");
});

test("a phone searches in the sheet of its filters, and the page says so", async ({
  page,
}) => {
  test.skip(!isPhone(page), "Beside the ads there is a search field.");
  const tag = unique("Sheet");
  await jobs(page, tag, 2);
  const another = await job(page, unique("Another"));
  await go(page, "jobs");
  const filters = await openFilters(page);
  await filters.getByLabel("Search the ads").fill(tag);
  await filters.getByRole("button", { name: "Show 2 jobs" }).click();
  await expect(ads(page)).toHaveCount(2);
  await page.getByRole("button", { name: `Remove \u201c${tag}\u201d` }).click();
  await expect(ad(page, another.title)).toBeVisible();
});

test("between a phone and a desk the first ad is on the first screen", async ({
  page,
}) => {
  test.skip(isPhone(page), "Checked on the desktop at another width.");
  await jobs(page, unique("Width"), 3);
  for (const width of [720, 900, 1090]) {
    await page.setViewportSize({ width, height: 700 });
    await go(page, "today");
    await go(page, "jobs");
    const box = (await ads(page).first().boundingBox())!;
    expect(box.y + 60, `${width}px`).toBeLessThan(700);
    await fitsViewport(page);
  }
});

for (const [width, height] of [
  [390, 844],
  [360, 640],
])
  test(`a phone of ${width} by ${height} shows the job first, and little above it`, async ({
    page,
  }) => {
    test.skip(!isPhone(page), "Only a phone has so little room.");
    await page.setViewportSize({ width, height });
    const posting = "Work with a small team in Zurich. EUR 78,000 a year.";
    const [first, next] = await Promise.all(
      ["Baker, night shift", "Gardener for two parks"].map((name) =>
        job(page, name, { posting }),
      ),
    );
    const adFields = {
      pay: {
        from: 78000,
        to: 78000,
        per: "year" as const,
        currency: "EUR",
        quote: "EUR 78,000 a year",
      },
    };
    await judge(page, [
      {
        job: first,
        verdict: "fits",
        reason: "The office is in Zurich.",
        quotes: ["a small team in Zurich"],
        ad: adFields,
      },
      {
        job: next,
        verdict: "maybe",
        reason: "The office is in Zurich.",
        quotes: ["a small team in Zurich"],
        ad: adFields,
      },
    ]);
    await job(page, "Bus driver", { metadata: { date_posted: "2025-01-02" } });
    await showChecks(page, "judging", {
      enabled: false,
      state: "off",
      again: { jobs: 2, now: 2, next_at: null, settling: false },
      resume_at: null,
    });
    await goTimed(page, "jobs?verdict=relevant");
    await expect(page.getByRole("link", { name: "Turn it on" })).toBeVisible();
    const box = async (part: Locator) => (await part.boundingBox())!;
    const dock = (await box(page.locator(".ch-dock"))).y;
    // The name of the first job, with everything that can stand above it.
    const name = await box(titleOf(page, first.title));
    expect(name.y + name.height, "the first job").toBeLessThan(dock);
    // The filter and the order share a row, so only the groups stand between.
    const filter = page.getByRole("button", { name: "Filter", exact: true });
    const middle = async (part: Locator) => {
      const { y, height } = await box(part);
      return y + height / 2;
    };
    expect(await middle(order(page, "Date found"))).toBeCloseTo(
      await middle(filter),
      0,
    );
    // No group moves to another row when one is chosen.
    const rows = async () =>
      Promise.all(
        (await groups(page).getByRole("tab").all()).map(
          async (tab) => (await box(tab)).y,
        ),
      );
    const before = await rows();
    await group(page, "Not checked").click();
    await expect(titleOf(page, first.title)).toHaveCount(0);
    expect(await rows()).toEqual(before);
    await group(page, "Worth a look").click();
    // What moved out of the way is still on the page.
    await expect(
      page.getByRole("link", { name: /^Put aside, \d+$/ }),
    ).toBeVisible();

    await ad(page, first.title)
      .getByRole("button", { name: "Put aside" })
      .click();
    await expect(slip(page)).toContainText(`Put aside ${first.title}.`);
    const over = await box(slip(page));
    const nextName = await box(titleOf(page, next.title));
    expect(nextName.y).toBeGreaterThan(0);
    expect(nextName.y + nextName.height, "the next job").toBeLessThan(over.y);

    await titleOf(page, next.title).click();
    const opened = page.getByRole("heading", { level: 1 });
    await expect(opened).toHaveText(next.title);
    await expect(page.getByText("EUR 78k a year.")).toBeVisible();
    const back = await middle(
      page.getByRole("button", { name: "Back to the jobs" }),
    );
    expect(
      await middle(page.getByRole("button", { name: "Next", exact: true })),
    ).toBeCloseTo(back, 0);
    const decide = await box(page.locator(".thumb"));
    const reason = await box(page.locator(".only-phone > .ch-verdict").first());
    expect(reason.y + reason.height, "whether it fits").toBeLessThan(decide.y);
    await fitsViewport(page);
  });

test("the last tick stays reachable when the first pick scrolls out of sight", async ({
  page,
}) => {
  test.skip(!isPhone(page), "The bar wraps on a phone.");
  await page.setViewportSize({ width: 320, height: 700 });
  const tag =
    "Bubblegum analyst of supply chains and customer service operations in an international company";
  await jobs(page, tag, 9);
  await job(
    page,
    tag + " helping teams build better services and products every day",
  );
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(10);
  const ticks = ads(page).getByRole("checkbox");
  /** A locator click can scroll an obscured checkbox out from behind the bar. */
  const reachable = (tick: Locator) =>
    tick.evaluate((input) => {
      const rect = input.getBoundingClientRect();
      return (
        document.elementFromPoint(
          rect.x + rect.width / 2,
          rect.y + rect.height / 2,
        ) === input
      );
    });
  await ticks
    .first()
    .evaluate((input) =>
      window.scrollBy(0, input.getBoundingClientRect().top - 140),
    );
  await ticks.first().check();
  await expect(page.getByText("1 picked")).toBeVisible();
  expect(await reachable(ticks.first())).toBe(true);
  await page.evaluate(() =>
    window.scrollTo(0, document.documentElement.scrollHeight),
  );
  await expect(ticks.last()).toBeInViewport();
  expect(await reachable(ticks.last())).toBe(true);
  await ticks.last().check();
  await expect(page.getByText("2 picked")).toBeVisible();
});

test("the page leaves room for the bar when a narrower window moves it", async ({
  page,
}) => {
  await page.setViewportSize({ width: 820, height: 720 });
  await go(page, "jobs");
  await ads(page).first().getByRole("checkbox").check();
  /** How far the reserved space reaches above the upper edge of the bar. */
  const spare = () =>
    page.evaluate(
      () =>
        parseFloat(
          getComputedStyle(document.documentElement).scrollPaddingBottom,
        ) -
        (innerHeight -
          document.querySelector(".held")!.getBoundingClientRect().top),
    );
  expect(await spare()).toBeGreaterThanOrEqual(0);
  await page.setViewportSize({ width: 790, height: 720 });
  await expect.poll(spare).toBeGreaterThanOrEqual(0);
});

for (const input of ["mouse", "keyboard"] as const) {
  test(`a slip leaves the picked job in sight when picked by ${input}`, async ({
    page,
  }) => {
    await go(page, "today");
    const tag = unique("Picked workshop");
    await jobs(page, tag, 10);
    await go(page, search(tag));
    const bar = page.getByRole("group", { name: "With what is picked" });
    await ads(page).first().getByRole("checkbox").check();
    await bar.getByRole("button", { name: "Put aside", exact: true }).click();
    const message = slip(page);
    await expect(message).toContainText("Put aside");
    const card = ads(page).nth(5);
    const tick = card.getByRole("checkbox");
    await tick.evaluate((control) => {
      const slip = document.querySelector(".ch-slip.at")!;
      window.scrollBy(
        0,
        control.getBoundingClientRect().bottom -
          slip.getBoundingClientRect().top +
          8,
      );
      (control as HTMLElement).focus({ preventScroll: true });
    });
    if (input === "mouse") await tick.click();
    else await page.keyboard.press("Space");
    await expect(tick).toBeChecked();
    const clearance = () =>
      card.evaluate((element) => {
        const bottom = Math.max(
          ...[...element.querySelectorAll(".tick, h2")].map(
            (part) => part.getBoundingClientRect().bottom,
          ),
        );
        return (
          document.querySelector(".ch-slip.at")!.getBoundingClientRect().top -
          bottom
        );
      });
    await expect.poll(clearance).toBeGreaterThanOrEqual(0);
    if (input === "keyboard") {
      await message.locator("> span").evaluate((text) => {
        text.textContent =
          "Put aside one job for the workshop. Bring it back to Jobs if you still want to look at it.";
        (text as HTMLElement).style.fontSize = "30px";
      });
      await expect.poll(clearance).toBeGreaterThanOrEqual(0);
      await expect(tick).toBeFocused();
    }
    const before = await page.evaluate(() => scrollY);
    await message.getByRole("button", { name: "Close", exact: true }).click();
    await expect(message).toHaveCount(0);
    expect(await page.evaluate(() => scrollY)).toBe(before);
  });
}

test("several ads are picked, put aside at once and come back with Undo", async ({
  page,
}) => {
  const tag = unique("Several jobs with a title that wraps onto another line");
  const made = await jobs(page, tag, 4);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(4);
  const card = ad(page, made[0].title);
  const tick = card.getByRole("checkbox");
  const title = titleOf(page, made[0].title);
  await expect(tick).toBeVisible();
  /** Picking keeps the title and both decisions in place within the card. */
  const layout = () =>
    card.evaluate((box) => {
      return [...box.querySelectorAll("h2, button")].map((element) => {
        const rect = element.getBoundingClientRect();
        return [rect.x, rect.y, rect.width, rect.height];
      });
    });
  await tick.evaluate((input) => input.scrollIntoView({ block: "start" }));
  const before = await layout();
  await expect(card.getByText("Pick", { exact: true })).toBeVisible();
  await tick.check();
  await expect(tick).toBeChecked();
  expect(await layout()).toEqual(before);
  const bar = page.getByRole("group", { name: "With what is picked" });
  const actions = (await bar.boundingBox())!;
  const bounds = (await card.boundingBox())!;
  expect(
    actions.y + actions.height <= bounds.y ||
      actions.y >= bounds.y + bounds.height,
  ).toBe(true);
  await tick.uncheck();
  const last = ads(page).last();
  await last.evaluate((card) => card.scrollIntoView({ block: "start" }));
  const end = (await last.boundingBox())!;
  await last.getByRole("checkbox").check();
  expect(await last.boundingBox()).toEqual(end);
  const atEnd = (await bar.boundingBox())!;
  expect(atEnd.y + atEnd.height <= end.y || atEnd.y >= end.y + end.height).toBe(
    true,
  );
  await bar.getByRole("button", { name: "Clear" }).click();
  await title.focus();
  await page.keyboard.press("x");
  await expect(page.getByText("1 picked")).toBeVisible();
  await ad(page, made[2].title).getByRole("checkbox").check();
  await expect(page.getByText("2 picked")).toBeVisible();
  // The place in the page did not move under the finger.
  await expect(ads(page)).toHaveCount(4);
  await page
    .getByRole("group", { name: "With what is picked" })
    .getByRole("button", { name: "Put aside", exact: true })
    .click();
  await expect(ads(page)).toHaveCount(2);
  await expect(slip(page)).toContainText("Put aside 2 jobs.");
  await expect(page.getByText("2 picked")).toHaveCount(0);
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(ads(page)).toHaveCount(4);
  expect(await triageOf(page, made[0].id)).toBe("new");
});

test("what was put aside says by whom and why, and is taken back", async ({
  page,
}) => {
  const tag = unique("Aside");
  const [made, other] = await jobs(page, tag, 2);
  const versions = await Promise.all(
    [made, other].map(({ id }) => call(page, `/jobs/${id}`)),
  );
  await call(page, "/jobs/bulk", "POST", {
    action: "dismissed",
    reason: "Too far away",
    items: versions.map(({ id, version }) => ({
      id,
      expected_version: version,
    })),
  });
  await go(page, `jobs?section=dismissed&q=${encodeURIComponent(tag)}`);
  const row = page.getByRole("row").filter({ hasText: made.title });
  await expect(row).toContainText("By you, today");
  await expect(row).toContainText("Too far away");
  await row.getByRole("button", { name: "Take back" }).click();
  await expect(row).toHaveCount(0);
  await expect(slip(page)).toContainText("Taken back");
  expect(await triageOf(page, made.id)).toBe("new");
  await page.keyboard.press("z");
  await expect(row).toContainText("Too far away");
});

test("a list of 2,000 is read page by page, and Back lands where it was left", async ({
  page,
}) => {
  const [one] = await jobs(page, unique("Many"), 1);
  const full = await call(page, `/jobs/${one.id}`);
  const { items, counts } = await call(
    page,
    `/jobs?limit=1&include_counts=true&q=${encodeURIComponent(one.title)}`,
  );
  const many = Array.from({ length: 2000 }, (_, index) => ({
    ...items[0],
    id: `many-${index}`,
    title: `Baker ${index + 1}`,
  }));
  await page.route(
    (url) => url.pathname === "/api/v1/jobs",
    (route) => {
      const query = new URL(route.request().url()).searchParams;
      const from = Number(query.get("offset") ?? 0);
      return route.fulfill({
        json: {
          items: many.slice(from, from + Number(query.get("limit"))),
          total: many.length,
          counts: { ...counts, new: many.length },
        },
      });
    },
  );
  await page.route(/\/api\/v1\/jobs\/many-\d+$/, (route) =>
    route.fulfill({
      json: {
        ...full,
        ...many[Number(/\d+$/.exec(route.request().url())![0])],
      },
    }),
  );
  await go(page, "jobs");
  const names = page.locator(".lines [data-job]");
  await expect(names).toHaveCount(36);
  await expect(page.getByText("1 to 36 of 2,000")).toBeVisible();
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(names.first()).toContainText("Baker 37");
  const far = page.getByRole("link", { name: "Baker 70", exact: true });
  await far.scrollIntoViewIfNeeded();
  const top = await page.evaluate(() => scrollY);
  await far.click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Baker 70");
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Previous", exact: true }).click();
  await page.getByRole("button", { name: "Back to the jobs" }).click();
  await expect(far).toBeFocused();
  await expect.poll(() => page.evaluate(() => scrollY)).toBe(top);
  // Over the end of a page the keys go on with the next one.
  await page.getByRole("link", { name: "Baker 72", exact: true }).focus();
  await page.keyboard.press("j");
  await expect(
    page.getByRole("link", { name: "Baker 73", exact: true }),
  ).toBeFocused();
  await page.keyboard.press("k");
  await expect(
    page.getByRole("link", { name: "Baker 72", exact: true }),
  ).toBeFocused();
});

test("holding a finger on an ad picks it, and a short touch does not", async ({
  page,
}) => {
  test.skip(!isPhone(page), "A desktop has no finger.");
  const tag = unique("Hold");
  const [made] = await jobs(page, tag, 2);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(2);
  const touch = (type: string) =>
    ad(page, made.title).dispatchEvent(type, {
      pointerType: "touch",
      bubbles: true,
      clientX: 60,
      clientY: 300,
    });
  await touch("pointerdown");
  await touch("pointerup");
  await page.waitForTimeout(600);
  await expect(page.getByText("1 picked")).toHaveCount(0);
  await touch("pointerdown");
  await expect(page.getByText("1 picked").first()).toBeVisible();
  await touch("pointerup");
  await expect(page).not.toHaveURL(/job=/);
});

test("a swipe does what the button does and says so while it is pulled", async ({
  page,
}) => {
  test.skip(!isPhone(page), "A desktop has no swipe.");
  const tag = unique("Swipe");
  const [made] = await jobs(page, tag, 2);
  await go(page, search(tag));
  const target = ad(page, made.title);
  const { x, y, width } = (await target.boundingBox())!;
  /** One touch of a swipe to the left. */
  const touch = (type: string, dx: number) =>
    target.dispatchEvent(type, {
      pointerType: "touch",
      isPrimary: true,
      clientX: x + width - 30 + dx,
      clientY: y + 20,
    });
  await touch("pointerdown", 0);
  await touch("pointermove", -200);
  await expect(target).toHaveAttribute("data-pull", "Put aside");
  // A short pull that goes back does nothing.
  await touch("pointermove", -4);
  await touch("pointerup", -4);
  await expect(target).not.toHaveAttribute("data-pull");
  await touch("pointerdown", 0);
  await touch("pointermove", -240);
  await touch("pointerup", -240);
  await expect(slip(page)).toContainText("Put aside");
  await expect.poll(() => triageOf(page, made.id)).toBe("dismissed");
});

for (const theme of ["light", "dark"])
  test(`the ads and an empty group have no serious accessibility finding (${theme})`, async ({
    page,
  }) => {
    test.skip(
      !themes().includes(theme as "light" | "dark"),
      "The dark theme runs on chromium only.",
    );
    await useTheme(page, theme);
    await page.reload();
    test.setTimeout(90_000);
    await judgedJobs(page);
    await outdate(page);
    for (const screen of ["jobs", "jobs?verdict=hidden", "jobs?q=nothing"]) {
      await page.goto("about:blank");
      await go(page, screen);
      await settled(page);
      await expect(groups(page)).toBeVisible();
      expect(await findings(page), screen).toEqual([]);
      await fitsViewport(page);
    }
  });

for (const place of ["jobs", "today"])
  test(`the first check in progress replaces See how on ${place}`, async ({
    page,
  }) => {
    await showChecks(page, "retry_later", CHECKING);
    // The opening read of Street predates this check.
    await page.goto("about:blank");
    const { held, release } = hold();
    await page.route("**/api/v1/matching", async (route) => {
      await held;
      await route.fallback();
    });
    await go(page, place);
    const main = page.getByRole("main");
    const how = main.getByRole("link", { name: "See how" });
    await expect(main).toContainText("Chai can check new jobs against");
    await expect(how).toBeVisible();
    release();
    await expect(main).toContainText(
      "Claude is checking a job. 12 jobs are waiting for an answer.",
    );
    await expect(how).toHaveCount(0);
  });

test("a distance splits unclear ads and keeps the original place and filters", async ({
  page,
}) => {
  const tag = unique("Office");
  await job(page, tag + " nearby", { location: "Munich, Germany" });
  await job(page, tag + " unclear", { location: "Several offices" });
  await job(page, tag + " away", { location: "Berlin" });
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(3);
  const filters = await openFilters(page);
  await filters.getByRole("button", { name: "Choose by distance" }).click();
  await filters.getByLabel("City", { exact: true }).fill("Munich");
  await filters
    .getByRole("button", { name: "Munich, Bavaria, Germany", exact: true })
    .click();
  await filters.getByLabel("Within (km)").fill("0");
  if (isPhone(page))
    await filters.getByRole("button", { name: "Show 1 job" }).click();
  await expect(ads(page)).toHaveCount(1);
  await expect(ads(page)).toContainText("Munich, Germany");
  await page
    .getByRole("button", { name: "Show 1 more job with unclear places" })
    .click();
  await expect(ads(page)).toContainText("Several offices");
  await page.reload();
  await page.getByRole("button", { name: "Back to the other jobs" }).click();
  await expect(ads(page)).toContainText("Munich, Germany");
  await page
    .getByRole("button", { name: /Remove Within 0 km of Munich/ })
    .click();
  await expect(ads(page)).toHaveCount(3);
  await fitsViewport(page);
});
