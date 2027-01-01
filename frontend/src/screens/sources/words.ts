// What the page about sources says, in words: how a source stands, why a check
// did not work and when chai looks again. No React: tests/where.test.mjs runs
// it directly.
import type { CityDraft } from "./city.ts";
import type { Schema } from "../../api/client.ts";
import {
  capital,
  daysBetween,
  formatNumber,
  formatTime,
  plural,
} from "../../ui/format.ts";
import {
  intervalOf,
  isActive,
  kindOf,
  list,
  marketName,
  number,
  shortUrl,
  siteName,
  text,
  together,
  type CheckView,
  type SourceView,
} from "./model.ts";
import {
  clock,
  inRecovery,
  longAgo,
  waitingReason,
  type Gate,
} from "./waiting.ts";
import type { useSourceTest } from "./queries.ts";

const MINUTES_A_DAY = 1440;

/** "Today, 16:02" or "Yesterday": when a check was, in the list of a source. */
export function checkDay(value: string, now = new Date()) {
  const days = daysBetween(value, now);
  if (days === 0) return `Today, ${formatTime(value)}`;
  return capital(longAgo(value, now).replace(/^on /, ""));
}

/** "6 hours", "45 minutes", "3 days": how often, after "every". */
export function everyWords(minutes: number) {
  if (minutes > MINUTES_A_DAY && minutes % MINUTES_A_DAY === 0)
    return plural(minutes / MINUTES_A_DAY, "day");
  return minutes % 60 === 0
    ? plural(minutes / 60, "hour")
    : plural(minutes, "minute");
}

/** When chai looks into one source: "every 6 hours", "every day at 07:00". */
export function scheduleWords(source: Pick<SourceView, "schedule">) {
  const minutes = intervalOf(source.schedule);
  if (minutes !== null)
    return `every ${everyWords(minutes).replace(/^1 /, "")}`;
  return ["every day", list(source.schedule.times).join(" and ")]
    .filter(Boolean)
    .join(" at ");
}

/** What a source looks into, below its name. Arbeitnow is named by a link. */
export function lookedInto(source: SourceView, labels: Record<string, string>) {
  const { config } = source;
  if (source.kind === "career_ops") return "career-ops";
  switch (kindOf(source)) {
    case "search":
      return [
        text(config.query) && `“${text(config.query)}”`,
        text(config.location) || marketName(text(config.country)),
        together(list(config.providers).map(siteName)),
        config.is_remote === true &&
          list(config.providers).includes("linkedin") &&
          "LinkedIn also includes jobs on site",
      ]
        .filter(Boolean)
        .join(", ");
    case "feed":
      return ["A feed", shortUrl(source.url || text(config.url)).split("/")[0]]
        .filter(Boolean)
        .join(", ");
    case "hn":
      return "Hacker News, the latest “Who is hiring?”";
    case "arbeitnow":
      return config.visa_sponsorship === true
        ? ", jobs with visa sponsorship"
        : "";
    default:
      if (source.kind === "auto")
        return `One company, ${shortUrl(source.url).split("/")[0]}`;
      return `One company, ${labels[source.kind] ?? capital(source.kind)}`;
  }
}

/** A number and its word, which stay on one line. */
const tied = (count: number, word: string) => count && `${count}\u00a0${word}`;

/** What the jobs of a source became: "27 found, 6 circled, 4 applied". */
export function soFar(counts?: Record<string, number> | null) {
  const { found = 0, shortlisted = 0, applied = 0 } = counts ?? {};
  return [
    tied(found, "found"),
    tied(shortlisted, "circled"),
    tied(applied, "applied"),
  ]
    .filter(Boolean)
    .join(", ");
}

const HTTP = /\s*\(?HTTP (\d{3})\)?/;
/** The answers of a site that does not want to be read now. */
const REFUSALS = ["401", "403", "429", "999"];

/** Why a check did not work, from what the server kept of it. */
export function failure(error: string) {
  const code = HTTP.exec(error)?.[1];
  if ((code && REFUSALS.includes(code)) || /\bblocked\b/i.test(error))
    return {
      blocked: true,
      away: false,
      short: "Blocked by the site",
      title: "The site blocked the last check",
      said: "This happens, and it usually passes.",
    };
  const away = /could not be reached/i.test(error);
  return {
    blocked: false,
    away,
    short: away ? "Could not be reached" : "Could not be read",
    title: away
      ? "Chai could not reach the site"
      : "Chai could not read this source",
    said: /returned HTTP/.test(error)
      ? "The site answered with an error."
      : error.replace(HTTP, "").trim() || "The site gave no reason.",
  };
}

/** The ads a check read, those of them that chai did not have, and those it could not use. */
function numbersOf(counts: unknown) {
  const { received, created, invalid } = (counts ?? {}) as Record<
    string,
    unknown
  >;
  const unread = number(invalid);
  return { found: number(received) - unread, fresh: number(created), unread };
}

/** Why a check that worked did not read everything, or "". */
function notAll(check: Partial<CheckView>) {
  const { unread } = numbersOf(check.counts);
  const office = check.tasks?.find(
    (task) => task.provider === "workday" && task.state === "succeeded",
  )?.error;
  return `${unread ? ` ${plural(unread, "ad")} could not be read.` : ""}${office ? ` ${office}` : ""}${notComplete(check)}`;
}

/** Why there is more on the site than the check brought, or "". */
function notComplete(check: Partial<CheckView>) {
  if (check.partial !== true) return "";
  const reason = check.tasks?.find(
    (task) => task.provider === "career_ops",
  )?.error;
  if (reason) return ` Incomplete. ${reason}`;
  const counts = (check.counts ?? {}) as Record<string, unknown>;
  const without = number(counts.unavailable_descriptions);
  const skipped = number(counts.skipped_ads);
  const firstPage = number(counts.first_page_limit);
  if (firstPage)
    return (
      ` Chai reads the first ${firstPage} ads. Narrow the search on Google Careers by title or city.` +
      (skipped
        ? ` Chai could not read ${plural(skipped, "ad")} on this list.`
        : "")
    );
  if (skipped)
    return ` The list is incomplete because chai could not read ${plural(skipped, "ad")}.`;
  const listed = number(counts.listed);
  const postponed = number(counts.postponed_descriptions);
  return ` Not complete: ${
    postponed
      ? `chai has looked at ${listed - postponed} of ${listed} ads. ${plural(postponed, "ad")} still ${postponed === 1 ? "needs" : "need"} a check.`
      : without
        ? `${plural(without, "ad")} had no text.`
        : "it has more ads than chai reads at once."
  }`;
}

/** Whether chai had no internet, which says nothing about the site. */
export const noInternet = (error: unknown) =>
  text(error).startsWith("The network is unavailable");

/** Where a check stands that is not over. */
function underWay(check: Partial<CheckView>, now = new Date()) {
  const cut = check.tasks?.find(({ error }) => noInternet(error));
  if (check.state === "queued" && cut)
    return `No internet. Chai tries again${cut.next_run_at ? ` at ${clock(cut.next_run_at, now)}` : " in a minute"}`;
  if (check.state === "queued")
    return check.started_at ? "Waiting to go on" : "Waiting for its turn";
  const { found } = numbersOf(check.counts);
  const listed = number(check.counts?.listed);
  if (!found) return "Checking now";
  return `Checking now, ${found} found so far${listed ? ` among ${listed} ads` : ""}`;
}

/** The fresh jobs of a check, after its moment or its number. */
const freshWords = (counts: unknown) =>
  tied(numbersOf(counts).fresh, "new") || "nothing new";

/** What a check brought, and how much of it is new: "23 found, 10 new". */
const broughtWords = (counts: unknown) => {
  const { found } = numbersOf(counts);
  return `${found ? `${tied(found, "found")}, ` : ""}${freshWords(counts)}`;
};

export interface Standing {
  is:
    | "checking"
    | "waiting"
    /** It waits because every check is paused. */
    | "held"
    /** The site gives nothing that chai could check by itself. */
    | "unable"
    | "failed"
    | "paused"
    | "new"
    | "works";
  /** Its line in the list. */
  line: string;
}

/** Whether chai opens an address here that somebody typed. */
export const isTyped = ({ kind }: SourceView) =>
  kind === "auto" || kind === "rss";

/** A paused search can have different sites now from the ones checked last time. */
export const pausedSearch = (source: SourceView) =>
  !source.enabled && source.kind === "sites";

/** A first visit needs the person to see the address or the search sites’ terms. */
export const notStarted = (source: SourceView) =>
  !source.enabled &&
  !source.last_run_at &&
  !source.last_run &&
  (isTyped(source) || source.kind === "sites");

/** Who paused a source. */
function pausedBy(source: SourceView, gate: Gate) {
  if (source.managed) return "Turned off";
  if (notStarted(source)) return "Not started yet";
  return gate.automation?.recovery?.sources.includes(source.id)
    ? "Paused by chai"
    : "Paused by you";
}

/** How a source stands now. */
export function standing(
  source: SourceView,
  gate: Gate = {},
  now = new Date(),
): Standing {
  const run = source.last_run ?? null;
  if (run && isActive(run.state)) {
    const why = source.managed && waitingReason(source.kind, gate, now);
    if (run.state === "queued" && why)
      return {
        is:
          gate.collection?.enabled === false &&
          !gate.automation?.paused &&
          !inRecovery(gate)
            ? "held"
            : "waiting",
        line: `Waiting: ${why}`,
      };
    return {
      is: run.state === "queued" ? "waiting" : "checking",
      // A check that was asked for goes on when its source is paused.
      line: source.enabled
        ? underWay(run, now)
        : `${pausedBy(source, gate)}. ${underWay(run, now)}`,
    };
  }
  if (!source.automatic_collection)
    return { is: "unable", line: "Chai cannot check it by itself" };
  if (!source.enabled) return { is: "paused", line: pausedBy(source, gate) };
  if (source.access_refused)
    return { is: "failed", line: "Automatic checks paused" };
  const when =
    text(run?.finished_at) || text(run?.started_at) || text(source.last_run_at);
  const since = when && longAgo(when, now);
  const outcome = run?.state ?? source.last_outcome;
  if (outcome === "cancelled")
    return { is: "works", line: ["Stopped", since].filter(Boolean).join(" ") };
  if (outcome === "failed" || (source.last_error && outcome !== "succeeded"))
    return {
      is: "failed",
      line: [failure(source.last_error ?? "").short, since]
        .filter(Boolean)
        .join(", "),
    };
  if (!since) return { is: "new", line: "Not checked yet" };
  const why = notAll(run ?? {});
  const words = kindOf(source) === "search" ? broughtWords : freshWords;
  return {
    is: "works",
    // Two searches often find the same ad, so what is new says little alone.
    line: `${capital(since)}, ${words(run?.counts ?? source.last_counts)}${why && "."}${why}`,
  };
}

/**
 * What one check of a source found, or why it did not work. `brief` where the
 * reason stands above it already.
 */
export function checkWords(check: CheckView, brief = false) {
  if (isActive(check.state)) return underWay(check);
  if (check.state === "cancelled") return "Stopped";
  if (check.state === "failed") {
    const error =
      check.tasks?.map((task) => text(task.error)).find(Boolean) ?? "";
    const { blocked, away, short, said } = failure(error);
    return brief || blocked || away ? short : `${short}. ${said}`;
  }
  if (check.unchanged) return "Nothing changed since the check before";
  const why = notAll(check);
  if (numbersOf(check.counts).found)
    return `${broughtWords(check.counts)}${why && "."}${why}`;
  return why.trim() || "Nothing found";
}

/** Which of several sites refused, when the others answered. */
export function onlySome(source: SourceView, check?: CheckView) {
  const asked = list(source.config.providers);
  const tasks = check?.state === "failed" ? check.tasks : [];
  const names = (failed: boolean) =>
    asked.filter((site) =>
      tasks.some(
        (task) =>
          task.provider === site && (task.state === "failed") === failed,
      ),
    );
  const refused = names(true);
  const answered = names(false);
  if (!refused.length || !answered.length) return "";
  return `It was ${together(refused.map(siteName))}. ${together(answered.map(siteName))} answered.`;
}

/** How all sources stand, in one or two sentences. */
export function overview(sources: SourceView[], gate: Gate = {}) {
  const all = sources.length;
  const is = sources.map((source) => {
    const { is } = standing(source, gate);
    if (
      is === "works" &&
      source.kind === "career_ops" &&
      source.last_run?.partial
    )
      return "partial";
    const waits = is === "waiting" || is === "held";
    // One that waits for its very first check is new to the person.
    return waits && !source.last_run_at ? "new" : is;
  });
  const of = (...kinds: (typeof is)[number][]) =>
    is.filter((kind) => kinds.includes(kind)).length;
  const works = of("works");
  if (works === all)
    return all === 1 ? "Your source works." : `All ${all} sources work.`;
  if (all > 1 && of("paused") === all) return `All ${all} sources are paused.`;
  if (all > 1 && of("new") === all)
    return `You have ${all} sources, new and not checked yet.`;
  const blocked = sources.filter(
    (source, index) =>
      is[index] === "failed" &&
      (source.access_refused || failure(source.last_error ?? "").blocked),
  ).length;
  const rest = (
    [
      [blocked, "was blocked", "were blocked"],
      [of("partial"), "was partly read", "were partly read"],
      [of("failed") - blocked, "could not be read", "could not be read"],
      [of("unable"), "cannot be checked by chai", "cannot be checked by chai"],
      [of("checking"), "is being checked", "are being checked"],
      [
        of("waiting", "held"),
        "waits for its next check",
        "wait for their next check",
      ],
      [of("new"), "is new and not checked yet", "are new and not checked yet"],
      [of("paused"), "is paused", "are paused"],
    ] as const
  ).filter(([count]) => count);
  if (all === 1)
    return is[0] === "new"
      ? "Your source has not been checked yet."
      : `Your source ${rest[0][1]}.`;
  const head = works
    ? `${plural(works, "source")} ${works === 1 ? "works" : "work"}.`
    : of("failed", "unable")
      ? `None of ${all} sources works right now.`
      : `You have ${all} sources.`;
  const each = rest.map(
    ([count, one, many]) => `${count} ${count === 1 ? one : many}`,
  );
  return `${head} ${each.join(", ")}.`;
}

/** What needs a look first, then what works, then what is paused. */
export function inOrder(sources: SourceView[]) {
  const rank = (source: SourceView) => {
    const { is } = standing(source);
    if (is === "failed" || is === "unable") return 0;
    return source.enabled ? 1 : 2;
  };
  return [...sources].sort(
    (a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name),
  );
}

type Counted = Pick<
  Schema<"SourcePreviewResult">,
  "listed" | "on_list" | "read" | "whole_list" | "diagnostics"
> & { filters: Schema<"Filters"> };

/** Skipped ads can be anywhere on the list, unlike jobs beyond a page limit. */
const skippedAds = (diagnostics: Counted["diagnostics"] = []) =>
  diagnostics.some((item) => number(item.skipped_ads) > 0);

/** How much of the company's list the place counts cover. */
export function readWords({ whole_list, read, on_list, diagnostics }: Counted) {
  if (whole_list) return;
  if (skippedAds(diagnostics) && read != null) {
    if (!on_list || read === on_list) return plural(read, "ad");
    return `${formatNumber(read)} of ${plural(on_list, "ad")}`;
  }
  const of = on_list ? ` of ${formatNumber(on_list)}` : "";
  return `the first ${formatNumber(read)}${of} ads`;
}

/** How many jobs of a company fit, among those chai could read. */
export function fitWords({
  listed,
  on_list,
  read,
  whole_list,
  diagnostics,
  filters: { locations = [], titles = [], exclude_titles = [] },
}: Counted) {
  if (read && listed != null && skippedAds(diagnostics)) {
    if (read === 1)
      return `The job chai could read ${listed ? "fits" : "does not fit"}`;
    const jobs = plural(read, "readable job");
    if (!listed) return `None of the ${jobs} fits`;
    return `${formatNumber(listed)} of ${jobs} ${listed === 1 ? "fits" : "fit"}`;
  }
  const words = titles.length + exclude_titles.length > 0;
  const all = whole_list ? on_list : read;
  if (!all || (whole_list ? listed === all : !words && !locations.length))
    return "";
  // Of a long list only the first page is read, and nobody knows about the rest.
  const jobs = `${whole_list ? "" : "the first "}${formatNumber(all)} jobs`;
  if (listed)
    return `${formatNumber(listed)} of ${jobs} ${listed === 1 ? "fits" : "fit"}`;
  if (all === 1) return "The only job there does not fit";
  const none = `None of ${whole_list ? "the " : ""}${jobs}`;
  if (words) return `${none} fits`;
  return `${none} is in ${locations.length === 1 ? "this place" : "these places"}`;
}

/** The heading of a test: what it is doing or what it found. */
export function testWords(
  {
    phase,
    result,
    error,
    uncounted,
  }: Pick<
    ReturnType<typeof useSourceTest>,
    "phase" | "result" | "error" | "uncounted"
  >,
  cities: CityDraft[] = [],
) {
  if (phase === "listing") return "Looking there now";
  if (
    result?.filters.circles?.length &&
    !error &&
    !result.diagnostics.some(
      (d) => d.state === "error" || d.state === "deferred",
    )
  ) {
    const near = result.place_matches.filter(
      (job) => job.match === "near",
    ).length;
    const picked = cities.filter((city) => city.picked);
    return (
      plural(near, "job") +
      (picked.length === 1
        ? " within " + picked[0].km + " km of " + picked[0].text
        : " within your distances")
    );
  }
  const fits = result && !uncounted && fitWords(result);
  if (fits) return fits;
  // Without a count for the ticks, the number of the whole list is still true.
  const all =
    (uncounted || !result?.filters.titles?.length) &&
    (result?.on_list ?? result?.read);
  const count = all || (result?.listed ?? result?.total ?? 0);
  if (count) return `${plural(count, "job")} found`;
  const silent = (result?.diagnostics ?? []).some(
    ({ state }) => state === "deferred" || state === "error",
  );
  return error || silent
    ? "Chai could not look there now"
    : "No jobs found there today";
}
