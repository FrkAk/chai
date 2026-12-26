import type { Schema } from "../src/api/client";
import type { Page } from "./fixtures";
import { program, showAi } from "./matching";

type Proposal = Schema<"SearchProposal">;
type Search = Schema<"ProposedSearch">;

/** What chai would send for an invented bookkeeper. */
export const SENT = `Propose three to five searches for this person.

{
  "looking_for": ["Roles: Bookkeeper or payroll clerk", "Where: Graz, Austria"],
  "ruled_out": ["Night shifts"],
  "languages": ["German", "English"],
  "titles": ["Bookkeeper", "Diploma in accounting"],
  "skills": ["Payroll", "VAT returns", "Spreadsheets"]
}`;

/** A proposed search, near Graz if nothing else is said. */
export const proposed = (
  id: string,
  query: string,
  because: string,
  more: Partial<Search> = {},
): Search => ({
  id,
  query,
  place: "Graz",
  country: "austria",
  remote: false,
  because,
  saved: false,
  paused: false,
  ...more,
});

export const SEARCHES = [
  proposed("s-1", "Payroll clerk", "you ran the payroll for 60 people."),
  proposed(
    "s-2",
    "Accounts payable clerk",
    "larger companies use this name for the invoices you check.",
  ),
  proposed("s-3", "Buchhalterin", "German ads use this name.", {
    place: "Austria",
    remote: true,
  }),
  proposed(
    "s-4",
    "Finance assistant",
    "you said that Munich is possible as well.",
    { place: "Munich", country: "germany" },
  ),
];

/** How a request ended, by default with the searches above. */
export const proposal = (more: Partial<Proposal> = {}): Proposal => ({
  id: "p-1",
  state: "ready",
  provider: "claude",
  started_at: "2026-12-22T09:00:00+00:00",
  ended_at: "2026-12-22T09:02:00+00:00",
  code: null,
  reset: null,
  searches: more.state && more.state !== "ready" ? [] : SEARCHES,
  outdated: false,
  ...more,
});

/** The same while the program is still at it. */
export const running = () => proposal({ state: "running", ended_at: null });

/**
 * Answer everything about proposals as chai does, without a program behind it.
 * `now` is what the next read finds; `asked` holds what was allowed to be sent.
 */
export async function showProposals(page: Page, now: Proposal | null = null) {
  const fake = {
    now,
    asked: [] as Schema<"SearchProposalStart">[],
    preview: {
      sent: SENT,
      digest: "d-1",
      blocked: null,
    } as Schema<"SearchProposalPreview">,
    /** Refuse the next requests with these codes. */
    refuse: [] as string[],
  };
  await showAi(page, {
    claude: program("signed_in", {
      plan: "Max",
      login_version: "b".repeat(64),
    }),
  });
  await page.route("**/api/v1/sources/proposal**", (route) => {
    const request = route.request();
    const { pathname } = new URL(request.url());
    if (pathname.endsWith("/preview"))
      return route.fulfill({ json: fake.preview });
    if (request.method() === "GET") return route.fulfill({ json: fake.now });
    if (pathname.endsWith("/stop")) fake.now = proposal({ state: "stopped" });
    else if (pathname.endsWith("/close"))
      fake.now = proposal({ state: "closed" });
    else {
      fake.asked.push(request.postDataJSON());
      const code = fake.refuse.shift();
      if (code)
        return route.fulfill({
          status: 409,
          json: { error: { code, message: code } },
        });
      fake.now = running();
      return route.fulfill({ status: 202, json: fake.now });
    }
    return route.fulfill({ json: fake.now });
  });
  return fake;
}
