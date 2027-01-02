import { hold, job } from "./ads";
import { expect, test } from "./fixtures";
import {
  call,
  findings,
  fitsViewport,
  go,
  judge,
  localDay,
  settled,
} from "./session";

test("the job shows local history, current fits and pay without asking a site", async ({
  page,
}) => {
  const away: string[] = [];
  await page.route(
    (url) => url.hostname !== "127.0.0.1",
    (route) => {
      away.push(route.request().url());
      return route.abort();
    },
  );
  await go(page, "today");
  const company = "Example & Meadow";
  const first = await job(page, "Data engineer", {
    company: company + " GmbH",
  });
  const other = await job(page, "Platform engineer", {
    company: company + " SE",
  });
  const past = await job(page, "Software developer", {
    company,
    posting: "Jahresgehalt von 70.000 bis zu 95.000 €",
  });
  await job(page, "Different employer", { company: company + " Switzerland" });
  await judge(page, [
    {
      job: other,
      verdict: "fits",
      reason: "The office is in Zurich.",
      quotes: ["a small team in Zurich"],
    },
    {
      job: past,
      verdict: "maybe",
      reason: "The ad gives a yearly salary.",
      ad: {
        pay: {
          from: 70000,
          to: 95000,
          per: "year",
          currency: "EUR",
          quote: "Jahresgehalt von 70.000 bis zu 95.000 €",
        },
      },
    },
  ]);
  const made = await call(page, "/applications/batch", "POST", {
    items: [{ job_id: past.id }],
  });
  const app = made.items[0].result;
  const path = `/applications/${app.id}`;
  const sent = await call(page, path, "PATCH", {
    expected_version: app.version,
    stage: "applied",
    applied_at: localDay(-9),
  });
  await call(page, path, "PATCH", {
    expected_version: sent.version,
    reply: { kind: "rejection", date: localDay(-3) },
  });
  await call(page, `/jobs/${past.id}/notes`, "POST", {
    body: "Ask which team. " + "x".repeat(220),
    application_id: app.id,
  });
  await go(page, `jobs?job=${first.id}`);
  const section = page.getByRole("region", { name: "At this employer" });
  await expect(section).toContainText(
    "Example & Meadow GmbH · Example & Meadow SE",
  );
  await expect(section).toContainText("They said no");
  await expect(
    section.getByRole("link", { name: "Software developer" }),
  ).toHaveAttribute("href", `#applications/${app.id}`);
  await expect(section).toContainText(
    "Job sites or checks gave pay for 1 of 3 saved ads.",
  );
  await expect(section).toContainText("70,000 to 95,000 EUR a year");
  await section.getByText("2 other saved ads, 1 marked “Fits”").click();
  await expect(section).toContainText("Checked by Claude laptop.");
  await expect(section).toContainText("Fits. The office is in Zurich.");
  await section.getByText("1 note").click();
  await expect(section).toContainText("Ask which team.");
  for (const name of ["Kununu", "Glassdoor", "Levels.fyi"]) {
    const link = section.getByRole("link", { name });
    await expect(link).toHaveAttribute("rel", "noreferrer noopener");
    await expect(link).toHaveAttribute("target", "_blank");
  }
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  expect(away).toEqual([]);
  await section.getByRole("link", { name: "Platform engineer" }).click();
  await expect(page.locator("h1")).toHaveText("Platform engineer");
  await expect(section.getByText("Ask which team.")).not.toBeVisible();
});

test("a late employer read cannot fill the next job's empty space", async ({
  page,
}) => {
  await go(page, "today");
  const first = await job(page, "Old job", {
    company: "Example Systems",
  });
  await job(page, "Related job", { company: "Example Systems" });
  const next = await job(page, "Another job", { company: "Example Valley" });
  const waiting = hold();
  const started = hold();
  await page.route(`**/jobs/${first.id}/employer`, async (route) => {
    const response = await route.fetch();
    started.release();
    await waiting.held;
    await route.fulfill({ response });
  });
  await go(page, `jobs?job=${first.id}`);
  await started.held;
  await go(page, `jobs?job=${next.id}`);
  await expect(page.locator("h1")).toHaveText("Another job");
  waiting.release();
  await settled(page);
  const section = page.getByRole("region", { name: "At this employer" });
  await expect(section).toBeVisible();
  await expect(section).not.toContainText(/Example Systems|saved ad/);
});

test("a refused employer read can be tried again beside the ad", async ({
  page,
}) => {
  await go(page, "today");
  const current = await job(page, "Open job", {
    company: "Example Quarry",
    posting: "Verdienst bis 25 € pro Stunde.",
  });
  await judge(page, [
    {
      job: current,
      verdict: "maybe",
      reason: "The ad gives the top hourly rate.",
      ad: {
        pay: {
          from: null,
          to: 25,
          per: "hour",
          currency: "EUR",
          quote: "bis 25 € pro Stunde",
        },
      },
    },
  ]);
  await page.route(
    "**/jobs/*/employer",
    (route) => route.fulfill({ status: 403, json: {} }),
    { times: 1 },
  );
  await go(page, `jobs?job=${current.id}`);
  await expect(page.locator("h1")).toHaveText("Open job");
  await page
    .getByRole("alert")
    .filter({ hasText: "this employer" })
    .getByRole("button", { name: "Try again" })
    .click();
  await expect(
    page.getByRole("region", { name: "At this employer" }),
  ).toContainText("up to 25 EUR an hour");
});

test("the reviewed list can add a spelling absent from the job list", async ({
  page,
}) => {
  await go(page, "today");
  const current = await job(page, "Modeling engineer", {
    company: "Example Valley GmbH",
  });
  await page.route(`**/jobs/${current.id}/employer`, (route) =>
    route.fulfill({
      json: {
        employer: {
          names: ["Example Valley GmbH"],
          name_match_only: true,
          reviewed_name: "Example Valley",
          ads_with_unclear_pay: 0,
          industries: ["simulation"],
          cities: ["Munich", "Berlin"],
          careers: "https://example.org/careers",
          applications: [],
          other_jobs: [],
          notes: [],
          ads: 1,
          ads_with_pay: 0,
          pay: [],
        },
      },
    }),
  );
  await go(page, `jobs?job=${current.id}`);
  const section = page.getByRole("region", { name: "At this employer" });
  await expect(section).toContainText("simulation · Munich, Berlin");
  await expect(section).not.toContainText(
    "In your list under Example Valley · Example Valley GmbH",
  );
  await expect(
    section.getByText("Example Valley", { exact: true }),
  ).toBeVisible();
  await expect(
    section.getByText("Example Valley GmbH", { exact: true }),
  ).toBeVisible();
  await expect(section).toContainText("These may be different employers");
  await expect(
    section.getByRole("link", { name: "Careers page" }),
  ).toHaveAttribute("href", "https://example.org/careers");
});

test("an interview before silence stays beside the recorded closing choice", async ({
  page,
}) => {
  await go(page, "today");
  const ad = await job(page, "Developer", { company: "Example Dunes" });
  const created = await call(page, "/applications/batch", "POST", {
    items: [{ job_id: ad.id }],
  });
  let app = created.items[0].result;
  for (const change of [
    { stage: "applied", applied_at: localDay(-30) },
    { reply: { kind: "interview", date: localDay(-20) } },
    { stage: "closed", outcome: "no_response", closed_on: localDay(-2) },
  ]) {
    app = await call(page, `/applications/${app.id}`, "PATCH", {
      expected_version: app.version,
      ...change,
    });
  }
  await go(page, `jobs?section=all&job=${ad.id}`);
  const section = page.getByRole("region", { name: "At this employer" });
  await expect(section).toBeVisible();
  const text = await section.innerText();
  expect(text).toContain("First recorded reply on");
  expect(text).toMatch(/Closed on .+ with “No reply”/);
  expect(text).not.toContain("without a reply");
});

test("only the name matches and unclear pay gets its own count", async ({
  page,
}) => {
  await go(page, "today");
  const first = await job(page, "Model builder", {
    company: "Example Hills GmbH",
    posting: "Gehalt von 3.000 bis zu 4.000 im Monat.",
  });
  const second = await job(page, "Test engineer", {
    company: "Example Hills SE",
    posting: "Gehalt von 3.000 bis zu 4.000 im Monat.",
  });
  await judge(
    page,
    [first, second].map((job) => ({
      job,
      verdict: "maybe",
      reason: "The ad gives a rate without a currency.",
      ad: {
        pay: {
          from: 3000,
          to: 4000,
          per: "month",
          currency: null,
          quote: "von 3.000 bis zu 4.000 im Monat",
        },
      },
    })),
  );
  await go(page, `jobs?job=${first.id}`);
  const section = page.getByRole("region", { name: "At this employer" });
  await expect(section).toBeVisible();
  const text = await section.innerText();
  expect.soft(text).toContain("Same name in 2 saved ads");
  expect.soft(text).toContain("These may be different employers");
  expect.soft(text).toContain("Pay was unclear in 2 saved ads");
  expect.soft(text).not.toMatch(/gave pay for|3,000|4,000/);
  expect(text).toContain("1 other saved ad");
  await section.getByText("1 other saved ad").click();
  await expect(section.locator("details[open]")).toContainText(
    "Example Hills SE",
  );
});

test("closed lists draw no ads or notes before their first opening", async ({
  page,
}) => {
  await go(page, "today");
  const first = await job(page, "Surveyor", { company: "Example Moor" });
  const saved = await job(page, "Drafting technician", {
    company: "Example Moor",
  });
  await call(page, `/jobs/${saved.id}/notes`, "POST", {
    body: "Discuss part time.",
  });
  await go(page, `jobs?job=${first.id}`);
  const section = page.getByRole("region", { name: "At this employer" });
  await expect(section.locator("details:not([open]) summary")).toHaveText([
    "1 other saved ad",
    "1 note",
  ]);
  expect(await section.textContent()).not.toMatch(
    /Drafting technician|Discuss part time/,
  );
  await section.getByText("1 note").click();
  await expect(section.getByText("Discuss part time.")).toBeVisible();
});

test("a missing employer script leaves the job readable", async ({ page }) => {
  await go(page, "today");
  const first = await job(page, "Systems engineer");
  await page.route("**/assets/Employer-*.js", (route) => route.abort());
  await go(page, `jobs?job=${first.id}`);
  await settled(page);
  expect(await page.locator("h1").innerText()).toBe("Systems engineer");
  await expect(
    page.getByText("Could not load At this employer."),
  ).toBeVisible();
});
