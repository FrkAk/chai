import type { Schema } from "../src/api/client";
import type { Page } from "./fixtures";
import { program, showAi } from "./matching";

export const notice =
  "Your own instructions for Codex (AGENTS.md) go too, but chai never sends your CV, wishes or applications with a web search.";

/** A company search with a controllable permission and result. */
export async function companySearch(page: Page) {
  const programs = await showAi(page, {
    codex: program("signed_in", {
      adds_global_instructions: true,
      login_version: "c".repeat(64),
    }),
    claude: program("signed_in", { account: "other@example.org" }),
  });
  const data: Schema<"LookupPreview"> = {
    allowed: null,
    allowed_account: null,
    available: true,
    code: null,
    companies: 1,
    digest: "a".repeat(64),
    effort: null,
    model: "gpt-6-luna",
    notice: null,
    provider: null,
    remaining: 9,
    running: null,
    sent: 'Search the web for these companies.\nCompanies:\n[{"name":"Example Meadow","city":"Munich","careers":"https://example.org/careers"}]',
  };
  const writes: Schema<"LookupChange">[] = [];
  const state = {
    programs,
    data,
    writes,
    refuse: false,
    profile: null as Schema<"CompanyProfile"> | null,
  };
  await page.route("**/api/v1/profiles**", (route) => {
    const req = route.request();
    if (req.method() === "POST") {
      const body = req.postDataJSON();
      writes.push(body);
      if (state.refuse) {
        state.refuse = false;
        data.digest = "b".repeat(64);
        return route.fulfill({
          status: 409,
          json: {
            error: {
              status: 409,
              code: "conflict",
              message: "Read the company search again.",
            },
          },
        });
      }
      if (body.action === "allow") {
        data.allowed = body.provider;
        data.code = null;
      }
      if (body.action === "stop") {
        data.allowed = data.provider = data.code = null;
      }
      if (body.action === "delete") state.profile = null;
      if (body.action === "check") {
        data.running = "company";
        data.digest = "c".repeat(64);
      }
    }
    const provider =
      new URL(req.url()).searchParams.get("provider") ??
      data.allowed ??
      data.provider;
    return route.fulfill({
      json: {
        ...data,
        provider,
        model:
          provider === "claude" && data.provider !== "claude"
            ? "opus"
            : data.model,
        effort: provider === "claude" ? "medium" : data.effort,
        allowed_account: data.allowed && programs[data.allowed].account,
        notice: provider === "codex" ? notice : null,
      },
    });
  });
  return state;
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
