import { job } from "./ads";
import { showUpdate } from "./areas/screen";
import { test, expect, type Locator, type Page } from "./fixtures";
import {
  call,
  findings,
  fitsViewport,
  followRequests,
  go,
  isPhone,
  judge,
  judgedJobs,
  leaveOnlyHidden,
  localDay,
  outdate,
  ownerSession,
  settled,
  themes,
  useTheme,
  poll,
} from "./session";

// Street, the first page, on the synthetic workspace of
// backend/tests/street_fixtures.py: ready applications with deadlines, sent
// ones of different ages and new jobs. Each test starts from the seeded
// workspace (fixtures.ts).

/** A part of the page, by its sign. */
const section = (page: Page, name: string | RegExp) =>
  page.getByRole("region", { name });
/** The yellow note: what needs the person today, or the building they are at. */
const note = (page: Page) => page.locator(".ch-note");
/** The street, and on it the person with the red hat. */
const lots = (page: Page) => section(page, "Your street").getByRole("button");
const person = (page: Page) => page.locator(".you");
const paper = (page: Page) => section(page, "New in the paper");
const standing = (page: Page) =>
  section(page, "Applications").and(page.locator(".stack"));
/** The ads in the paper, one per title. */
const ads = (page: Page) => paper(page).locator(".paper-jobs > *");

/** The person stands at this place of the street, counted from the tea house. */
async function standsAt(page: Page, place: number) {
  await expect(person(page)).not.toHaveClass(/walks/);
  const lot = (await lots(page).nth(place).boundingBox())!;
  const you = (await person(page).boundingBox())!;
  // Between this building and the next one, as at the tea house.
  expect((you.x - lot.x) / lot.width).toBeCloseTo(208 / 240, 2);
}

/**
 * The street stands still again after a walk along it, and the page that goes
 * up to it. A press before that can leave the page where it is.
 */
const arrived = (page: Page) =>
  page.locator(".walkway").evaluate(
    (street) =>
      new Promise<void>((done) => {
        let before = "";
        const timer = setInterval(() => {
          const now = [street.scrollLeft, scrollY].join();
          if (now === before) {
            clearInterval(timer);
            done();
          }
          before = now;
        }, 100);
      }),
  );

/** The answer when no job is new. */
const NO_JOBS = {
  items: [],
  total: 0,
  counts: {
    new: 0,
    verdicts: { relevant: 0, hidden: 0, unchecked: 0, hidden_outdated: 0 },
  },
};

/** Say on a part of the page what the server would, from here on. */
async function answers(page: Page, url: string | RegExp, change: object) {
  await page.route(url, async (route) => {
    const response = await route.fetch();
    return route.fulfill({
      response,
      json: { ...(await response.json()), ...change },
    });
  });
}

/** Keep the service's list response, narrowed to the application in question. */
async function onlyApplication(page: Page, query: string) {
  await answers(
    page,
    /\/api\/v1\/applications\?.*sort=activity/,
    await call(page, "/applications?" + query),
  );
  await page.reload();
}

/** Record a message without its text on a sent application old enough for a reminder. */
async function message(page: Page, days: number) {
  await go(page, "today");
  const {
    items: [app],
  } = await call(
    page,
    "/applications?stage=applied&company=Kestrel%20Robotics",
  );
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    reply: { kind: "other", date: localDay(days) },
  });
  return app;
}

/** The first question on Street, and the record it names. */
async function newsFrom(page: Page) {
  await go(page, "today");
  const { items } = await call(
    page,
    "/applications?sort=activity&stage=applied",
  );
  const app = items.find(
    (item: { news_due: boolean; reminder: string | null }) =>
      item.news_due && !item.reminder,
  );
  await expect(note(page)).toContainText(`Any news from ${app.job.company}?`);
  return app;
}

test("Nothing yet leaves the quiet days alone and hides the question for a week", async ({
  page,
}) => {
  const app = await newsFrom(page);
  await note(page).getByRole("button", { name: "Nothing yet" }).click();
  await expect(note(page)).not.toContainText(
    `Any news from ${app.job.company}?`,
  );
  await page.reload();
  await expect(note(page)).toContainText("Any news from");
  expect(await call(page, `/applications/${app.id}`)).toMatchObject({
    news_on: localDay(7),
    news_due: false,
    quiet_days: app.quiet_days,
    replies: [],
  });
});

for (const answer of ["They want to talk", "They said no"])
  test(`Street records “${answer}” with the Desk questions and Undo`, async ({
    page,
  }) => {
    const app = await newsFrom(page);
    await note(page).getByRole("button", { name: answer }).click();
    const ask = page.getByRole("dialog");
    const invited = answer === "They want to talk";
    if (invited) {
      await ask
        .getByRole("textbox", { name: "Day of the interview" })
        .fill("7 January 2031");
      await ask.getByLabel("Time").fill("9.30");
    }
    await ask.getByRole("button", { name: /^(Stamp it|Close it)$/ }).click();
    await expect(ask).toHaveCount(0);
    const read = () => call(page, `/applications/${app.id}`);
    const after = await read();
    expect(after.stage).toBe(invited ? "interview" : "closed");
    if (invited)
      expect(after.replies[0].interview).toMatchObject({
        day: "2031-01-07",
        time: "09:30",
      });
    else expect(after.outcome).toBe("rejected");
    await page.getByRole("button", { name: "Undo" }).click();
    await expect(note(page)).toContainText(`Any news from ${app.job.company}?`);
    expect(await read()).toMatchObject({ stage: "applied", replies: [] });
  });

test("Street cannot replace a decision made in another window", async ({
  page,
}) => {
  const app = await newsFrom(page);
  await note(page).getByRole("button", { name: "They said no" }).click();
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    stage: "closed",
    outcome: "not_pursued",
  });
  const ask = page.getByRole("dialog");
  await ask.getByRole("button", { name: "Close it" }).click();
  await expect(ask).toContainText("This application changed somewhere else");
  expect(await call(page, `/applications/${app.id}`)).toMatchObject({
    stage: "closed",
    outcome: "not_pursued",
    replies: [],
  });
});

test("Street shows a dated way to Notes even when the reply has no text", async ({
  page,
}) => {
  const app = await message(page, -1);
  await onlyApplication(page, "job_id=" + app.job_id);
  await expect(note(page)).toHaveText("Nothing scheduled today");
  const notes = standing(page).getByRole("link", { name: /Open Notes/ });
  await expect(standing(page)).toContainText(app.job.company);
  await expect(standing(page)).toContainText(/\d+ [A-Z][a-z]+/);
  await notes.click();
  await expect(section(page, "Notes and history")).toContainText(
    "They wrote to you",
  );
  await page.goBack();
  await expect(notes).toBeVisible();
  await expect(note(page)).toHaveText("Nothing scheduled today");
});

test("Street respects a wait after a message", async ({ page }) => {
  const app = await message(page, -35);
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Wait 14 more days" }).click();
  await expect(page.getByText(/can wait until/)).toBeVisible();
  await go(page, "today");
  await onlyApplication(page, "job_id=" + app.job_id);
  await expect(note(page)).toHaveText("Nothing scheduled today");
  await expect(standing(page)).toContainText(app.job.company);
  await expect(
    standing(page).getByRole("link", { name: /Open Notes/ }),
  ).toHaveCount(0);
});

test("an invitation without a time leaves the day unscheduled", async ({
  page,
}) => {
  await go(page, "today");
  await onlyApplication(page, "stage=interview&company=Alpine%20Research");
  await expect(standing(page)).toContainText("Invited");
  await expect(note(page)).toHaveText("Nothing scheduled today");
});

test("Street says what needs the person today, what is new and how the applications stand", async ({
  page,
}) => {
  await go(page, "today");
  await expect(page).toHaveTitle("Street · Chai");
  await settled(page);
  const all = await call(page, "/applications?sort=activity&limit=200");
  const ready = await call(
    page,
    "/applications?stage=ready&sort=deadline&limit=1",
  );
  const quiet = await call(page, "/applications?needs=close&limit=1");
  const jobs = await call(page, "/jobs?triage=new&limit=1");
  expect(ready.total).toBeGreaterThan(5);

  // One thing for all that is ready: it starts with the first one due. One
  // main button on the page.
  const first = ready.items[0];
  await expect(note(page)).toContainText(
    `Send ${ready.total} finished applicationsStart with ${first.job.company}, was due on `,
  );
  await expect(page.locator("#content .ch-btn.main")).toHaveText([
    "Open the first",
  ]);
  // One thing for all that has been quiet for long.
  await expect(note(page)).toContainText(
    `${quiet.total} are quiet for 45 days or more`,
  );
  await expect(
    note(page).getByRole("link", { name: /^Go through them:/ }),
  ).toHaveAttribute("href", "#applications?stage=applied&waiting=1");

  // Beside it, the first ten open applications in building order.
  const counts = all.stage_counts;
  const open =
    counts.shortlisted + counts.applied + counts.interview + counts.offer;
  await expect(standing(page).locator(".standing strong")).toHaveText(
    all.items
      .filter((app: { stage: string }) => app.stage !== "closed")
      .slice(0, 10)
      .map((app: { job: { company: string } }) => app.job.company),
  );
  const list = standing(page).getByRole("link", {
    name: `All ${open} open applications`,
  });
  await expect(list).toHaveAttribute("href", "#applications");

  // New jobs: without a verdict the first two of Jobs, each with its age,
  // how many there are and that chai can check them.
  await expect(ads(page)).toHaveCount(2);
  await expect(ads(page).first()).toContainText(/(Posted|Found) /);
  await expect(
    paper(page).getByRole("link", { name: "See how" }),
  ).toHaveAttribute("href", "#settings?section=preparation");
  await fitsViewport(page);

  await note(page)
    .getByRole("link", { name: /^Open the first: Send/ })
    .click();
  await expect(page).toHaveURL(new RegExp(`#applications/${first.id}$`));
  await call(page, `/applications/${first.id}`, "PATCH", {
    expected_version: first.version,
    priority: 5,
  });
  await go(page, "today");
  await expect(standing(page).locator(".ch-lamp").first()).toHaveText("Ready");
  await paper(page)
    .getByRole("link", { name: `Read all ${jobs.total}` })
    .click();
  await expect(page).toHaveURL(/#jobs$/);
});

/** The street and the applications that should be on it. */
async function openStreet(page: Page) {
  await go(page, "today");
  await settled(page);
  const all = await call(page, "/applications?sort=activity&limit=200");
  const shown = all.items.filter(
    (app: { on_street: boolean }) => app.on_street,
  );
  return { street: lots(page), shown, closed: all.total - shown.length };
}

test("every application on the street has its own building and sign, most recent activity first", async ({
  page,
}) => {
  const { street, shown } = await openStreet(page);
  await expect(street).toHaveCount(shown.length + 2);
  await expect(street.first()).toHaveAccessibleName("Chai house, today");
  await expect(street.first()).toHaveAttribute("aria-pressed", "true");
  for (const [index, app] of shown.entries()) {
    const sign = `${app.job.title} - ${app.job.company}`;
    const lot = street.nth(index + 1);
    // A screen reader hears the sign once, and then how it stands.
    expect((await lot.getAttribute("aria-label"))!.split(sign)).toEqual([
      "",
      expect.stringMatching(/^, .+\. .+/),
    ]);
    await expect(lot.locator(".name")).toHaveText(sign);
    await expect(lot.locator(".name")).toBeVisible({ visible: !isPhone(page) });
  }
  // Every building of this page stands on whole pixels, at 4x or 2x.
  const scale = isPhone(page) ? 2 : 4;
  const sizes = await section(page, "Your street")
    .locator(".lot > img")
    .evaluateAll((images: HTMLImageElement[]) =>
      images.map((image) => image.clientWidth / 60),
    );
  expect(new Set(sizes)).toEqual(new Set([scale]));
});

test("a change refreshes a building in place until Street opens again", async ({
  page,
}) => {
  await page.clock.install();
  const { street, shown } = await openStreet(page);
  const position = shown.findIndex(
    (app: { stage: string }, i: number) => i > 0 && app.stage === "applied",
  );
  const app = shown[position];
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    reply: { kind: "interview" },
  });
  await poll(page);
  await expect(street.nth(position + 1)).toHaveAccessibleName(/, interview\./);
  await go(page, "jobs");
  await go(page, "today");
  await expect(lots(page).nth(1).locator(".name")).toHaveText(
    `${app.job.title} - ${app.job.company}`,
  );
  await expect(standing(page).locator(".ch-mark.interview").first()).toHaveText(
    "Interview",
  );
});

test("the street starts at the first buildings and the page fits the window", async ({
  page,
}) => {
  const { street, shown } = await openStreet(page);
  await fitsViewport(page);
  const there = isPhone(page) ? 2 : 5;
  expect(shown.length).toBeGreaterThan(there);
  await expect(street.nth(there)).toBeInViewport({ ratio: 0.99 });
  await expect(street.nth(there + 1)).not.toBeInViewport({ ratio: 0.99 });
  // A long street says nothing about itself above it.
  await expect(page.locator(".ch-line")).toHaveCount(0);
});

test("the falling snow does not move the page under somebody who scrolls", async ({
  page,
}) => {
  await openStreet(page);
  await settled(page);
  const top = await page.evaluate(async () => {
    // Only its first step can move the page, so the snow starts anew.
    const snow = document.querySelector(".air > i")!;
    snow.replaceWith(snow.cloneNode());
    const late = document
      .querySelector("#content")!
      .appendChild(document.createElement("p"));
    scrollTo(0, 100);
    // It takes a step every 0.4 seconds. What is read here could hide the move.
    const end = performance.now() + 600;
    while (performance.now() < end) {
      late.textContent += "x ";
      await new Promise(requestAnimationFrame);
    }
    late.remove();
    return scrollY;
  });
  expect(top).toBe(100);
});

test("walking along the street brings the later buildings, then the first again", async ({
  page,
}) => {
  const { street } = await openStreet(page);
  const walk = page.getByRole("button", { name: "Walk along the street" });
  const there = isPhone(page) ? 2 : 5;
  const atEnd = () =>
    page
      .locator(".walkway")
      .evaluate(
        (way) => way.scrollLeft + way.clientWidth >= way.scrollWidth - 1,
      );
  await expect(street.first()).toBeInViewport();
  await walk.click();
  await expect(street.first()).not.toBeInViewport();
  await arrived(page);
  await expect(street.nth(there + 1)).toBeInViewport({ ratio: 0.99 });
  while (!(await atEnd())) {
    await walk.click();
    await arrived(page);
  }
  await expect(street.last()).toBeInViewport();
  await walk.click();
  await expect(street.first()).toBeInViewport();
});

test("the scenery scrolls with the houses, as far as the person at the last one", async ({
  page,
}) => {
  await go(page, "today");
  const { items } = await call(page, "/applications?sort=activity&limit=200");
  const shown = items
    .filter((app: { on_street: boolean }) => app.on_street)
    .slice(0, 9);
  await answers(page, /\/api\/v1\/applications\?.*sort=activity/, {
    items: shown,
  });
  await page.reload();
  await expect(lots(page)).toHaveCount(10);
  await lots(page).last().click();
  await standsAt(page, 9);
  const way = page.locator(".walkway");
  const scenery = page.locator(".scenery");
  // Safari paints a local background again at each step of a swipe.
  await expect(way).toHaveCSS("background-attachment", "scroll");
  // With a position it would hide the snow.
  await expect(scenery).toHaveCSS("position", "static");
  await expect(scenery).toHaveCSS(
    "background-image",
    /background-(dawn|day)\.png/,
  );
  await way.evaluate((street) => (street.scrollLeft = street.scrollWidth));
  await arrived(page);
  const hills = (await scenery.boundingBox())!;
  const first = (await lots(page).first().boundingBox())!;
  const you = (await person(page).boundingBox())!;
  expect(hills.x).toBe(first.x);
  expect(hills.x).toBeLessThan(0);
  expect(hills.x + hills.width).toBe(you.x + you.width);
  expect(hills.x + hills.width).toBe(page.viewportSize()!.width);
});

test("the last building opens the closed applications", async ({ page }) => {
  const { street, closed } = await openStreet(page);
  // Closed ones leave after a week; they stand round the corner, in the list.
  expect(closed).toBeGreaterThan(0);
  await expect(street.last()).toHaveAccessibleName(
    `Round the corner: ${closed} closed`,
  );
  await street.last().click();
  await expect(page).toHaveURL(/#applications\?stage=closed$/);
});

test("cats are on the street, are in nobody's way and hold still when asked", async ({
  page,
}) => {
  await page.addInitScript(() => (Math.random = () => 0.1));
  await go(page, "today");
  await settled(page);
  const cats = page.locator(".puss");
  await expect(cats).toHaveCount(3);
  const doing = () =>
    cats.evaluateAll((all) => all.map((one) => one.className));
  const before = await doing();
  await page.reload();
  await expect(cats).toHaveCount(3);
  expect(await doing()).toEqual(before);

  // They are no part of the page for a screen reader, and take no click.
  await expect(page.locator(".cats")).toHaveAttribute("aria-hidden", "true");
  await expect(page.locator(".cats")).toHaveCSS("pointer-events", "none");
  for (const one of await cats.all())
    await expect(one).toHaveCSS("pointer-events", "none");
  // The street is as long as its lots, also with a cat at its end.
  await cats.first().evaluate((one) => {
    const lots = one.closest(".row")!.querySelectorAll(".lot").length;
    one.style.setProperty("--x", String(lots * 60 - 4));
  });
  const { lots: wide, all } = await page
    .locator(".walkway")
    .evaluate((street) => ({
      lots: [...street.querySelectorAll<HTMLElement>(".lot")].reduce(
        (sum, lot) => sum + lot.offsetWidth,
        0,
      ),
      all: street.scrollWidth,
    }));
  expect(all).toBe(Math.max(wide, page.viewportSize()!.width));

  // The films of the buildings are as they were without cats.
  await expect(lots(page).first().locator(".reel > img")).toHaveCSS(
    "animation-delay",
    "0s",
  );

  // Back from another page, where the building they went to is.
  await go(page, "jobs");
  const { items } = await call(page, "/applications?sort=activity&limit=200");
  const last = items.findLast((app: { on_street: boolean }) => app.on_street);
  await go(page, `today?building=${last.id}`);
  await expect(cats).toHaveCount(3);
  await expect
    .poll(async () => {
      const seen = await Promise.all(
        (await cats.all()).map((one) => one.boundingBox()),
      );
      return seen.some(
        (box) => box!.x >= 0 && box!.x < page.viewportSize()!.width,
      );
    })
    .toBe(true);
  await go(page, "today");
  await page.reload();
  await expect(cats).toHaveCount(3);

  // What one does ends, and it goes on to the next.
  await cats.first().evaluate((one) => one.getAnimations()[0].finish());
  await expect.poll(doing).not.toEqual(before);

  // An open question stops them where they are.
  await page.keyboard.press("n");
  await expect(page.getByRole("dialog", { name: "Add a job" })).toBeVisible();
  for (const one of await cats.all())
    await expect(one).toHaveCSS("animation-play-state", "paused");

  // Still: they rest at their places.
  await page.evaluate(() => localStorage.setItem("chai-motion", "still"));
  await page.reload();
  await expect(cats).toHaveCount(3);
  expect(await doing()).toEqual(before);
  for (const part of [cats, cats.locator("img")])
    for (const one of await part.all())
      await expect(one).toHaveCSS("animation-name", "none");
});

test("nothing breaks when somebody leaves the street before the cats are there", async ({
  page,
}) => {
  // React takes an effect back a moment after its page is gone. Here a frame
  // comes in between each time.
  await page.addInitScript(() => {
    const soon = window.requestAnimationFrame;
    window.cancelAnimationFrame = () => undefined;
    window.requestAnimationFrame = (then) =>
      soon(() => setTimeout(then, 1000, performance.now()));
  });
  await go(page, "today");
  await expect(page.locator(".cats")).toBeAttached();
  await expect(page.locator(".puss")).toHaveCount(0);
  const late = page.evaluate(
    () => new Promise((done) => requestAnimationFrame(done)),
  );
  await go(page, "jobs");
  await expect(page.locator(".cats")).toHaveCount(0);
  await late;
});

test("a cat on the pavement goes step by step, however wide the window is", async ({
  page,
}) => {
  await page.addInitScript(() => (Math.random = () => 0.2));
  await page.setViewportSize({ width: 1425, height: 900 });
  await go(page, "today");
  await settled(page);
  const cats = page.locator(".puss");
  await expect(cats).toHaveCount(3);
  const walks = page.locator(".puss.street.goes");
  // Let them do one thing after the other, until one walks there.
  await expect
    .poll(async () => {
      if (await walks.count()) return true;
      await cats.evaluateAll((all) =>
        all.forEach((one) => one.getAnimations()[0]?.finish()),
      );
      return false;
    })
    .toBe(true);
  await expect(walks.first()).toHaveCSS(
    "animation-timing-function",
    /^steps\(\d+\)$/,
  );
});

test("a building someone goes to says what stands there, and the way to its desk", async ({
  page,
}) => {
  await go(page, "today");
  await settled(page);
  const { items } = await call(page, "/applications?sort=activity&limit=200");
  const shown = items.filter((app: { on_street: boolean }) => app.on_street);
  const sign = note(page).getByRole("heading");
  await standsAt(page, 0);

  // With the keyboard: the note changes at once, the person walks there.
  const first = lots(page).nth(1);
  await first.focus();
  await page.keyboard.press("Enter");
  await expect(sign).toHaveText(shown[0].job.company);
  await expect(first).toBeFocused();
  await expect(first).toHaveAttribute("aria-pressed", "true");
  await expect(note(page)).toContainText(
    `${shown[0].job.title}. ${shown[0].job.location}.`,
  );
  await expect(page.locator("#content .ch-btn.main")).toHaveText(["Open Desk"]);
  await standsAt(page, 1);

  // Called back on the way, they turn round. The address keeps the building.
  await lots(page).nth(3).click();
  await lots(page).nth(2).click();
  await expect(sign).toHaveText(shown[1].job.company);
  await expect(page).toHaveURL(new RegExp(`#today\\?building=${shown[1].id}$`));
  await standsAt(page, 2);
  await page.reload();
  await expect(sign).toHaveText(shown[1].job.company);
  await standsAt(page, 2);

  await page.goto("about:blank");
  await go(page, `today?building=${shown.at(-1).id}`);
  await expect(sign).toHaveText(shown.at(-1).job.company);
  await expect(lots(page).nth(shown.length)).toBeInViewport();

  // Back to today, with the button and with the tea house.
  await note(page).getByRole("button", { name: "Back to today" }).click();
  await expect(sign).toHaveText("Left to do");
  await expect(lots(page).first()).toBeFocused();
  await expect(page).toHaveURL(/#today$/);
  await lots(page).nth(1).click();
  await lots(page).first().click();
  await expect(sign).toHaveText("Left to do");
  await standsAt(page, 0);
  // The last one: the street brings all of the person into the window.
  await lots(page).nth(shown.length).click();
  await standsAt(page, shown.length);
  await expect(person(page)).toBeInViewport({ ratio: 1 });

  const sent = shown.findIndex(
    (app: { stage: string }) => app.stage === "applied",
  );
  await lots(page)
    .nth(sent + 1)
    .click();
  await expect(note(page)).toContainText(
    "AppliedOne light on. They have your papers.",
  );

  // An interview: only a brief that was written can be read.
  const talk = shown.findIndex(
    (app: { stage: string }) => app.stage === "interview",
  );
  await lots(page)
    .nth(talk + 1)
    .click();
  await expect(note(page)).toContainText("Door open. They want to talk.");
  await settled(page);
  await expect(page.getByText("Read the brief")).toHaveCount(0);
  await page.route("**/timeline?*", (route) =>
    route.fulfill({
      json: {
        items: [{ id: "n", note: { body: "Interview brief: the team.\n…" } }],
        total: 1,
      },
    }),
  );
  await page.reload();
  await expect(page.locator("#content .ch-btn.main")).toHaveText([
    "Read the brief",
  ]);
  await note(page).getByRole("link", { name: "Open Desk" }).click();
  await expect(page).toHaveURL(new RegExp(`#applications/${shown[talk].id}$`));
});

test("a building that is gone from the street leaves today on the note", async ({
  page,
}) => {
  await go(page, "today?building=gone");
  await expect(note(page).getByRole("heading")).toHaveText("Left to do");
  await expect(lots(page).first()).toHaveAttribute("aria-pressed", "true");
});

test("whoever was chosen walks the street, and stands at the door of the job they took", async ({
  page,
}) => {
  // The first building is of a job that was taken.
  await page.route(/\/api\/v1\/applications\?/, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    if (body.items.length)
      Object.assign(body.items[0], {
        stage: "closed",
        outcome: "accepted",
        on_street: true,
      });
    return route.fulfill({ response, json: body });
  });
  await go(page, "today");
  await settled(page);
  const walks = person(page).locator("img");
  await expect(walks).toHaveAttribute("src", /\/person-(day|dawn)\.png$/);
  const door = page.locator(".at-door");
  // The picture of the building has the red hat at the door.
  await expect(door).toHaveCount(0);

  await page.evaluate(() => localStorage.setItem("chai-you", "bob"));
  await page.reload();
  await settled(page);
  for (const one of [walks, door])
    await expect(one).toHaveAttribute("src", /\/person-bob-(day|dawn)\.png$/);
  await expect(walks).toHaveCSS("animation-name", "none");
  // The light of the door hides the red hat behind them.
  await expect(door).toHaveCSS("background-image", /^linear-gradient\(/);
  // On the ground before the building, and inside its lot.
  const lot = (await lots(page).filter({ has: door }).boundingBox())!;
  const box = (await door.boundingBox())!;
  expect((box.y - lot.y) / lot.height).toBeCloseTo(66 / 104, 2);
  expect(box.height / lot.height).toBeCloseTo(24 / 104, 2);
  expect(box.x).toBeGreaterThan(lot.x);
  expect(box.x + box.width).toBeLessThan(lot.x + lot.width);
});

test("the street follows the light that was chosen, and stands still when asked", async ({
  page,
}) => {
  await page.clock.setFixedTime(new Date(2026, 11, 22, 12, 0));
  await go(page, "today");
  await settled(page);
  const light = page.locator(".walkway");
  await expect(light).toHaveClass("walkway day");
  // In the evening the lamps are on, also when chai was only in the background.
  await page.clock.setFixedTime(new Date(2026, 11, 22, 17, 0));
  await page.evaluate(() =>
    document.dispatchEvent(new Event("visibilitychange")),
  );
  await expect(light).toHaveClass("walkway dawn");
  await page.evaluate(() => localStorage.setItem("chai-street", "day"));
  await page.evaluate(() => localStorage.setItem("chai-motion", "still"));
  await page.reload();
  await settled(page);
  await expect(light).toHaveClass("walkway day");
  const film = page.locator(".str .reel > img").first();
  await expect(film).toHaveCSS("animation-name", "none");
  // Nor does the person walk: they are there.
  await lots(page).nth(2).click();
  await expect(person(page)).not.toHaveClass(/walks/);
  expect(await person(page).evaluate((you) => you.getAnimations().length)).toBe(
    0,
  );
  await standsAt(page, 2);
});

test("the words of a sign slide where they are too long, each from its own place", async ({
  page,
}) => {
  test.skip(isPhone(page), "A phone shows no signs.");
  await go(page, "today");
  await settled(page);
  const signs = page.locator(".lot .slides > span");
  const read = () =>
    signs.evaluateAll((all) =>
      all.slice(0, 3).map((sign) => {
        const [slide] = sign.getAnimations();
        const { duration, delay } = slide.effect!.getTiming();
        slide.pause();
        // The end of its second way there, which is after any start.
        slide.currentTime = delay! + 3 * Number(duration);
        const inner = sign.getBoundingClientRect();
        const outer = sign.parentElement!.getBoundingClientRect();
        return {
          start: -delay! / Number(duration),
          left: Math.round(inner.left - outer.left),
          right: Math.round(outer.right - inner.right),
        };
      }),
    );
  // The first ones: a sign out of sight is not drawn.
  const [short, long] = [
    { title: "Cook", company: "Bar" },
    { title: "Forward deployed engineer, robotics", company: "Isar Robotics" },
  ];
  await page.route("**/api/v1/applications?*", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    const rows = body.items.filter((app: any) => app.on_street);
    for (const [index, job] of [short, long, long].entries())
      if (rows[index]) Object.assign(rows[index].job, job);
    return route.fulfill({ response, json: body });
  });
  await page.reload();
  await settled(page);
  await expect(signs.first()).toHaveText("Cook - Bar");
  const [first, second, third] = await read();
  // The edge and the space beside the words are 13 px, on both sides.
  expect([first.left, first.right]).toEqual([13, 13]);
  expect(second.left).toBeLessThan(-100);
  expect(second.right).toBe(13);
  expect(second.start).not.toBe(third.start);

  // It waits while somebody points at it, and does not move when nothing may.
  await page.reload();
  await settled(page);
  await lots(page).nth(2).hover();
  await expect(signs.nth(1)).toHaveCSS("animation-play-state", "paused");
  await expect(signs.first()).toHaveCSS("animation-play-state", "running");
  await page.evaluate(() => localStorage.setItem("chai-motion", "still"));
  await page.reload();
  await settled(page);
  await expect(signs).toHaveCount(0);
  await expect(lots(page).nth(2).locator(".name")).toHaveText("Isar Robotics");
  await expect(lots(page).nth(2)).toHaveAccessibleName(
    /^Forward deployed engineer, robotics - Isar Robotics, /,
  );
});

/** Load Street anew, as a person who opens it in the morning. */
async function openToday(page: Page) {
  await page.goto("about:blank");
  await go(page, "today");
  await settled(page);
}

test("once jobs are checked, the paper shows those that fit and why", async ({
  page,
}) => {
  await go(page, "today");
  const made = await judgedJobs(page);
  await job(page, "Archive clerk", {
    metadata: { date_posted: localDay(-20) },
  });
  const { counts } = await call(
    page,
    "/jobs?triage=new&limit=1&include_counts=true",
  );
  const { relevant, unchecked } = counts.verdicts;
  expect(relevant).toBe(2);
  await openToday(page);
  const found = ads(page);
  // Fits, then Maybe; what does not fit is not there.
  await expect(found).toHaveCount(2);
  await expect(paper(page)).toContainText("Checked by Claude laptop.");
  await expect(found.filter({ hasText: "Claude laptop" })).toHaveCount(0);
  await expect(found.first()).toContainText(made.office.title);
  await expect(found.first()).toContainText("Hausverwaltung Rheinblick, Bonn");
  await expect(found.first()).toContainText(
    "FitsOffice work in Bonn for exactly the 25 hours",
  );
  await expect(found.first()).toContainText("Posted 3 days ago");
  await expect(found.nth(1)).toContainText("MaybeCustomer service in Bonn");
  await expect(page.getByText("Chai can check new jobs")).toHaveCount(0);
  await expect(paper(page)).toContainText(
    `${unchecked - 2} ads are waiting for a first check. 1 ad over 14 days old stays unchecked.`,
  );
  await fitsViewport(page);

  await paper(page)
    .getByRole("link", { name: `Read all ${relevant}` })
    .click();
  const rows = page.locator("[data-job]");
  await expect(rows).toHaveCount(relevant);
  // Jobs says how old the ads are, and the open job when chai found it.
  await expect(rows.filter({ hasText: made.office.title })).toContainText(
    "Posted 3 days ago",
  );
  await go(page, `jobs?job=${made.office.id}`);
  await expect(page.locator("article").first()).toContainText(
    "Posted 3 days ago. Found today.",
  );
});

test("Street and Jobs name the other checker with the reason it gave", async ({
  page,
}) => {
  await go(page, "today");
  const made = await judgedJobs(page);
  await page.route(
    (url) => url.pathname === "/api/v1/jobs",
    async (route) => {
      const response = await route.fetch();
      const json = await response.json();
      for (const job of json.items) {
        if (!job.verdict) continue;
        job.verdict.judged_by = "agent:chai";
        job.verdict.model =
          job.id === made.reception.id ? "claude default" : "codex default";
      }
      await route.fulfill({ json });
    },
  );
  await openToday(page);
  /** Only the second reason names its checker in the row. */
  async function checkNames(list: Locator) {
    await expect(list).toContainText("Checked by Codex unless noted.");
    const reasons = list.locator(".ch-verdict");
    await expect(reasons.first()).not.toContainText("Codex");
    await expect(reasons.nth(1)).toContainText("(Claude Code)");
  }
  await checkNames(paper(page));
  await paper(page).getByRole("link", { name: "Read all 2" }).click();
  await checkNames(page.getByRole("group", { name: "Jobs", exact: true }));
});

for (const cached of ["unjudged", "judged"]) {
  for (const group of ["relevant", "unchecked"]) {
    test(`Street leads to the first ${group} job after a visit with ${cached} jobs`, async ({
      page,
    }) => {
      await go(page, "settings");
      const {
        items: [first, , third],
      } = await call(page, "/jobs?triage=new&sort=newest&limit=3");
      const maybe = {
        verdict: "maybe" as const,
        reason: "The ad does not mention hours.",
      };
      if (cached === "judged") await judge(page, [{ job: third, ...maybe }]);
      await go(page, `jobs?verdict=${group}`);
      await settled(page);
      // A first or second verdict changes which job leads the destination list.
      const job = cached === "unjudged" && group === "relevant" ? third : first;
      await judge(page, [{ job, ...maybe }]);
      await go(page, "today");
      const { items, total } = await call(
        page,
        `/jobs?triage=new&verdict=${group}&sort=best`,
      );
      await expect(paper(page).locator(".ch-verdict").first()).toBeVisible();
      const counts = Promise.withResolvers<void>();
      const list = Promise.withResolvers<void>();
      await page.route(
        "**/api/v1/jobs?*include_counts=true*",
        async (route) => {
          const query = new URL(route.request().url()).searchParams;
          await (query.get("limit") === "1" ? counts : list).promise;
          await route.continue();
        },
      );
      if (group === "unchecked")
        await page.evaluate(() => {
          location.hash = "#jobs?verdict=unchecked";
        });
      else
        await paper(page)
          .getByRole("link", { name: total === 1 ? "Read it" : /^Read all/ })
          .click();
      const rows = page.locator("[data-job]");
      const detail = page.locator("#job-title");
      try {
        for (const read of [counts, list]) {
          if (read === list)
            await expect(
              page.getByRole("tablist", { name: "New jobs" }),
            ).toBeVisible();
          await expect(page.getByText("Loading your jobs.")).toBeVisible();
          await expect(rows).toHaveCount(0);
          await page.keyboard.press("Enter");
          await expect(detail).toHaveCount(0);
          await expect(page).not.toHaveURL(/job=/);
          read.resolve();
        }
      } finally {
        counts.resolve();
        list.resolve();
      }
      await expect(rows).toHaveCount(total);
      await expect(
        page
          .getByRole("tablist", { name: "New jobs" })
          .getByRole("tab", { selected: true }),
      ).toHaveText(
        `${total} ${group === "relevant" ? "Worth a look" : "Not checked"}`,
      );
      const leading = rows.first().getByRole("link").first();
      await expect(leading).toHaveText(items[0].title);
      await leading.focus();
      await page.keyboard.press("Enter");
      await expect(detail).toHaveText(items[0].title);
      await expect(page).toHaveURL(new RegExp(`job=${items[0].id}`));
      await page.goBack();
      await expect(leading).toBeFocused();
    });
  }
}

for (const blocked of ["neither", "counts", "list"]) {
  test(`opening the new jobs from Street offline with ${blocked} blocked`, async ({
    page,
    context,
  }) => {
    await go(page, "settings");
    const {
      items: [first, second],
    } = await call(page, "/jobs?triage=new&limit=2");
    const maybe = {
      verdict: "maybe" as const,
      reason: "The hours are unclear.",
    };
    await judge(page, [{ job: second, ...maybe }]);
    await go(page, "jobs");
    await settled(page);
    const rows = page.locator("[data-job]");
    await expect(rows).toHaveCount(1);
    await judge(page, [{ job: first, ...maybe }]);
    await go(page, "today");
    await settled(page);

    // Let the test server answer local reads despite the browser's offline flag.
    const reads = "**/api/v1/jobs?*include_counts=true*";
    await page.route(reads, async (route) => {
      const query = new URL(route.request().url()).searchParams;
      const read = query.get("limit") === "1" ? "counts" : "list";
      if (read === blocked) return route.abort();
      await route.fulfill({ response: await route.fetch() });
    });
    await context.setOffline(true);
    await expect.poll(() => page.evaluate(() => navigator.onLine)).toBe(false);
    await paper(page).getByRole("link", { name: "Read all 2" }).click();
    const retry = page.getByRole("button", { name: "Try again" });
    if (blocked === "neither") {
      await expect(rows).toHaveCount(2);
      await expect(rows.first()).toContainText(first.title);
      await rows.first().getByRole("link").first().focus();
      await page.keyboard.press("d");
      await expect(page.getByRole("alert")).toContainText(
        "Chai did not answer.",
      );
    } else {
      await expect(retry).toBeVisible({ timeout: 10000 });
      await expect(page.getByText("Loading your jobs.")).toHaveCount(0);
      await expect(rows).toHaveCount(0);
      await expect(page.locator("#job-title")).toHaveCount(0);
    }
    await page.unroute(reads);
    await context.setOffline(false);
    if (blocked !== "neither") await retry.click();
    await expect(retry).toBeHidden();
    await expect(rows).toHaveCount(2);
    await expect(rows.first()).toContainText(first.title);
    expect((await call(page, `/jobs/${first.id}`)).triage).toBe("new");
  });
}

test("a first verdict during the read of all new jobs switches the paper to what is worth a look", async ({
  page,
}) => {
  await go(page, "jobs");
  await settled(page);
  const {
    items: [job],
  } = await call(page, "/jobs?triage=new&limit=1");
  await page.route(
    // The read of all new jobs names no group.
    (url) =>
      url.pathname === "/api/v1/jobs" &&
      url.searchParams.get("sort") === "best" &&
      !url.searchParams.has("verdict"),
    async (route) => {
      await judge(page, [
        { job, verdict: "maybe", reason: "The hours are unclear." },
      ]);
      await route.continue();
    },
    { times: 1 },
  );
  await go(page, "today");
  await expect(
    paper(page).getByRole("link", { name: "Read it" }),
  ).toBeVisible();
  await expect(ads(page)).toHaveCount(1);
  await expect(ads(page).locator(".ch-verdict")).toHaveCount(1);
  await expect(page.getByText("Chai can check new jobs")).toHaveCount(0);
});

test("a failed count of the ones since yesterday leaves the ads and can be retried", async ({
  page,
}) => {
  await page.route(
    "**/api/v1/jobs?*created_since*",
    (route) => route.fulfill({ status: 422, json: { detail: "Unavailable" } }),
    { times: 1 },
  );
  await go(page, "today");
  const retry = page.getByRole("button", { name: "Try again" });
  await expect(retry).toBeVisible();
  await expect(ads(page)).toHaveCount(2);
  const retried = page.waitForResponse("**/api/v1/jobs?*created_since*");
  await retry.click();
  expect((await retried).ok()).toBe(true);
  await expect(retry).toBeHidden();
});

test("days follow local midnight and a clock change while away", async ({
  page,
}) => {
  const before = new Date();
  before.setHours(23, 59, 45, 0);
  await page.clock.install({ time: before });
  await go(page, "today");
  await make(page, "Midnight", { deadline: localDay(2) });
  await openToday(page);
  const due = note(page).locator(".ch-row", { hasText: "Midnight" });
  await expect(due).toContainText("Due on ");
  await page.clock.fastForward(16000);
  await expect(due).toContainText("Due tomorrow");
  before.setDate(before.getDate() + 2);
  await page.clock.setSystemTime(before);
  await page.evaluate(() =>
    document.dispatchEvent(new Event("visibilitychange")),
  );
  await expect(due).toContainText("Due today");
  await page.clock.fastForward(16000);
  await expect(due).toContainText("Was due yesterday");
});

test("when only hidden jobs remain, the paper shows their count", async ({
  page,
}) => {
  await go(page, "today");
  await judgedJobs(page);
  await leaveOnlyHidden(page);
  await openToday(page);
  await expect(paper(page)).toContainText("2 jobs are hidden.");
  await expect(paper(page)).not.toContainText("fit what you look for");
  await expect(paper(page)).not.toContainText("checked before");
});

test("answers from before a change do not say that none fits, only that the jobs are hidden", async ({
  page,
}) => {
  await go(page, "today");
  const made = await judgedJobs(page);
  const warehouse = await call(page, `/jobs/${made.warehouse.id}`);
  await call(page, `/jobs/${warehouse.id}`, "PATCH", {
    expected_version: warehouse.version,
    posting: "You work daytime shifts only, Monday to Thursday.",
  });
  await openToday(page);
  await expect(paper(page)).toContainText(
    "1 hidden job was checked before the ad, your search, your profile or chai changed.",
  );
  await leaveOnlyHidden(page);
  await openToday(page);
  const none = paper(page);
  await expect(none).toContainText("2 jobs are hidden.");
  await expect(none).not.toContainText("fit what you look for");
  await expect(ads(page)).toHaveCount(0);
  await expect(none).not.toContainText("waiting for a first check");
  await expect(none.getByRole("link")).toHaveText([
    "See why",
    "Change what I look for",
  ]);
  await expect(none).toContainText("1 hidden job was checked before");
  await fitsViewport(page);
  await outdate(page);
  await openToday(page);
  await expect(none).toContainText(
    "2 hidden jobs were checked before the ad, your search, your profile or chai changed.",
  );
  await none.getByRole("link", { name: "See why" }).click();
  await expect(page.locator("[data-job]")).toHaveCount(2);
  // One that the person kept has the old answer too.
  await call(page, `/jobs/${made.warehouse.id}/keep`, "POST", { kept: true });
  await openToday(page);
  await expect(none).toContainText("You kept it.");
  await expect(none).toContainText("Checked before a change.");
});

/** A new job with its application, due and named as asked. */
async function make(
  page: Page,
  company: string,
  fields: Record<string, unknown> = {},
) {
  const job = await call(page, "/jobs", "POST", {
    title: `Role at ${company}`,
    company,
    location: "Zurich",
    posting: `Role at ${company}.`,
  });
  const started = await call(page, "/applications/batch", "POST", {
    items: [
      { job_id: job.id, required_documents: ["cv", "letter"], ...fields },
    ],
  });
  return started.items[0].result as { id: string };
}

test("an unfinished application due this week names what it still needs", async ({
  page,
}) => {
  await go(page, "today");
  const { id } = await make(page, "Example Labs", { deadline: localDay(0) });
  await page.reload();
  await settled(page);
  const row = note(page).locator(".ch-row", {
    has: page.locator(`a[href="#applications/${id}"]`),
  });
  await expect(row).toContainText(
    "Finish the CV and letter for Example LabsDue today",
  );
  await row.getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`#applications/${id}$`));
});

test("applications quiet for long: from today to the list, closed there and undone", async ({
  page,
}) => {
  await go(page, "today");
  await settled(page);
  const overdue = async () =>
    (await call(page, "/applications?needs=close&limit=1")).total;
  const waiting = await overdue();
  expect(waiting).toBeGreaterThanOrEqual(3);
  await note(page)
    .getByRole("link", { name: /^Go through them:/ })
    .click();
  const rows = page.getByRole("table").locator("tr[data-id]");
  await expect(rows).toHaveCount(waiting);
  const slip = page.locator(".ch-slip.at");
  await page
    .getByRole("button", { name: `Close all ${waiting} as no reply` })
    .click();
  await expect.poll(overdue).toBe(0);
  await slip.getByRole("button", { name: "Undo" }).click();
  await expect.poll(overdue).toBe(waiting);
  await go(page, "today");
  await expect(note(page)).toContainText(
    `${waiting} are quiet for 45 days or more`,
  );
});

test("Street does not say “nothing new” when chai did not look, or could not", async ({
  page,
}) => {
  await answers(page, /\/api\/v1\/jobs\?.*triage=new/, NO_JOBS);
  const sources = {
    enabled: true,
    source_count: 5,
    enabled_sources: 5,
    sources_failing: 0,
    running_tasks: 0,
    queued_tasks: 0,
  };
  for (const [state, words, way] of [
    [{}, "Nothing new. That is all for today.", null],
    [{ running_tasks: 1 }, "Chai is looking right now.", null],
    [
      { sources_failing: 2 },
      "Nothing new so far, but chai could not read 2 of your 5 sources.",
      "See what happened",
    ],
    [
      { enabled_sources: 4 },
      "Nothing new. You paused 1 of your 5 sources.",
      "See where chai looks",
    ],
    [
      { enabled: false },
      "Chai is not looking for new jobs. You paused it.",
      "See where chai looks",
    ],
    [
      { source_count: 0, enabled_sources: 0 },
      "Nothing new. Chai does not know yet where to look for jobs.",
      "Choose where chai looks",
    ],
  ] as const) {
    await answers(page, "**/api/v1/collection", { ...sources, ...state });
    await openToday(page);
    await expect(paper(page)).toContainText(words);
    const link = paper(page).getByRole("link");
    if (way) {
      await expect(link).toHaveText([way]);
      await expect(link).toHaveAttribute("href", "#sources");
    } else await expect(link).toHaveCount(0);
  }
  // Whether every place was checked is not known: nothing claims it.
  await page.route("**/api/v1/collection", (route) =>
    route.fulfill({ status: 422, json: { detail: "Unavailable" } }),
  );
  await openToday(page);
  await expect(paper(page)).toContainText("Could not load this part");
  await expect(paper(page).getByText("Nothing new")).toHaveCount(0);
});

test("a part that could not be read says so and can be tried again; the rest stays", async ({
  page,
}) => {
  const applications = /\/api\/v1\/applications\?.*sort=activity/;
  let broken = true;
  await page.route(applications, (route) =>
    broken
      ? route.fulfill({ status: 422, json: { detail: "Unavailable" } })
      : route.continue(),
  );
  await go(page, "today");
  const failed = note(page);
  await expect(failed).toContainText("Could not load this part");
  // Two parts come from this read: nothing claims that the rest is complete.
  await expect(page.getByText("The rest of the page")).toHaveCount(0);
  await expect(page.getByText("Could not load this part")).toHaveCount(1);
  await expect(page.getByText("Nothing scheduled today")).toHaveCount(0);
  await expect(ads(page)).toHaveCount(2);
  broken = false;
  await failed.getByRole("button", { name: "Try again" }).click();
  await expect(note(page)).toContainText("finished applications");
  await expect(page.getByText("Could not load this part")).toHaveCount(0);

  await page.route(/\/api\/v1\/jobs\?/, (route) =>
    route.fulfill({ status: 422, json: { detail: "Unavailable" } }),
  );
  await page.reload();
  await expect(paper(page)).toContainText(
    "The rest of the page is up to date. Nothing is lost.",
  );
  await expect(note(page)).toContainText("finished applications");
});

test("when chai stops, the street stays, with the line that says from when", async ({
  page,
}) => {
  await page.clock.install();
  await page.goto("about:blank");
  await go(page, "today");
  await expect(note(page)).toContainText("finished applications");
  const old = page.getByText(
    /^Chai does not answer\. This is from (yesterday, )?\d\d:\d\d\./,
  );
  await expect(old).toHaveCount(0);
  await page.route("**/api/v1/**", (route) => route.abort());
  await poll(page);
  await expect(old).toBeVisible();
  await expect(note(page)).toContainText("finished applications");
  await page.unroute("**/api/v1/**");
  await poll(page);
  await expect(old).toHaveCount(0);
});

test("the first steps stay on the street until they are done: two browsers agree", async ({
  page,
  browser,
  baseURL,
}) => {
  await go(page, "today");
  // Take what the person looks for out of the workspace.
  // Jobs and career entries stay, so 2 of 3 are done.
  const preferences = await call(page, "/preferences");
  for (const item of preferences.sections)
    await call(page, `/preferences/${item.section}`, "PUT", {
      expected_version: item.version,
      items: [],
    });

  const other = await browser.newContext({
    baseURL,
    viewport: page.viewportSize()!,
  });
  await other.addCookies(ownerSession());
  const second = await other.newPage();
  followRequests(second);
  const steps = (view: Page) =>
    note(view).locator(".ch-row", { hasText: "Finish the first steps" });
  for (const view of [page, second]) {
    // A new page load reads the workspace again.
    await go(view, "today");
    await settled(view);
    await view.reload();
    await expect(steps(view)).toContainText(
      "2 of 3 done. Next, tell us what you're looking for",
    );
    // Beside applications it is not the first thing.
    await expect(view.locator("#content .ch-btn.main")).toHaveText([
      "Open the first",
    ]);
  }
  // It opens the guide where it stopped; finishing that step is enough.
  await steps(page)
    .getByRole("link", { name: /^Start:/ })
    .click();
  await expect(page).toHaveURL(/#setup\?step=about&ask=work$/);
  await page.getByLabel("In your own words").fill("data engineer");
  await page.getByRole("button", { name: "Go on" }).click();
  await expect(page).toHaveURL(/#setup\?step=about&ask=place$/);

  for (const view of [page, second]) {
    await go(view, "today");
    await settled(view);
    await view.reload();
    await expect(note(view)).toContainText("finished applications");
    await expect(steps(view)).toHaveCount(0);
  }
  await other.close();
});

test("on the first day the note leads through the first steps, and an empty plot waits for the first job", async ({
  page,
}) => {
  await showUpdate(page);
  await answers(page, "**/api/v1/workspace/context", {
    profile: { name: "" },
    preferences: {},
    career: [],
    templates: [],
    counts: { jobs: 0, sources: 0 },
  });
  await answers(page, /\/api\/v1\/applications\?/, { items: [], total: 0 });
  await answers(page, /\/api\/v1\/jobs\?.*triage=new/, NO_JOBS);
  await answers(page, "**/api/v1/collection", { source_count: 0 });
  await go(page, "today");
  await settled(page);
  await expect(note(page).getByRole("heading")).toHaveText(
    "Three steps and chai is ready",
  );
  await expect(page.getByText("Chai 0.1.2 is available.")).toHaveCount(0);
  const steps = note(page).getByRole("listitem");
  await expect(steps).toHaveText([
    "Your CV",
    "What you look for",
    "Where to look",
  ]);
  await expect(steps.first()).toHaveAttribute("aria-current", "step");
  await expect(note(page)).toContainText("0 of 3 done.");
  await expect(note(page)).toContainText(
    "Bring an old CV and choose what to add to your profile.",
  );
  await expect(page.locator("#content .ch-btn.main")).toHaveText(["Add my CV"]);
  // Where jobs come from is one press away, whichever step is next.
  await expect(
    paper(page).getByRole("link", { name: "Choose where chai looks" }),
  ).toHaveAttribute("href", "#sources");
  await expect(section(page, "Applications")).toContainText(
    "Your street is empty. Circle a job to put up the first building.",
  );
  await expect(lots(page)).toHaveCount(2);
  await fitsViewport(page);
  await lots(page).last().click();
  await expect(page).toHaveURL(/#jobs$/);
  await go(page, "today");
  await note(page).getByRole("link", { name: "Add my CV" }).click();
  await expect(page).toHaveURL(/#setup\?step=cv$/);
});

for (const theme of ["light", "dark"])
  test(`Street has no serious accessibility finding (${theme})`, async ({
    page,
  }) => {
    test.skip(
      !themes().includes(theme),
      "The dark theme runs on chromium only.",
    );
    await useTheme(page, theme);
    await go(page, "today");
    await judgedJobs(page);
    await outdate(page);
    await page.goto("about:blank");
    await go(page, "today");
    await settled(page);
    expect(await findings(page)).toEqual([]);
    await lots(page).nth(1).click();
    await expect(note(page).getByText("Open Desk")).toBeVisible();
    await standsAt(page, 1);
    expect(await findings(page)).toEqual([]);
  });

test("a new CV that waits is named today, beside the street and in the list", async ({
  page,
}) => {
  let state = "review";
  await page.route(/\/api\/v1\/applications\?/, async (route) => {
    const response = await route.fetch();
    const list = await response.json();
    const [app] = list.items.filter(
      (one: { stage: string; ready: boolean }) =>
        one.stage === "shortlisted" && !one.ready,
    );
    if (app) Object.assign(app, { cv_writing: state, missing: ["cv"] });
    return route.fulfill({ response, json: list });
  });
  await go(page, "today");
  await expect(note(page)).toContainText(/Look at the new CV for /);
  await expect(
    note(page).getByRole("link", { name: /^Look at it/ }),
  ).toHaveAttribute("href", /look=writing$/);
  await go(page, "applications");
  const row = page.getByRole("row", { name: /New CV/ });
  await expect(row).toContainText("Look at the new CV");
  await expect(row).not.toContainText("Not finished");
  await fitsViewport(page);

  state = "failed";
  await go(page, "today");
  await page.reload();
  await expect(note(page)).toContainText(/The new CV for .+ was not made/);
  await expect(
    note(page).getByRole("link", { name: /^See why/ }),
  ).toBeVisible();
});

test("an older CV never hides that the new one is in progress or was not made", async ({
  page,
}) => {
  let state = "running";
  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 1);
  await page.route(/\/api\/v1\/applications\?/, async (route) => {
    const response = await route.fetch();
    const list = await response.json();
    const app = list.items.find((one: { ready: boolean }) => one.ready);
    if (app) {
      Object.assign(app, {
        cv_writing: state,
        deadline: tomorrow.toLocaleDateString("sv-SE"),
      });
      // Nothing else is here to ask for.
      list.items = [app];
    }
    return route.fulfill({ response, json: list });
  });
  const row = page.getByRole("row", { name: /Due tomorrow/ });

  await go(page, "today");
  const standing = section(page, "Applications");
  await expect(standing).toContainText(
    "Chai is putting the CV together. Due tomorrow",
  );
  await expect(standing).toContainText("In progress");
  await expect(note(page)).not.toContainText(/Send|Finish the|Nothing is due/);
  await fitsViewport(page);
  await go(page, "applications");
  await expect(row).toContainText("In progress");
  await expect(row).not.toContainText(/Send it|Ready/);
  await fitsViewport(page);

  state = "failed";
  await go(page, "today");
  await page.reload();
  await expect(note(page)).toContainText(/The new CV for .+ was not made/);
  await expect(note(page)).not.toContainText("Send the application");
  await expect(standing.getByRole("link").first()).toHaveAttribute(
    "href",
    /look=writing$/,
  );
  await fitsViewport(page);
  await go(page, "applications");
  // The older CV can still be sent.
  await expect(row).toContainText("Ready to send");
  await expect(row).toContainText("The new CV was not made");
  await expect(row.getByRole("link").first()).toHaveAttribute(
    "href",
    /look=writing$/,
  );
  await fitsViewport(page);
});

test("a joined quiet reminder identifies the job before each decision", async ({
  page,
}) => {
  await page.goto("/health");
  const company = "Maple Studio";
  for (const title of ["Illustrator", "Designer"]) {
    const ad = await job(page, title, { company });
    const {
      items: [{ result }],
    } = await call(page, "/applications/batch", "POST", {
      items: [{ job_id: ad.id }],
    });
    await call(page, `/applications/${result.id}`, "PATCH", {
      expected_version: result.version,
      stage: "applied",
      applied_at: localDay(-15),
    });
  }
  await page.route(/\/applications\?sort=activity/, (route) => {
    const url = new URL(route.request().url());
    url.searchParams.set("company", company);
    return route.continue({ url: url.href });
  });
  await go(page, "today");
  const row = note(page).locator(".ch-row", {
    hasText: "Any news from Maple Studio?",
  });
  await expect(row).toContainText("Designer");
  await row.getByRole("button", { name: "Nothing yet" }).click();
  await expect(row).toContainText("Illustrator");
  await expect(row).not.toContainText("Designer");
  await fitsViewport(page);
});
