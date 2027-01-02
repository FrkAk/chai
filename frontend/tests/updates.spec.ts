import { expect, test } from "./fixtures";
import { HELD, showChecks } from "./matching";
import { answerAt, go, isPhone, settled } from "./session";
import { showUpdate } from "./areas/screen";

test("Not now hides the Street notice and keeps the release in Settings", async ({
  page,
}) => {
  const data = await showUpdate(page);
  data.updated = true;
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
  const line = page.locator(".ch-line").filter({ has: notice });
  const box = (await line.boundingBox())!;
  expect(box.y + box.height).toBeLessThanOrEqual(picture!.y);
  const header = (await page.locator(".ch-top").boundingBox())!;
  expect(box.y).toBeCloseTo(header.y + header.height, 0);
  await expect(line.getByRole("status")).toHaveAttribute("aria-live", "polite");
  await expect(page.getByRole("link", { name: "What's new" })).toHaveAttribute(
    "href",
    data.release_url!,
  );
  await expect(
    page.getByRole("link", { name: "How to update" }),
  ).toHaveAttribute("href", data.guide_url);
  await page.getByRole("button", { name: "Not now" }).click();
  await expect(notice).toBeHidden();
  await expect(page.locator("#content")).toBeFocused();
  await expect(line).toHaveCount(0);
  await go(page, "settings?section=advanced");
  await expect(notice).toBeVisible();
  await go(page, "today");
  await expect(page.getByText("Chai is now 0.1.1.")).toBeVisible();
});

for (const slow of ["updates", "matching"]) {
  test(`an untouched Street shows the release after a slow ${slow} answer`, async ({
    page,
  }) => {
    await showUpdate(page);
    const drawn = Promise.withResolvers<void>();
    await page.route(
      `**/api/v1/${slow}`,
      async (route) => {
        await Promise.all([
          drawn.promise,
          new Promise((resolve) => setTimeout(resolve, 1000)),
        ]);
        await route.fallback();
      },
      { times: 1 },
    );
    await go(page, "today");
    await expect(page.locator(".ch-note")).toBeVisible();
    drawn.resolve();
    await expect(page.getByText("Chai 0.1.2 is available.")).toBeVisible();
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
    await expect(
      page.getByRole("button", { name: "Walk along the street" }),
    ).toBeVisible();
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

test("the plan comes first and a phone waits until the next visit to offer chai", async ({
  page,
}) => {
  await page.clock.install();
  const checks = await showChecks(page, "quota_reserved", { plan: HELD });
  (await showUpdate(page)).installation = "ready";
  await go(page, "today");
  const plan = page.locator(".ch-line").filter({ hasText: "Claude limit" });
  const offer = page.locator(".ch-line").filter({ hasText: "Chai 0.1.2" });
  await expect(plan).toBeVisible();
  await settled(page);
  await expect(offer).toHaveCount(isPhone(page) ? 0 : 1);
  if (!isPhone(page)) {
    expect((await plan.boundingBox())!.height).toBe(
      (await offer.boundingBox())!.height,
    );
    await expect(offer.getByRole("status")).toHaveAttribute(
      "aria-live",
      "polite",
    );
  }
  checks.plan = null;
  await page.clock.fastForward(31000);
  await expect(plan).toBeHidden();
  await expect(offer).toHaveCount(isPhone(page) ? 0 : 1);
  await go(page, "jobs");
  await go(page, "today");
  await expect(offer.getByRole("status")).toHaveAttribute(
    "aria-live",
    isPhone(page) ? "polite" : "off",
  );
});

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

test("the demo never reads update or login settings", async ({ page }) => {
  const requests: string[] = [];
  await page.route(/\/api\/v1\/(updates|at-login)\b/, (route) => {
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

for (const hash of ["today", "settings?section=advanced"]) {
  test(`one press in ${hash} waits through the restart and returns to this page`, async ({
    page,
  }) => {
    const data = await showUpdate(page);
    data.installation = "ready";
    let starts = 0;
    await page.route("**/updates/now", (route) => {
      expect(route.request().postDataJSON()).toEqual({ version: "0.1.2" });
      starts++;
      data.installation = "preparing";
      return route.fulfill({ json: data });
    });
    await go(page, hash);
    const url = page.url();
    const update = page.getByRole("button", { name: "Update now" });
    await expect(page.getByRole("link", { name: "How to update" })).toHaveCount(
      0,
    );
    const street = hash === "today";
    const line = page.locator(".ch-line").filter({ hasText: /0\.1\.2/ });
    await expect(update).toHaveClass(street ? "ch-link" : "ch-btn");
    if (street)
      await expect(line).toContainText(
        "Chai 0.1.2 is available. The update saves a backup and restarts chai.",
      );
    else
      await expect(
        page.getByText(
          "Chai gets the new version from GitHub, npm and PyPI, saves a backup and restarts.",
        ),
      ).toBeVisible();
    const before = street && (await line.boundingBox())!.height;
    await update.click();
    await expect(page.getByText(/Getting chai 0.1.2 ready/)).toBeVisible();
    await expect(update).toBeHidden();
    await expect(line).toHaveCount(1);
    if (street) expect((await line.boundingBox())!.height).toBe(before);
    data.installation = "backup";
    await expect(page.getByText(/Saving a backup/)).toBeVisible();
    await page.route(
      "**/api/v1/updates",
      (route) => route.fulfill({ status: 503 }),
      { times: 1 },
    );
    await expect(page.getByText("Waiting for chai to answer.")).toBeVisible();
    await expect(page.getByText(/Chai is restarting/)).toBeHidden();
    data.installation = "restarting";
    await expect(page.getByText(/Chai is restarting/)).toBeVisible();
    if (hash === "today") {
      await page.keyboard.press("n");
      await page
        .getByLabel("Its address, or its whole text")
        .fill("A job still being written");
    }
    data.available = data.release_url = data.installation = null;
    data.notice = false;
    data.running = "0.1.2";
    if (hash === "today") {
      await expect(page.getByText(/Finish editing/)).toBeAttached();
      await expect(
        page.getByLabel("Its address, or its whole text"),
      ).toHaveValue("A job still being written");
      await page.keyboard.press("Escape");
    }
    await expect(page.getByText("Chai 0.1.2 is running.")).toBeVisible({
      timeout: 10000,
    });
    expect(page.url()).toBe(url);
    expect(starts).toBe(1);
    if (hash === "today") {
      await page.keyboard.press("n");
      await expect(
        page.getByLabel("Its address, or its whole text"),
      ).toHaveValue("A job still being written");
    }
  });
}

test("busy work refuses the press and a failed update names the running version", async ({
  page,
}) => {
  const data = await showUpdate(page);
  data.installation = "ready";
  const message =
    "Chai is busy. Wait for the current work to finish, then try again.";
  await page.route(
    "**/updates/now",
    (route) =>
      route.fulfill({
        status: 409,
        json: { error: { code: "conflict", message } },
      }),
    { times: 1 },
  );
  await go(page, "today");
  const button = page.getByRole("button", { name: "Update now" });
  await button.click();
  await expect(page.getByText(message)).toBeVisible();
  await page.route("**/updates/now", (route) => {
    data.installation = "preparing";
    return route.fulfill({ json: data });
  });
  await button.click();
  await expect(page.getByText(/Getting chai 0.1.2 ready/)).toBeVisible();
  data.installation = "failed";
  await expect(page.locator(".ch-line").getByRole("status")).toHaveText(
    "Could not update to 0.1.2. Chai 0.1.1 is still running. To try again and see why, run uv run chai update in the chai folder.",
  );
  await expect(page.getByRole("link", { name: "What's new" })).toHaveCount(0);
  await expect(button).toBeEnabled();
  await button.click();
  await expect(page.getByText(/Getting chai 0.1.2 ready/)).toBeVisible();
  await go(page, "jobs");
  data.installation = "failed";
  await expect(
    page.getByText(
      "Could not update chai. Chai 0.1.1 is still running. Settings has more.",
    ),
  ).toBeVisible();
});

test("an invalid site interval waits for correction before an update reloads Settings", async ({
  page,
}) => {
  const data = await showUpdate(page);
  data.installation = "ready";
  await page.route("**/updates/now", (route) => {
    data.installation = "preparing";
    return route.fulfill({ json: data });
  });
  await go(page, "settings?section=advanced");
  const seconds = page.getByLabel("Seconds for LinkedIn");
  await seconds.fill("4200");
  await page.getByRole("button", { name: "Update now" }).click();
  await expect(seconds).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByText(/Getting chai 0.1.2 ready/)).toBeVisible();
  data.available = data.release_url = data.installation = null;
  data.running = "0.1.2";
  data.notice = false;
  await expect(page.getByText(/Finish editing/)).toBeVisible();
  await settled(page);
  await page.waitForResponse("**/api/v1/auth/session");
  await expect(seconds).toHaveValue("4200");
  await seconds.press("Escape");
  await expect(seconds).not.toHaveAttribute("aria-invalid", "true");
  await seconds.blur();
  await expect(page.getByText("Chai 0.1.2 is running.")).toBeVisible();
});

test("a second update takes over while an edit holds the first reload", async ({
  page,
}) => {
  const data = await showUpdate(page);
  data.installation = "preparing";
  await go(page, "settings?section=advanced");
  const seconds = page.getByLabel("Seconds for LinkedIn");
  await seconds.fill("4200");
  await seconds.blur();
  await expect(page.getByText(/Getting chai 0.1.2 ready/)).toBeVisible();
  data.running = "0.1.2";
  data.available = "0.1.3";
  data.installation = "ready";
  await expect(
    page.getByText("Chai 0.1.2 is ready. Finish editing to reload."),
  ).toBeVisible();
  await page.route("**/updates/now", (route) => {
    expect(route.request().postDataJSON()).toEqual({ version: "0.1.3" });
    data.installation = "preparing";
    return route.fulfill({ json: data });
  });
  await page.getByRole("button", { name: "Update now" }).click();
  await expect(page.getByText(/Getting chai 0.1.3 ready/)).toBeVisible();
  data.running = "0.1.3";
  data.available = data.release_url = data.installation = null;
  data.notice = false;
  await expect(
    page.getByText("Chai 0.1.3 is ready. Finish editing to reload."),
  ).toBeVisible();
  await expect(seconds).toHaveValue("4200");
  await seconds.press("Escape");
  await seconds.blur();
  await expect(page.getByText("Chai 0.1.3 is running.")).toBeVisible();
});

test("waiting for the update lock or session does not ask anyone to finish editing", async ({
  page,
}) => {
  const data = await showUpdate(page);
  data.installation = "restarting";
  data.running = "0.1.2";
  await go(page, "today");
  const ready = page.getByText("Chai 0.1.2 is ready. This page will reload.");
  await expect(ready).toBeVisible();
  await page.route("**/api/v1/auth/session", (route) => route.abort());
  data.available = data.release_url = data.installation = null;
  data.notice = false;
  await page.waitForEvent("requestfailed", (request) =>
    request.url().endsWith("/auth/session"),
  );
  await expect(ready).toBeVisible();
  await page.unroute("**/api/v1/auth/session");
  await expect(page.getByText("Chai 0.1.2 is running.")).toBeVisible();
});

for (const action of ["What's new", "Not now"]) {
  test(`${action} puts away the installed release and Settings keeps its link`, async ({
    page,
    context,
  }) => {
    const data = await showUpdate(page);
    data.updated = true;
    data.daily = data.notice = false;
    data.available = data.release_url = null;
    const url = "https://github.com/FrkAk/chai/releases/tag/v0.1.1";
    await context.route(url, (route) =>
      route.fulfill({ body: "Release notes" }),
    );
    await page.route("**/updates/dismiss", (route) => {
      expect(route.request().postDataJSON()).toEqual({ version: data.running });
      data.updated = false;
      return route.fulfill({ json: data });
    });
    await go(page, "today");
    const line = page.getByText("Chai is now 0.1.1.");
    await expect(line).toBeVisible();
    const link = page.getByRole("link", { name: "What's new" });
    await expect(link).toHaveAttribute("href", url);
    if (action === "Not now")
      await page.getByRole("button", { name: action }).click();
    else {
      const popup = context.waitForEvent("page");
      await link.click();
      await (await popup).close();
    }
    await expect(line).toBeHidden();
    await go(page, "settings?section=advanced");
    const row = page.locator(".ch-row").filter({ hasText: "Version" });
    await expect(row.getByRole("link", { name: "What's new" })).toHaveAttribute(
      "href",
      /\/releases\/tag\/v[0-9.]+$/,
    );
  });
}

test("an empty Street shows the installed release once the count arrives", async ({
  page,
}) => {
  const data = await showUpdate(page);
  data.daily = false;
  data.updated = true;
  const count = Promise.withResolvers<void>();
  await page.route(/\/api\/v1\/applications\?/, async (route) => {
    if (new URL(route.request().url()).searchParams.get("limit") === "1")
      await count.promise;
    await route.fulfill({ json: { items: [], total: 0 } });
  });
  const updates = page.waitForResponse("**/api/v1/updates");
  await go(page, "today");
  await updates;
  await expect(page.locator(".ch-note")).toBeVisible();
  const installed = page.getByText("Chai is now 0.1.1.");
  const newer = page.getByText("Chai 0.1.2 is available.");
  await expect(installed).toHaveCount(0);
  await expect(newer).toHaveCount(0);
  count.resolve();
  await expect(installed).toBeVisible();
  await expect(newer).toHaveCount(0);
});
