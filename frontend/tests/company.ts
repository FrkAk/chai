import type { Schema } from "../src/api/client";
import { job } from "./ads";
import type { Page } from "./fixtures";
import { program, showAi } from "./matching";
import { go } from "./session";

/** What the server tells of a company search, and the changes a page sends. */
export async function companySearch(page: Page) {
  const programs = await showAi(page, {
    codex: program("signed_in", { login_version: "c".repeat(64) }),
  });
  const data: Schema<"LookupPreview"> = {
    on: true,
    code: null,
    digest: "a".repeat(64),
    due: false,
    remaining: 9,
    running: null,
    sent: 'Search the web for this company.\n{"name":"Example Meadow","city":"Munich","careers":"https://example.org/careers"}',
  };
  const writes: Schema<"LookupChange">[] = [];
  const state = {
    programs,
    data,
    writes,
    profile: null as Schema<"CompanyProfile"> | null,
  };
  await page.route("**/api/v1/profiles**", (route) => {
    if (route.request().method() === "POST") {
      const body: Schema<"LookupChange"> = route.request().postDataJSON();
      writes.push(body);
      if (body.action === "on" || body.action === "off")
        data.on = body.action === "on";
      if (body.action === "delete") state.profile = null;
      if (body.action === "open" || body.action === "check") {
        data.running = "company";
        data.code = null;
        data.due = false;
        data.digest = "b".repeat(64);
      }
    }
    return route.fulfill({ json: data });
  });
  return state;
}

/** An ad whose employer facts and company search are supplied by the test. */
export async function companyAd(page: Page) {
  const state = await companySearch(page);
  await go(page, "today");
  const { id } = await job(page, "Data engineer", {
    company: "Example Meadow",
  });
  await page.route(`**/jobs/${id}/employer`, (route) =>
    route.fulfill({ json: { employer: null, profile: state.profile } }),
  );
  return {
    ...state,
    state,
    id,
    section: page.getByRole("region", { name: "At this employer" }),
  };
}

/** Two facts share a page. Another page has no date. */
export function webProfile(): Schema<"CompanyProfile"> {
  const lines: Schema<"SourceLine">[] = [
    {
      kind: "product",
      text: "They make route planners for local bus companies.",
      site: "example.org",
      url: "https://example.org/about",
      date: "2025-03-01",
    },
    {
      kind: "size",
      text: "The Munich team has 28 people.",
      site: "example.org",
      url: "https://example.org/about",
      date: "2025-03-01",
    },
    {
      kind: "experience",
      text: "Five engineers say they choose their office days.",
      site: "example.com",
      url: "https://example.com/team",
      date: null,
    },
    {
      kind: "pay",
      text: "Two Munich engineers report earning €84,000 a year.",
      site: "example.org",
      url: "https://example.org/pay",
      date: "2025-01-19",
    },
    {
      kind: "news",
      text: "They opened a second office in Berlin.",
      site: "example.com",
      url: "https://example.com/news",
      date: "2025-05-01",
    },
  ];
  return {
    version: 1,
    program: "claude",
    checked_at: "2025-05-03T12:00:00Z",
    attempted_at: null,
    outdated: true,
    lines,
  };
}
