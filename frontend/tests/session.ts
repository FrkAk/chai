import type { Schema } from "../src/api/client";
import { createHash } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import {
  expect,
  test,
  type BrowserContext,
  type Locator,
  type Page,
  type Request,
} from "@playwright/test";

export type Cookies = Parameters<BrowserContext["addCookies"]>[0];

/** The owner session the global setup opened, as cookies for a context. */
export function ownerSession(): Cookies {
  const [name, ...value] = (process.env.CHAI_E2E_SESSION || "").split("=");
  if (!name || !value.length) throw Error("The global setup did not sign in.");
  return [
    {
      name,
      value: value.join("="),
      domain: "127.0.0.1",
      path: "/",
      httpOnly: true,
      sameSite: "Strict",
    },
  ];
}

/**
 * Let chai answer at `origin` also while the browser is offline, as it does on
 * the computer that runs it. With the name of another computer the page is
 * opened from there, without a network, and `setOffline` only tells the page.
 * A test ends with `unrouteAll`, or a read still on its way fails after it.
 */
export async function answerAt(page: Page, origin: string) {
  const here = new URL(page.url()).origin;
  const cookies = await page.context().cookies(here);
  await page.route(`${origin}/**`, async (route) => {
    const { pathname, search } = new URL(route.request().url());
    const response = await route.fetch({
      url: here + pathname + search,
      headers: {
        ...route.request().headers(),
        origin: here,
        cookie: cookies.map(({ name, value }) => `${name}=${value}`).join("; "),
      },
    });
    await route.fulfill({ response });
  });
}

/** A read finds that the session ran out, and its owner signs in again. */
export async function signInAgain(page: Page) {
  await page.context().clearCookies();
  await page.evaluate(() => dispatchEvent(new Event("chai:unauthorized")));
  await page.locator("input[name=password]").fill("synthetic-browser-password");
  await page.getByRole("button", { name: "Open the door" }).click();
  await expect(page.getByRole("banner").getByRole("button")).not.toHaveCount(0);
}

/**
 * The key that moves focus to the next control, links included: WebKit on
 * macOS, as Safari, skips links on a plain Tab.
 */
export const tabKey = (page: Page) =>
  page.context().browser()?.browserType().name() === "webkit" &&
  process.platform === "darwin"
    ? "Alt+Tab"
    : "Tab";

/** What a page asked for: how often, when for code last, and what is not answered yet. */
type Asked = { times: number; code: number; open: Set<Request> };
const asked = new WeakMap<Page, Asked>();

/** Follow the requests of a new page, so that `settled` knows when they are answered. */
export function followRequests(page: Page) {
  const requests: Asked = { times: 0, code: 0, open: new Set() };
  asked.set(page, requests);
  page.on("request", (request) => {
    requests.times += 1;
    requests.open.add(request);
    if (request.resourceType() === "script") requests.code = Date.now();
  });
  const answered = (request: Request) => requests.open.delete(request);
  page.on("requestfinished", answered);
  page.on("requestfailed", answered);
}

/**
 * The page's requests are answered, drawing the answers asked for nothing
 * more, and nothing says that it waits. A page that first waits by a timer
 * of its own, as after typing, is not seen. `networkidle` takes half a second
 * longer, says so only once for each document, and with a PDF on the page
 * sometimes not at all. A page of a context that a test opens itself needs
 * `followRequests` first.
 */
export async function settled(page: Page) {
  const requests = asked.get(page)!;
  const left = async () => {
    const { times } = requests;
    // An answer that comes in the frames below is not drawn yet: look again.
    const open = [...requests.open].map((request) => request.url());
    const waiting = await page.evaluate(
      () =>
        new Promise<number>((drawn) =>
          requestAnimationFrame(() =>
            requestAnimationFrame(() =>
              drawn(document.querySelectorAll("[data-waiting]").length),
            ),
          ),
        ),
    );
    return {
      waiting,
      // React shows a part whose code came late up to 300 ms after it asked
      // for it. Until then something else is there, and looks finished.
      held: Date.now() - requests.code < 350,
      open,
      asked: requests.times - times,
    };
  };
  await expect
    .poll(left, { intervals: [20] })
    .toEqual({ waiting: 0, held: false, open: [], asked: 0 });
}

/** Open a hash route and wait for its screen. */
export async function go(page: Page, hash: string) {
  await page.goto("/#" + hash);
  // It is drawn once the page's code and first data are in, mostly after 300 to
  // 400 ms. `toBeVisible` looks after 270 ms and then not before 770 ms.
  await expect
    .poll(() => heading(page).isVisible(), {
      message: `${hash} shows its title`,
      intervals: [50],
    })
    .toBe(true);
}

/** The title of the page. */
export const heading = (page: Page) => page.locator("h1:visible");

/** A phone: the places are in the dock. */
export const isPhone = (page: Page) =>
  (page.viewportSize()?.width ?? 1440) < 720;

/** A local calendar day, so many days from today: "2026-11-14". */
export const localDay = (offset = 0) => {
  const day = new Date();
  day.setDate(day.getDate() + offset);
  return [
    day.getFullYear(),
    String(day.getMonth() + 1).padStart(2, "0"),
    String(day.getDate()).padStart(2, "0"),
  ].join("-");
};

/**
 * A REST call of the test itself, as the owner or with an API token. The
 * header marks it as setup, so it is not evidence of a dashboard path.
 */
export async function call(
  page: Page,
  path: string,
  method = "GET",
  body?: unknown,
  token?: string,
) {
  return page.evaluate(
    async ({ path, method, body, token }) => {
      const session = await fetch("/api/v1/auth/session").then((response) =>
        response.json(),
      );
      const response = await fetch("/api/v1" + path, {
        method,
        credentials: token ? "omit" : "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-Chai-Time-Zone": Intl.DateTimeFormat().resolvedOptions().timeZone,
          ...(token
            ? { Authorization: "Bearer " + token }
            : { "X-CSRF-Token": session.csrf_token }),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const value = await response.json();
      if (!response.ok) throw Error(JSON.stringify(value));
      return value;
    },
    { path, method, body, token },
  );
}

/** A PDF with one line of text per page. */
export function syntheticPdf(
  text = "Synthetic application CV",
  ...more: string[]
) {
  const pages = [text, ...more];
  const kids = pages.map((_, i) => `${4 + 2 * i} 0 R`).join(" ");
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    `<< /Type /Pages /Kids [${kids}] /Count ${pages.length} >>`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  for (const line of pages) {
    const stream = `BT /F1 18 Tf 40 440 Td (${line}) Tj ET`;
    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 566] /Resources << /Font << /F1 3 0 R >> >> /Contents ${objects.length + 2} 0 R >>`,
      `<< /Length ${Buffer.byteLength(stream)} >>\nstream\n${stream}\nendstream`,
    );
  }
  let data = "%PDF-1.4\n";
  const offsets = [0];
  for (const [index, object] of objects.entries()) {
    offsets.push(Buffer.byteLength(data));
    data += `${index + 1} 0 obj\n${object}\nendobj\n`;
  }
  const xref = Buffer.byteLength(data);
  data +=
    `xref\n0 ${offsets.length}\n0000000000 65535 f \n` +
    offsets
      .slice(1)
      .map((offset) => String(offset).padStart(10, "0") + " 00000 n \n")
      .join("") +
    `trailer\n<< /Size ${offsets.length} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`;
  return Buffer.from(data);
}

/** Attach a file to a record as the test's own setup, not as a dashboard path. */
export async function upload(
  page: Page,
  ownerType: string,
  ownerId: string,
  name: string,
  bytes: Buffer,
  mediaType = "application/pdf",
  sourceSha256?: string,
) {
  return page.evaluate(
    async ({ ownerType, ownerId, name, data, mediaType, sourceSha256 }) => {
      const session = await fetch("/api/v1/auth/session").then((response) =>
        response.json(),
      );
      const body = Uint8Array.from(atob(data), (char) => char.charCodeAt(0));
      const ticket = await fetch("/api/v1/files/uploads", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": session.csrf_token,
        },
        body: JSON.stringify({
          owner_type: ownerType,
          owner_id: ownerId,
          name,
          size: body.length,
          media_type: mediaType,
          ...(sourceSha256 ? { source_sha256: sourceSha256 } : {}),
        }),
      }).then(async (response) => {
        if (!response.ok) throw Error(await response.text());
        return response.json();
      });
      const response = await fetch(ticket.url, {
        method: ticket.method || "PUT",
        headers: ticket.headers,
        body,
      });
      // Read the answer: an unread body keeps the request open for the page.
      const answer = await response.text();
      if (!response.ok) throw Error(answer);
    },
    {
      ownerType,
      ownerId,
      name,
      data: bytes.toString("base64"),
      mediaType,
      sourceSha256,
    },
  );
}

/** A small LaTeX source whose text, as the server reads it, is `text`. */
export function syntheticTex(text = "Synthetic application CV") {
  return Buffer.from(
    `\\documentclass{article}\n\\begin{document}\n${text}\n\\end{document}\n`,
  );
}

/**
 * Give a CV or letter revision its source and the PDF built from it, as the
 * test's own setup: the PDF names the source's SHA-256.
 */
export async function attachSource(
  page: Page,
  documentId: string,
  text = "Synthetic application CV",
  name = "document",
) {
  const source = syntheticTex(text);
  await upload(
    page,
    "document",
    documentId,
    `${name}.tex`,
    source,
    "application/x-tex",
  );
  await upload(
    page,
    "document",
    documentId,
    `${name}.pdf`,
    syntheticPdf(text.replace(/\s+/g, " ")),
    "application/pdf",
    createHash("sha256").update(source).digest("hex"),
  );
}

/** A card of a screen, by its heading. */
export const card = (page: Page, title: string) =>
  page.locator("section.card").filter({
    has: page.getByRole("heading", { name: title, exact: true }),
  });

/** The page never scrolls sideways. */
export async function fitsViewport(page: Page) {
  const width = page.viewportSize()!.width;
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
    .toBeLessThanOrEqual(width);
}

/**
 * A block's Edit or … button. At rest a phone shows the CV as text: a tap
 * on the block shows its actions first.
 */
export async function blockButton(page: Page, name: string) {
  const button = page.getByRole("button", {
    name,
    exact: true,
    includeHidden: true,
  });
  if (isPhone(page)) {
    await button
      .locator(
        "xpath=ancestor::div[contains(concat(' ', @class, ' '), ' pf-block ')][1]",
      )
      .click({ position: { x: 4, y: 4 } });
    await expect(button).toBeVisible();
  }
  await button.click();
}

/**
 * The themes an accessibility check covers: both on `chromium`, light only on
 * the other projects. Token contrast in both themes is proven by
 * contrast.test.mjs, so the dark pass is not repeated per browser and width.
 */
export const themes = (): ("light" | "dark")[] =>
  test.info().project.name === "chromium" ? ["light", "dark"] : ["light"];

/** Apply a theme from the next load on, as the dashboard stores it. */
export async function useTheme(page: Page, theme: string) {
  await page.addInitScript((value) => {
    try {
      localStorage.setItem("chai-look", value);
    } catch {}
  }, theme);
}

export const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/**
 * The serious and critical axe findings against WCAG 2.2 AA of the page as
 * it is, once its animations end; `[]` when there is none.
 */
export async function findings(page: Page) {
  // A menu or dialog that is still fading in would be measured half blended.
  // The cats of the street are never done.
  await page.evaluate(() =>
    Promise.all(
      document
        .getAnimations()
        .filter(
          ({ effect }) =>
            effect?.getTiming().iterations !== Infinity &&
            !(effect as KeyframeEffect).target?.closest(".cats"),
        )
        .map((animation) => animation.finished.catch(() => undefined)),
    ),
  );
  // The legacy mode needs no second page to put the results together. It leaves out
  // frames of other servers, and the dashboard has none.
  const { violations } = await new AxeBuilder({ page })
    .options({ resultTypes: ["violations"] })
    .withTags(WCAG)
    .setLegacyMode()
    .analyze();
  const found: string[] = [];
  for (const violation of violations) {
    if (violation.impact !== "serious" && violation.impact !== "critical")
      continue;
    for (const node of violation.nodes) {
      const target = node.target.join(" ");
      // The header, and on a phone a fixed action bar, covers whatever reaches
      // the edge of the content, which axe reads as a small target.
      // Scroll the target to the middle and check its size and spacing again.
      const covered =
        violation.id === "target-size" &&
        (await visibleTargetFits(page, target));
      if (!covered)
        found.push(
          `${violation.id}: ${target}\n    ${node.failureSummary?.replaceAll("\n", "\n    ")}`,
        );
    }
  }
  return found;
}

/** The target passes the target-size rule once nothing fixed covers it. */
async function visibleTargetFits(page: Page, target: string) {
  const element = page.locator(target).first();
  const covered = await element
    .evaluate((el) => {
      const box = el.getBoundingClientRect();
      const dock = document.querySelector(".ch-dock")?.getBoundingClientRect();
      const bottom = dock?.height ? dock.top : innerHeight;
      const head = document.querySelector(".ch-head")?.getBoundingClientRect();
      const top = Math.max(0, head?.bottom ?? 0);
      return (
        (box.bottom > bottom || box.top < top) &&
        !el.closest(".ch-dock, .ch-head")
      );
    })
    .catch(() => false);
  if (!covered) return false;
  await element.evaluate((el) => el.scrollIntoView({ block: "center" }));
  const { violations } = await new AxeBuilder({ page })
    .include(target)
    .withRules(["target-size"])
    .analyze();
  await page.evaluate(() => scrollTo(0, 0));
  return violations.length === 0;
}

/** What the owner of the verdict tests looks for and rules out. */
const SEARCH = {
  looking_for: ["Office work or customer service in Bonn, 25 hours a week"],
  ruled_out: ["Night shifts", "Temporary employment agencies"],
};
type Search = Record<keyof typeof SEARCH, string[]>;

export type Verdict = {
  verdict: "fits" | "maybe" | "no_fit";
  reason: string;
  quotes?: string[];
  against?: string;
  /** What the person has for each quote, when the verdict does not say it. */
  match?: {
    person: "yes" | "partly" | "no" | "unknown";
    note?: string;
    /** The point in the words of the agent. Without it they are those of the ad. */
    asks?: string;
  }[];
  highlights?: string[];
  check?: string[];
  /** What the ad states. All that is not named here, it does not say. */
  ad?: Partial<Schema<"AdStates">>;
};
const NOT_SAID = { value: "not_said", quote: "" } as const;
const NOTHING_STATED: Schema<"AdStates"> = {
  home_office: NOT_SAID,
  contract: NOT_SAID,
  agency: NOT_SAID,
  pay: { from: null, to: null, per: null, currency: null, quote: "" },
  languages: [],
};

/** Write what is looked for and ruled out anew. */
export async function describeSearch(page: Page, search: Search) {
  const { sections } = await call(page, "/preferences");
  for (const [section, lines] of Object.entries(search))
    await call(page, `/preferences/${section}`, "PUT", {
      expected_version: sections.find(
        (item: { section: string }) => item.section === section,
      ).version,
      items: lines.map((text) => ({ text })),
    });
}

/** What a person has for the points of a job with each verdict. */
const PERSON = {
  fits: { person: "yes", note: "You did this before" },
  maybe: { person: "unknown" },
  no_fit: { person: "no" },
};

/** Judge new jobs as a connected agent by the two search sections. */
export async function judge(
  page: Page,
  verdicts: (Verdict & { job: { id: string; content_version?: number } })[],
  model?: string,
) {
  await describeSearch(page, SEARCH);
  const agent = await call(page, "/tokens", "POST", {
    name: "Claude laptop",
    kind: "agent",
  });
  const { person_version, job_lines } = await call(
    page,
    "/workspace/context?include=background",
  );
  const result = await call(
    page,
    "/jobs/judge",
    "POST",
    {
      person_version,
      model,
      items: verdicts.map(
        ({
          job,
          quotes = [],
          against,
          match,
          verdict,
          reason,
          highlights = [],
          check = [],
          ad,
        }) => {
          const line = Number(
            job_lines
              .find((text: string) => text.endsWith(" " + against))
              ?.split(" ")[0],
          );
          return {
            job_id: job.id,
            content_version: job.content_version,
            verdict,
            reason,
            points: quotes.map((quote, index) => {
              const point = match?.[index] ?? PERSON[verdict];
              return {
                asks: ("asks" in point && point.asks) || quote,
                quote,
                meets: point.person,
                how: "note" in point ? (point.note ?? "") : "",
                facts: against && !index ? [line] : [],
              };
            }),
            rules_out: against ? [{ quote: quotes[0], line }] : [],
            highlights,
            check,
            ad: { ...NOTHING_STATED, ...ad },
            score: { fits: 90, maybe: 60, no_fit: 10 }[verdict],
          };
        },
      ),
    },
    agent.token,
  );
  expect(result.failed, JSON.stringify(result.items)).toBe(0);
}

/** A program that the person connected, making calls with its own key. */
export async function connected(page: Page, name = "Claude laptop") {
  const { token } = await call(page, "/tokens", "POST", {
    name,
    kind: "agent",
  });
  return (path: string, method: string, body: unknown) =>
    call(page, path, method, body, token);
}

/** Mark every verdict as made before a change: the owner edits their search. */
export const outdate = (page: Page) =>
  describeSearch(page, {
    ...SEARCH,
    ruled_out: [...SEARCH.ruled_out, "Work on Sundays"],
  });

const NEW_JOBS: Record<
  "bakery" | "agency" | "warehouse" | "reception" | "office",
  {
    title: string;
    company: string;
    posting: string;
    /** Days since its source published it, where the source says so. */
    posted?: number;
    verdict?: Verdict;
  }
> = {
  bakery: {
    title: "Bakery sales assistant",
    company: "Backhaus Lindner",
    posting:
      "You serve our customers and keep the shop tidy, four mornings a week.",
  },
  agency: {
    title: "Customer service agent",
    company: "Personal Plus",
    posting:
      "We are hiring for one of our clients, an energy supplier. You answer calls and letters.",
    verdict: {
      verdict: "no_fit",
      reason: "An agency hires for a client that is not named.",
      quotes: ["We are hiring for one of our clients"],
      against: "Temporary employment agencies",
    },
  },
  warehouse: {
    title: "Warehouse clerk",
    company: "Rhein Logistik",
    posting:
      "You receive goods and keep the stock lists. The shift runs from 22:00 to 06:00.",
    verdict: {
      verdict: "no_fit",
      reason: "The work is at night, from 22:00 to 06:00.",
      quotes: ["The shift runs from 22:00 to 06:00."],
      against: "Night shifts",
    },
  },
  reception: {
    title: "Receptionist, medical practice",
    company: "Praxis am Hofgarten",
    posting:
      "You welcome patients, answer the phone and plan the appointments of three doctors.",
    posted: 12,
    verdict: {
      verdict: "maybe",
      reason: "Customer service in Bonn, but the ad gives no weekly hours.",
      quotes: ["You welcome patients, answer the phone"],
    },
  },
  office: {
    title: "Office administrator, part-time",
    company: "Hausverwaltung Rheinblick",
    posting:
      "You look after the tenants of 40 buildings by phone and mail. You work 25 hours a week, Monday to Thursday.",
    posted: 3,
    verdict: {
      verdict: "fits",
      reason: "Office work in Bonn for exactly the 25 hours a week you want.",
      quotes: [
        "You work 25 hours a week, Monday to Thursday.",
        "Office administrator, part-time",
      ],
    },
  },
};
export type JudgedJob = keyof typeof NEW_JOBS;

/**
 * New jobs an agent has judged by the search sections: one fits, one maybe,
 * two do not fit and one is not checked. The tag in each posting finds them.
 */
export async function judgedJobs(page: Page, tag = "Bonn office") {
  const made = {} as Record<JudgedJob, { id: string; title: string }>;
  const verdicts: Parameters<typeof judge>[1] = [];
  for (const [name, { verdict, posting, posted, ...fields }] of Object.entries(
    NEW_JOBS,
  )) {
    const job = await call(page, "/jobs", "POST", {
      ...fields,
      location: "Bonn",
      posting: `${posting}\n\nReference: ${tag}.`,
      metadata: posted ? { date_posted: localDay(-posted) } : {},
    });
    made[name as JudgedJob] = job;
    if (verdict) verdicts.push({ job, ...verdict });
  }
  await judge(page, verdicts);
  return made;
}

/** Only the jobs that do not fit are left in New. */
export async function leaveOnlyHidden(page: Page) {
  const { items } = await call(page, "/jobs?triage=new&limit=200");
  const result = await call(page, "/jobs/bulk", "POST", {
    action: "dismissed",
    items: items
      .filter(
        (job: { verdict?: { verdict: string } }) =>
          job.verdict?.verdict !== "no_fit",
      )
      .map((job: { id: string; version: number }) => ({
        id: job.id,
        expected_version: job.version,
      })),
  });
  expect(result.failed).toBe(0);
}

/** The next write to an address is stored, but its answer never comes back. */
export const loseAnswerOf = (page: Page, url: string | RegExp) =>
  page.route(
    url,
    async (route) => {
      await route.fetch();
      await route.abort();
    },
    { times: 1 },
  );

/**
 * chai stops answering, and the page asks again for what it shows. The page
 * was opened with a clock that the test moves.
 */
export async function stopAnswering(page: Page) {
  await page.route("**/api/v1/**", (route) => route.abort());
  await comeBack(page);
  // A read is tried again after one second, and once more after two.
  for (const pause of [1_000, 2_000]) {
    await settled(page);
    await page.clock.fastForward(pause);
  }
}
/**
 * Half a minute passes: what the page shows is read again. An answer that is
 * on its way when the clock jumps would count as one of now, and stay.
 */
export async function poll(page: Page) {
  await settled(page);
  await page.clock.fastForward(31_000);
}
/** The person was in another window and comes back after half a minute. */
export async function comeBack(page: Page) {
  await poll(page);
  await page.evaluate(() => dispatchEvent(new Event("visibilitychange")));
}
/** The line that says from when a page is that could not be read again. */
export const oldLine = (on: Page | Locator) =>
  on.getByRole("status").filter({
    hasText:
      /^(Chai does not answer|This page could not be read again)\. This is from (yesterday, )?\d\d:\d\d\./,
  });
/** chai answers again: the line goes by itself. */
export async function answersAgain(page: Page) {
  await page.unroute("**/api/v1/**");
  await poll(page);
  await expect(oldLine(page)).toHaveCount(0);
}

/** From the next load on the page takes in an answer some frames later, as on a busy computer. */
export const drawLate = (page: Page) =>
  page.addInitScript(() => {
    const later = window.setTimeout;
    window.setTimeout = ((run: TimerHandler, ms?: number, ...rest: unknown[]) =>
      later(run, ms || 100, ...rest)) as typeof window.setTimeout;
  });

/** This browser has no room left: nothing more is kept in it. */
export const fillStore = (page: Page) =>
  page.evaluate(() => {
    for (let size = 1 << 22; size >= 1; size = Math.floor(size / 2))
      for (let more = true; more;)
        try {
          const now = localStorage.getItem("filler") ?? "";
          localStorage.setItem("filler", now + "x".repeat(size));
        } catch {
          more = false;
        }
  });
