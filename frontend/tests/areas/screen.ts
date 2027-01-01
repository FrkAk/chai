import { expect, type Page } from "../fixtures";
import type { Schema } from "../../src/api/client";
import { call, judgedJobs, outdate, type JudgedJob } from "../session";
import type { Workspace } from "../snapshot";

/** A page the checks of every page visit: its hash, or one made from the workspace. */
export type Address = string | ((page: Page) => Promise<string>);

/** One picture of `npm run screenshots`. */
export type Screen = {
  name: string;
  /** The hash route, or a function of the seeded workspace that returns it. */
  route: Address;
  /** Answer the screen's reads before it opens (a state the seed lacks). */
  prepare?: (page: Page) => Promise<void>;
  /** Make the state to capture once the screen is shown. */
  open?: (page: Page) => Promise<void>;
  /** The workspace it shows: the demo, or a first run. */
  workspace?: Workspace;
  signedOut?: boolean;
  /** Prepare the page before the screen is opened (a replaced response). */
  before?: (page: Page) => Promise<void>;
  /** On a phone the state is a full-screen sheet: capture the viewport. */
  sheet?: boolean;
  /** Also at 1920 px (light), where a document's centring shows. */
  wide?: true;
};

/** A newer release without contacting GitHub, also on a manual check. */
export async function showUpdate(page: Page) {
  const data: Schema<"UpdateStatus"> = {
    running: "0.1.1",
    updated: false,
    daily: true,
    version: 0,
    checked_at: new Date().toISOString(),
    failed: false,
    current: false,
    available: "0.1.2",
    notice: true,
    release_url: "https://github.com/FrkAk/chai/releases/tag/v0.1.2",
    guide_url:
      "https://github.com/FrkAk/chai/blob/stable/docs/your-data.md#get-a-new-version",
  };
  await page.route("**/api/v1/updates**", (route) =>
    route.fulfill({ json: data }),
  );
  await page.goto("about:blank");
  return data;
}

/** The guide, the local button, a running update and the way back. */
export function updateScreens(place: "street" | "settings"): Screen[] {
  return ([null, "ready", "preparing", "failed"] as const).map((phase) => ({
    name: `${place}-update${phase ? "-" + phase : ""}`,
    route: place === "street" ? "today" : "settings?section=advanced",
    prepare: async (page) => {
      const { version } = await call(page, "/workspace");
      const data = await showUpdate(page);
      data.running = version;
      data.installation = phase;
    },
  }));
}

export const SAMPLE_CV = `# Jordan Example
Platform engineer
Lisbon · jordan@example.org

## Experience
### Platform engineer — Example Grid
2021 – Present · Lisbon
- Cut deploy time from 40 to 6 minutes.
- Ran the on-call rotation for four teams.

## Education
### BSc Computer Science — Example University
2014 – 2017`;

export const first = async (page: Page, path: string) =>
  (await call(page, path)).items[0].id as string;

/** Wait until a page shows its data: no placeholder is left. */
export async function settledScreen(page: Page) {
  await expect(page.locator("[data-waiting]")).toHaveCount(0);
}

/**
 * The new jobs once an AI has checked them: each group, a hidden job with its
 * proof, one just kept, and Worth a look with nothing in it.
 */
export function judgedScreen(
  name: string,
  hash: string,
  {
    job,
    changed = false,
    prepare,
    open,
  }: {
    job?: JudgedJob;
    changed?: boolean;
    prepare?: Screen["prepare"];
    open?: Screen["open"];
  } = {},
): Screen {
  return {
    name,
    route: async (page) => {
      const made = await judgedJobs(page);
      if (changed) await outdate(page);
      await prepare?.(page);
      // Start the shell with the same jobs as the screen, after all changes.
      await page.goto("about:blank");
      return job ? `${hash}job=${made[job].id}` : hash;
    },
    open: async (page) => {
      const { total } = await call(page, "/jobs?verdict=relevant&limit=1");
      await expect(
        page.locator('a[href="#jobs"]:visible b').filter({ hasText: /\d/ }),
      ).toHaveText(total ? [String(total)] : []);
      await open?.(page);
    },
  };
}
