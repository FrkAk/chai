import { expect, test } from "./fixtures";
import { answerAt, go, settled } from "./session";
import { showUpdate } from "./areas/screen";

test("Not now hides the Street notice and keeps the release in Settings", async ({
  page,
}) => {
  const data = await showUpdate(page);
  await page.route("**/updates/dismiss", (route) => {
    expect(route.request().postDataJSON()).toEqual({ version: "0.1.2" });
    data.notice = false;
    return route.fulfill({ json: data });
  });
  await go(page, "today");
  const notice = page.getByText("Chai 0.1.2 is available.");
  await expect(notice).toBeVisible();
  await settled(page);
  const picture = await page
    .getByRole("region", { name: "Your street" })
    .boundingBox();
  const line = await notice.boundingBox();
  const note = page.locator(".ch-note");
  const before = await note.boundingBox();
  expect(line!.y).toBeGreaterThanOrEqual(picture!.y + picture!.height);
  expect(line!.y + line!.height).toBeLessThan(before!.y);
  await expect(page.getByRole("link", { name: "What's new" })).toHaveAttribute(
    "href",
    data.release_url!,
  );
  await expect(
    page.getByRole("link", { name: "How to update" }),
  ).toHaveAttribute("href", data.guide_url);
  await page.getByRole("button", { name: "Not now" }).click();
  await expect(notice).toBeHidden();
  await settled(page);
  expect((await note.boundingBox())!.y).toBe(before!.y);
  await go(page, "settings?section=advanced");
  await expect(notice).toBeVisible();
});

for (const slow of ["updates", "applications"]) {
  test(`an untouched Street shows the release after a slow ${slow} answer`, async ({
    page,
  }) => {
    await showUpdate(page);
    const drawn = Promise.withResolvers<void>();
    await page.route(
      (url) =>
        url.pathname === `/api/v1/${slow}` &&
        (slow === "updates" || url.searchParams.get("sort") === "oldest"),
      async (route) => {
        await drawn.promise;
        await route.fallback();
      },
      { times: 1 },
    );
    await go(page, "today");
    await expect(page.locator(".ch-note")).toBeVisible();
    const notice = page.getByText("Chai 0.1.2 is available.");
    await expect(notice).toHaveCount(0);
    drawn.resolve();
    await expect(notice).toBeVisible();
  });
}

for (const action of ["scroll", "type", "focus"]) {
  test(`a late release waits for the next visit after I ${action} on Street`, async ({
    page,
  }) => {
    await showUpdate(page);
    const answer = Promise.withResolvers<void>();
    await page.route(
      "**/api/v1/updates",
      async (route) => {
        await answer.promise;
        await route.fallback();
      },
      { times: 1 },
    );
    await go(page, "today");
    const note = page.locator(".ch-note");
    await expect(note).toBeVisible();
    await expect(page.getByRole("button", { name: "Walk on" })).toBeVisible();
    if (action === "scroll") {
      await page.evaluate(() => scrollTo(0, 100));
      expect(await page.evaluate(() => scrollY)).toBeGreaterThan(0);
    } else if (action === "type") {
      await page.keyboard.press("n");
      await page
        .getByLabel("Its address, or its whole text")
        .fill("A job still being written");
    } else {
      await page.getByRole("button", { name: "Search", exact: true }).focus();
    }
    const before = await note.boundingBox();
    answer.resolve();
    await settled(page);
    const notice = page.getByText("Chai 0.1.2 is available.");
    await expect(notice).toHaveCount(0);
    expect((await note.boundingBox())!.y).toBe(before!.y);
    if (action === "type") await page.keyboard.press("Escape");
    await go(page, "settings?section=advanced");
    await expect(notice).toBeVisible();
    await go(page, "today");
    await expect(notice).toBeVisible();
  });
}

test("Look now works with daily checks off and distinguishes an answer from a failure", async ({
  page,
}) => {
  const data = await showUpdate(page);
  await page.route("**/api/v1/updates", (route) => {
    if (route.request().method() === "PATCH") {
      expect(route.request().postDataJSON()).toEqual({
        daily: false,
        expected_version: 0,
      });
      data.daily = false;
      data.version++;
    }
    return route.fulfill({ json: data });
  });
  await go(page, "settings?section=advanced");
  const daily = page.getByRole("switch", { name: "Check for updates daily" });
  await expect(daily).toBeChecked();
  await daily.click();
  await expect(daily).not.toBeChecked();
  const look = page.getByRole("button", { name: "Look now" });
  await page.route("**/updates/look", (route) => {
    data.current = true;
    data.available = data.release_url = null;
    return route.fulfill({ json: data });
  });
  await look.click();
  await expect(page.getByText("You have the latest version.")).toBeVisible();
  await page.route("**/updates/look", (route) => {
    data.current = false;
    return route.fulfill({ json: { ...data, failed: true } });
  });
  await look.click();
  await expect(
    page.getByText("Could not check GitHub. Try again later."),
  ).toBeVisible();
  await expect(page.getByText("You have the latest version.")).toBeHidden();
  await page.route("**/updates/look", (route) =>
    route.fulfill({ status: 429, json: { error: { code: "rate_limited" } } }),
  );
  await look.click();
  await expect(
    page.getByText("GitHub asked chai to wait. Try again later."),
  ).toBeVisible();
  await expect(daily).not.toBeChecked();
});

test("confirmed writes stand without a second read, and Space keeps focus", async ({
  page,
}) => {
  await go(page, "settings?section=advanced");
  const daily = page.getByRole("switch", { name: "Check for updates daily" });
  const look = page.getByRole("button", { name: "Look now" });
  const release = page.getByText("Chai 99.0.0 is available.");
  await expect(daily).toBeChecked();
  const saved = Promise.withResolvers<void>();
  const send = Promise.withResolvers<void>();
  await page.route("**/api/v1/updates", async (route) => {
    if (route.request().method() === "GET")
      return route.fulfill({ status: 503 });
    const response = await route.fetch();
    saved.resolve();
    await send.promise;
    await route.fulfill({ response });
  });
  await daily.press("Space");
  await saved.promise;
  await expect(daily).toBeFocused();
  send.resolve();
  await expect(daily).not.toBeChecked();
  await expect(daily).toBeFocused();
  await look.click();
  await expect(release).toBeVisible();
  await go(page, "today");
  await expect(release).toBeVisible();
  await page.getByRole("button", { name: "Not now" }).click();
  await expect(release).toBeHidden();
  await go(page, "settings?section=advanced");
  await expect(release).toBeVisible();
  await look.click();
  await expect(
    page.getByText("GitHub asked chai to wait. Try again later."),
  ).toBeVisible();
});

test("a missed read at midnight cannot say the version is current", async ({
  page,
}) => {
  const data = await showUpdate(page);
  const now = new Date();
  now.setHours(23, 59, 45, 0);
  await page.clock.install({ time: now });
  data.checked_at = now.toISOString();
  data.available = data.release_url = null;
  data.current = true;
  await go(page, "settings?section=advanced");
  const latest = page.getByText("You have the latest version.");
  await expect(latest).toBeVisible();
  await page.route("**/api/v1/updates", (route) =>
    route.fulfill({ status: 503 }),
  );
  await page.clock.fastForward(31000);
  await expect(latest).toBeHidden();
  await expect(page.getByText(/Last checked yesterday/)).toBeVisible();
});

for (const remote of [false, true]) {
  test(`offline update actions on a ${remote ? "remote" : "local"} dashboard`, async ({
    page,
    context,
  }) => {
    await go(page, "today");
    const origin = remote
      ? "http://localhost.example.test"
      : new URL(page.url()).origin;
    await answerAt(page, origin);
    await showUpdate(page);
    for (const hash of ["today", "settings?section=advanced"]) {
      await page.goto(origin + "/#" + hash);
      const buttons =
        hash === "today"
          ? [page.getByRole("button", { name: "Not now" })]
          : [
              page.getByRole("switch", { name: "Check for updates daily" }),
              page.getByRole("button", { name: "Look now" }),
            ];
      await expect(buttons[0]).toBeVisible();
      await settled(page);
      await context.setOffline(true);
      for (const button of buttons)
        await expect(button).toBeEnabled({ enabled: !remote });
      await context.setOffline(false);
    }
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });
}

test("the demo never reads update settings", async ({ page }) => {
  const requests: string[] = [];
  await page.route("**/api/v1/updates**", (route) => {
    requests.push(route.request().url());
    return route.abort();
  });
  await page.route(/\/api\/v1\/(auth\/session|workspace)$/, async (route) => {
    const response = await route.fetch();
    return route.fulfill({
      response,
      json: { ...(await response.json()), demo: true },
    });
  });
  for (const route of ["today", "settings?section=advanced"]) {
    await go(page, route);
    await settled(page);
    await expect(page.getByRole("button", { name: "Look now" })).toHaveCount(0);
  }
  expect(requests).toEqual([]);
});
