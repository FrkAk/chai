// What Jobs reads from its address and shows, in words: the list and its
// filters, the request for it, and what stands on an ad of it. facts.ts has the
// words of the open job. No React and no requests: tested directly (tests/jobs.test.mjs).
import type { Schema } from "../../api/client";
import type { operations } from "../../api/schema";
import {
  ago,
  capital,
  dayStart,
  daysBetween,
  formatNumber,
  formatTime,
  fullDay,
  isoDay,
  plural,
} from "../../ui/format.ts";
import { languageName } from "../../ui/languages.ts";
import { OLDEST_CHECKED } from "../../shell/limit.ts";
import { sourceName } from "../sources/labels.ts";
import { dayText } from "./summary.ts";

export { jobLink } from "./link.ts";
export { capMarks, VERDICTS } from "./summary.ts";

export type JobSummary = Schema<"JobSummary">;
export type Job = Schema<"Job">;
export type ListQuery = NonNullable<
  operations["jobs_list"]["parameters"]["query"]
>;

type Section = "new" | "dismissed" | "all";

/** Every new job is in one group and may also be unlisted. */
export const GROUPS = [
  { id: "relevant", label: "Worth a look" },
  { id: "unchecked", label: "Not checked" },
  { id: "hidden", label: "Hidden" },
  { id: "unlisted", label: "No longer listed" },
  { id: "all", label: "All new" },
] as const;
export type Group = (typeof GROUPS)[number]["id"];
export const groupLabel = (group: Group) =>
  GROUPS.find((item) => item.id === group)!.label;

/** The filters of the address; each narrows the list and shows as a chip. */
const FILTERS = [
  "circle",
  "location",
  "work_mode",
  "employment",
  "source",
  "company",
  "posting_language",
  "requires",
  "created_since",
  "signal",
  "dismissed_by",
  "only_with_pay",
  "hide_unspoken",
] as const;
export type FilterKey = (typeof FILTERS)[number];

/** The orders of a list, which the server knows by the same names. */
export type Sort = "best" | "found" | "dismissed";

/** The screen's state, read from `#jobs?section=…&job=…&q=…`. */
export interface View {
  section: Section;
  /** The group of New on screen; "" while New has no groups. */
  group: Group | "";
  job: string;
  q: string;
  sort: Sort;
  /** The page of a long list, from 1. */
  page: number;
  /** The page to return to from jobs with unclear places. */
  unclear?: number;
  filters: Record<FilterKey, string>;
}

/** Without any filter. */
export const NO_FILTERS = Object.fromEntries(
  FILTERS.map((key) => [key, ""]),
) as Record<FilterKey, string>;

/**
 * The view of an address. `grouped`: a new job has a verdict, so the new jobs
 * open on Worth a look; otherwise they are one list and a group in the address
 * is ignored. `spoken`: checks that name unspoken requirements are left out unless the address
 * says no.
 */
export function readView(
  query: URLSearchParams,
  grouped = false,
  spoken = false,
): View {
  const section = query.get("section");
  const filters = Object.fromEntries(
    FILTERS.map((key) => [key, query.get(key) ?? ""]),
  ) as Record<FilterKey, string>;
  // Old links can name the same language as a facet under a different tag.
  for (const key of ["posting_language", "requires"] as const) {
    const tag = filters[key].trim();
    if (/^[a-z]{2,3}(-|$)/i.test(tag)) {
      try {
        filters[key] = new Intl.Locale(tag).language;
      } catch {
        // Leave an unreadable filter in place so the person can clear it.
      }
    }
  }
  const tab: Section =
    section === "dismissed" || section === "all" ? section : "new";
  const asked = GROUPS.find((item) => item.id === query.get("verdict"));
  const group = tab === "new" && grouped ? (asked?.id ?? "relevant") : "";
  const list = { section: tab, group } as const;
  if (spoken && tab === "new") filters.hide_unspoken ||= "true";
  return {
    ...list,
    unclear: Math.max(0, Math.trunc(Number(query.get("unclear")))) || undefined,
    job: query.get("job") ?? "",
    q: query.get("q") ?? "",
    sort: tab === "new" && query.get("sort") === "found" ? "found" : SORT[tab],
    page: Math.max(1, Math.trunc(Number(query.get("page"))) || 1),
    filters,
  };
}

type ListOf = Pick<View, "section" | "group">;

/** The order a list opens with. Only the new jobs have another one. */
const SORT: Record<Section, Sort> = {
  new: "best",
  dismissed: "dismissed",
  all: "found",
};

/**
 * The two orders of the new jobs. Without a verdict the best match is a title
 * like the person's. In Hidden nothing fits better, so there is no choice.
 */
export const sortsOf = ({ section, group }: ListOf) =>
  section === "new" && group !== "hidden"
    ? [
        {
          value: "best" as Sort,
          label: !group || group === "unchecked" ? "Your titles" : "Best match",
        },
        { value: "found" as Sort, label: "Date found" },
      ]
    : null;

/** The address of a view: only what differs from the defaults is written. */
export function viewQuery(view: View): Record<string, string | undefined> {
  const query: Record<string, string | undefined> = {
    ...(view.unclear && { unclear: String(view.unclear) }),
    section: view.section === "new" ? undefined : view.section,
    verdict: view.group === "relevant" ? undefined : view.group || undefined,
    q: view.q || undefined,
    sort: view.sort === SORT[view.section] ? undefined : view.sort,
    page: view.page > 1 ? String(view.page) : undefined,
    job: view.job || undefined,
  };
  for (const key of FILTERS) {
    if (key === "dismissed_by" && view.section !== "dismissed") continue;
    query[key] = view.filters[key] || undefined;
  }
  return query;
}

/** Whether any filter (search included) narrows the list. */
export const narrowed = (view: View) =>
  !!view.q || FILTERS.some((key) => activeFilter(view, key));

/** Who put a job aside is a group of its own, unless it names one agent. */
const activeFilter = (view: View, key: FilterKey) =>
  !!view.filters[key] &&
  view.filters[key] !== "no" &&
  (key !== "dismissed_by" ||
    (view.section === "dismissed" && !groupOfAside(view)));

/** The group of what was put aside; "" is every one. */
export const groupOfAside = ({ filters }: Pick<View, "filters">) =>
  filters.dismissed_by in ASIDE ? filters.dismissed_by : "";

/** A list as long as this stays on one page. */
const ONE_PAGE = 100;
/** A longer one is read page by page. */
export const PAGE = 36;
/** This many jobs are read at once, which for most lists is every one. */
const READ = 1000;
/** How many jobs a page needs: its own, those before it and the next ones. */
const readTo = (page: number) => (page + 1) * PAGE;

/** The list request of a view. */
export function listQuery(view: View): ListQuery {
  const { filters } = view;
  const query: ListQuery = {
    // From the first job on: what a page shows is cut from what is held, and
    // what came in is counted against it (`keepStill`).
    limit: Math.ceil(readTo(view.page) / READ) * READ,
    sort: view.sort,
    include_counts: true,
    // Always named, so the list says how many jobs the switch would hide.
    hide_unspoken_required: filters.hide_unspoken === "true",
  };
  query.unclear = !!view.unclear;
  if (filters.circle) {
    const [city, km] = filters.circle.split(",");
    query.city_id = Number(city);
    query.km = Number(km);
  }
  if (view.section !== "all") query.triage = view.section;
  if (view.group && view.group !== "all") query.verdict = view.group;
  if (view.q.trim()) query.q = view.q.trim();
  for (const key of [
    "source",
    "company",
    "location",
    "posting_language",
    "requires",
  ] as const)
    if (filters[key]) query[key] = filters[key];
  if (filters.work_mode in WORK_PLACES)
    query.work_mode = filters.work_mode as ListQuery["work_mode"];
  if (filters.employment in EMPLOYMENTS)
    query.employment = filters.employment as ListQuery["employment"];
  if (filters.only_with_pay === "true") query.only_with_pay = true;
  if (filters.only_with_pay === "unknown") query.only_with_pay = "unknown";
  // A day of the address starts at local midnight.
  if (filters.created_since)
    query.created_since = /^\d{4}-\d{2}-\d{2}$/.test(filters.created_since)
      ? dayStart(filters.created_since)
      : filters.created_since;
  if (filters.signal === "incomplete") query.complete = false;
  else if (filters.signal)
    query.signal = filters.signal as NonNullable<ListQuery["signal"]>;
  if (view.section === "dismissed" && filters.dismissed_by)
    query.dismissed_by = filters.dismissed_by;
  return query;
}

/* ------------------------------------------------------------ the filters */

export const WORK_PLACES: Record<string, string> = {
  remote_or_hybrid: "Remote or hybrid",
  onsite: "On site",
  unknown: "Not known",
};
export const EMPLOYMENTS: Record<string, string> = {
  full_time: "Full time",
  part_time: "Part time",
  working_student: "Working student",
  internship: "Internship",
  freelance: "Freelance",
  permanent: "Permanent",
  fixed_term: "Fixed term",
  unknown: "Not known",
};
export const SIGNALS: Record<string, string> = {
  likely_duplicate: "Possible duplicate",
  no_longer_listed: "No longer listed",
  language_required: "Needs a language",
  incomplete: "Text incomplete",
};
/** The groups of what was put aside, by who did it. */
export const ASIDE: Record<string, string> = {
  owner: "By you",
  agent: "By AI",
  system: "By a source",
  unknown: "Not known",
};

/** Where a job came from: "LinkedIn", "Greenhouse", "Added one by one". */
export function sourceLabel(job: Pick<JobSummary, "source" | "metadata">) {
  const meta = job.metadata ?? {};
  return sourceName(String(job.source || meta.source || meta.ats || "manual"));
}

/** What the list is narrowed to, in the words on the page. */
export interface Chip {
  key: FilterKey | "q";
  words: string;
}
export function chipsOf(view: View, now = new Date()): Chip[] {
  const { filters } = view;
  const words: Record<FilterKey, string> = {
    circle: "Distance",
    location: filters.location,
    work_mode:
      filters.work_mode === "unknown"
        ? "Work place not known"
        : WORK_PLACES[filters.work_mode],
    employment:
      filters.employment === "unknown"
        ? "Job type not known"
        : EMPLOYMENTS[filters.employment],
    source: `From ${sourceName(filters.source)}`,
    company: filters.company,
    posting_language: `In ${languageName(filters.posting_language)}`,
    requires:
      filters.requires === "unknown"
        ? "Language needed not known"
        : `Needs ${languageName(filters.requires)}`,
    created_since: foundSince(filters.created_since, now),
    signal: SIGNALS[filters.signal],
    dismissed_by: `By ${filters.dismissed_by.replace(/^agent:/, "")}`,
    only_with_pay:
      filters.only_with_pay === "unknown" ? "Pay not known" : "With pay",
    hide_unspoken: "Only languages I speak",
  };
  const chips: Chip[] = FILTERS.filter((key) => activeFilter(view, key)).map(
    (key) => ({ key, words: words[key] || filters[key] }),
  );
  if (view.q) chips.unshift({ key: "q", words: `\u201c${view.q}\u201d` });
  return chips;
}

/** The days of the Found filter, as `created_since` dates. */
export function foundChoices(now = new Date()) {
  const day = (back: number) => {
    const date = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    date.setDate(date.getDate() - back);
    return isoDay(date);
  };
  return [
    { value: day(6), label: "In the last 7 days", chip: "Last 7 days" },
    { value: day(0), label: "Today", chip: "Found today" },
    { value: day(29), label: "In the last 30 days", chip: "Last 30 days" },
  ];
}
/** The same in the words of the page; another day as "Since 3 December". */
export function foundSince(value: string, now = new Date()) {
  const choice = foundChoices(now).find((item) => item.value === value);
  if (choice) return choice.chip;
  return Number.isNaN(Date.parse(value))
    ? value
    : `Since ${dayText(value, now)}`;
}

/* ---------------------------------------------------------------- the list */

/** The ads of a list as far as it was read, in the order they are shown in. */
export interface Screen<Row> {
  /** Whether the list is read page by page: decided once, when it is opened. */
  paged: boolean;
  /** Whether the list had more when it was last read on. */
  more: boolean;
  /** With those the person has decided about: Undo puts one back in its place. */
  rows: Row[];
}

/**
 * A list stays still while it is read, on all its pages. An ad on the `screen`
 * keeps its place, also when the last read no longer has it. What arrived above
 * or between them waits (`held`) until it is asked for. What comes below fills a
 * short list. One that was not read whole is read on when a page needs more:
 * whatever it does not have yet goes to its end, so nobody who reads to the last
 * page misses a job or meets one twice. The `selected` job is on the screen
 * already, so it takes its place at once. Without an ad there is nothing to hold
 * still. `out` are the jobs the person has decided about. Unchanged, the same
 * screen comes back.
 */
export function keepStill<Row extends { id: string }>(
  screen: Screen<Row> | null,
  { items, total }: { items: readonly Row[]; total: number },
  {
    out = new Set(),
    selected = "",
    page = 1,
  }: { out?: ReadonlySet<string>; selected?: string; page?: number } = {},
) {
  const before = screen?.rows ?? [];
  const shown = before.filter(({ id }) => !out.has(id)).length;
  const paged = screen && shown ? screen.paged : page > 1 || total > ONE_PAGE;
  const now = new Map(items.map((item) => [item.id, item]));
  const known = new Set(before.map(({ id }) => id));
  const last = shown
    ? items.reduce((at, { id }, index) => (known.has(id) ? index : at), -1)
    : -1;
  const readsOn = !shown || (paged && screen!.more && shown < readTo(page));
  // Without one of its ads in the list nobody knows what is below them.
  const fills = !paged && last >= 0 && total <= ONE_PAGE;
  const rows = before.map((row) => now.get(row.id) ?? row);
  const held: Row[] = [];
  items.forEach((item, index) => {
    if (known.has(item.id) || out.has(item.id)) return;
    if (shown && item.id === selected && (index < last || !paged)) {
      const next = items.slice(index).find(({ id }) => known.has(id));
      const at = rows.findIndex(({ id }) => id === next?.id);
      rows.splice(at < 0 ? rows.length : at, 0, item);
    } else if (readsOn || (fills && index > last)) rows.push(item);
    // What the list had below what was read only moved up: it is read later.
    else if (!screen!.more || last < 0 || index < last) held.push(item);
  });
  const more = readsOn
    ? total > items.filter(({ id }) => !out.has(id)).length
    : screen!.more;
  const same =
    screen?.paged === paged &&
    screen.more === more &&
    rows.length === before.length &&
    rows.every((row, index) => row === before[index]);
  return { screen: same ? screen : { paged, more, rows }, held };
}

/**
 * Whether the ads on the `screen` stand in another order in the last read. One
 * that does not fit only went down to its end, which is no news.
 */
export function reordered(
  screen: readonly JobSummary[],
  items: readonly JobSummary[],
) {
  const places = new Map(screen.map(({ id }, index) => [id, index]));
  const now = items.flatMap((job) =>
    isHidden(job) ? [] : (places.get(job.id) ?? []),
  );
  return now.some((at, index) => at < now[index - 1]);
}

/** The ads of one page. */
export function onPage<Row extends { id: string }>(
  { paged, rows }: Pick<Screen<Row>, "paged" | "rows">,
  page: number,
) {
  return paged ? rows.slice((page - 1) * PAGE, page * PAGE) : rows;
}

/** Said in the place of an ad whose job was forgotten or merged. */
export const DELETED = "No longer here";

/**
 * Where a job is that a list no longer has: "Now in Hidden". Nothing while it
 * still belongs to the list, only further down. `job` is null without one.
 */
export function whereTo(
  view: Pick<View, "section" | "group" | "filters">,
  job: JobSummary | null,
) {
  if (!job) return DELETED;
  const { section, group } = view;
  if (section === "all") return "";
  if (job.triage !== section)
    return job.triage === "shortlisted"
      ? "Circled"
      : job.triage === "new"
        ? "Taken back"
        : `Put aside. ${asideLine(job.dismissal)}`;
  if (section === "dismissed") {
    const by = job.dismissal?.by?.replace(/:.*/, "") || "unknown";
    const asked = groupOfAside(view);
    return asked && asked !== by
      ? `Now put aside ${(ASIDE[by] ?? "").replace("By", "by")}`
      : "";
  }
  if (group === "unlisted")
    return job.signals.no_longer_listed ? "" : "Listed again";
  const at = job.group?.name;
  return !at || !group || group === "all" || group === at
    ? ""
    : `Now in ${groupLabel(at)}`;
}

/** What arrived while the page was read. */
export function arrivals(section: Section, held: number) {
  const count = `${formatNumber(held)}${held < READ ? "" : " or more"}`;
  const one = held === 1;
  return section === "dismissed"
    ? `${count} more ${one ? "job was" : "jobs were"} put aside`
    : `${count} new ${one ? "job" : "jobs"} came in`;
}

/**
 * The job to show once `id` leaves the list: the next row, or the previous
 * one at the end; "" when it was the only one.
 */
export function neighbor(ids: readonly string[], id: string) {
  const index = ids.indexOf(id);
  if (index < 0) return ids[0] ?? "";
  return ids[index + 1] ?? ids[index - 1] ?? "";
}

/**
 * `ids` with `id` in it: a job that left the list through a change elsewhere
 * keeps the place it had in `order`, the last one that held it, so the next
 * key moves on from there and not from the top.
 */
export function around(
  ids: readonly string[],
  order: readonly string[],
  id: string,
) {
  const place = order.indexOf(id);
  if (place < 0 || ids.includes(id)) return ids;
  const left = new Set(ids);
  const after = order.slice(place).find((item) => left.has(item));
  const at = after ? ids.indexOf(after) : ids.length;
  return [...ids.slice(0, at), id, ...ids.slice(at)];
}

/** What can be done with a job of a list; `unkeep` undoes `keep`. */
export type Action = Schema<"JobBulk">["action"] | "keep" | "unkeep";

/**
 * Whether a job still stands as the person saw it when they chose what to do
 * with it: in the same tab and, while it is new, in the same group with the
 * same verdict, or without one still listed or not.
 */
export const unmoved = (seen: JobSummary, now: JobSummary | undefined) =>
  now?.triage === seen.triage &&
  (seen.triage !== "new" ||
    (now.group?.name === seen.group?.name &&
      now.verdict?.verdict === seen.verdict?.verdict &&
      (!!now.verdict ||
        now.signals.no_longer_listed === seen.signals.no_longer_listed)));

/** What a change elsewhere can alter in a job; equal while nothing has. */
export const stateOf = ({
  version,
  signals,
  triage,
  application,
  verdict,
  group,
}: JobSummary) =>
  JSON.stringify([
    version,
    signals.no_longer_listed,
    triage,
    application?.stage,
    verdict?.judged_at,
    verdict?.kept_at,
    verdict?.outdated,
    group,
  ]);

/** Whether a job leaves the list of `view` with this action. */
export function leaves({ section, group }: ListOf, action: Action) {
  if (action === "keep") return group === "hidden";
  if (section === "new") return action !== "new";
  if (section === "dismissed") return action !== "dismissed";
  return false;
}

/* ------------------------------------------------------------ the verdicts */

/** Whether a new job is hidden until the person keeps it. */
export const isHidden = (job: JobSummary) => job.group?.name === "hidden";

/**
 * The jobs in each group of New, without the ones just decided, which the
 * counts of the server still hold: a kept job is relevant, any other is gone.
 */
export function groupCounts(
  counts: Schema<"JobCounts">,
  decided: readonly { job: JobSummary; action: Action }[] = [],
) {
  const left = { ...counts.verdicts, close: counts.close, all: counts.new };
  for (const { job, action } of decided) {
    const { name: group, why } = job.group!;
    left[group] -= 1;
    if (why === "failed") left.unchecked_failed -= 1;
    else if (why === "old") left.unchecked_old -= 1;
    else if (group === "unchecked" && job.signals.no_longer_listed)
      left.unchecked_unlisted_fresh -= 1;
    if (group === "hidden" && job.verdict?.outdated) left.hidden_outdated -= 1;
    if (action === "keep") left.relevant += 1;
    else {
      left.all -= 1;
      if (job.signals.no_longer_listed) left.unlisted -= 1;
    }
  }
  return left;
}

/** Said when a filter matches no job of a group. */
export const NO_MATCH: Record<Group, string> = {
  relevant: "Nothing worth a look matches",
  unchecked: "No unchecked ad matches",
  hidden: "Nothing hidden matches",
  unlisted: "No unlisted ad matches",
  all: "No ad matches",
};

/** "Other new jobs that match: 5 not checked, 2 hidden. Of these, 1 is no longer listed." */
export function othersLine(
  counts: ReturnType<typeof groupCounts>,
  others: readonly Group[],
) {
  const parts = others.map(
    (id) => `${counts[id]} ${groupLabel(id).toLowerCase()}`,
  );
  const gone = counts.unlisted;
  return `Other new jobs that match: ${parts.join(", ")}.${
    gone
      ? ` Of these, ${gone} ${gone === 1 ? "is" : "are"} no longer listed.`
      : ""
  }`;
}

/**
 * The line beside the name of the page: the day, or how many jobs it shows.
 * The day and what is new since stand apart: a phone has room for the second.
 */
export function mastLine(
  view: View,
  {
    total,
    all,
    fresh,
    close,
    grouped,
  }: {
    /** The jobs that match, in every group. */
    total?: number;
    /** The same without a filter. */
    all?: number;
    /** The new jobs found since yesterday began, without those decided on. */
    fresh?: number;
    /** The jobs with a title like the person's; null without job titles. */
    close?: number | null;
    grouped: boolean | null;
  },
  now = new Date(),
): string | [day: string, fresh: string] {
  const known = total !== undefined && all !== undefined;
  const some = (what: string) =>
    narrowed(view) && known
      ? `${formatNumber(total)} of ${formatNumber(all)} ${what}`
      : `${formatNumber(total ?? 0)} ${what}`;
  if (view.section === "dismissed")
    return known ? `${some("put aside")}. Nothing here is deleted.` : "";
  if (view.section === "all")
    return known
      ? `${some(all === 1 ? "job" : "jobs")}, ${ORDER[view.sort]}`
      : "";
  if (narrowed(view) && known) return some(all === 1 ? "new job" : "new jobs");
  if (grouped === false && total) {
    // Without such a title the list has the last found first.
    const sort = view.sort === "best" && !close ? "found" : view.sort;
    return `${plural(total, "job")}, ${ORDER[sort]}`;
  }
  if (total && total > ONE_PAGE) return plural(total, "new job");
  const today = fullDay(isoDay(now), now);
  return fresh
    ? [`${today}.`, `${formatNumber(fresh)} new since yesterday.`]
    : today;
}
/** The order of a list without a verdict, after how many it has. */
const ORDER: Record<string, string> = {
  best: "your job titles first",
  found: "last found first",
};

/**
 * What stands above `total` unchecked jobs, `close` of them with a title like
 * the person's, and the words of the way to those titles.
 */
export function titlesLine(close: number | null, total: number) {
  if (close === null)
    return {
      says: "Name your job titles, and ads like them stand first.",
      act: "Name them",
    };
  const some = `${formatNumber(close)} of ${formatNumber(total)}`;
  return {
    says: !close
      ? "None of these has a title like yours. The last found stand first."
      : close >= total
        ? "All of these have a title like yours. The last found stand first."
        : close === 1
          ? `${some} has a title like yours. It stands first.`
          : `${some} have a title like yours. They stand first.`,
    act: "Change your job titles",
  };
}

/** When the sources are checked next: "at 21:08", "tomorrow at 07:00". */
export function nextCheck(at: string, now = new Date()) {
  const days = daysBetween(now, at);
  const day =
    days < 1 ? "" : days === 1 ? "tomorrow " : `on ${dayText(at, now)} `;
  return `${day}at ${formatTime(at)}`;
}

/** What was written line by line, as one text: each line ends as a sentence. */
export const inSentences = (lines: readonly string[]) =>
  lines
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => (/[.!?…:;]["”’)]?$/.test(line) ? line : `${line}.`))
    .join(" ");

export const NO_INTERNET = "Chai could not reach the internet";
/** When chai asks its sources again after it had no internet. */
export function triesAgain(at: string, now = new Date()) {
  const soon = new Date(at).getTime() - now.getTime() < 90_000;
  return `It tries again ${soon ? "in a minute" : nextCheck(at, now)}.`;
}

/**
 * What stands out on an ad: when it closes, its one signal and, where the new
 * jobs are `grouped`, that it is too old for a check.
 */
export function adNotes(job: JobSummary, grouped: boolean, now = new Date()) {
  const notes: string[] = [];
  const deadline = deadlineOf(job.metadata);
  if (
    deadline &&
    !job.signals.no_longer_listed &&
    !deadlinePassed(deadline, now)
  )
    notes.push(`Closes ${dayText(deadline, now)}`);
  const signal = rowSignal(job);
  if (signal) notes.push(AD_SIGNALS[signal]);
  if (job.verdict?.kept_at) notes.push("Kept by you");
  if (grouped && job.group?.why === "old")
    notes.push(`Older than ${OLDEST_CHECKED} days, not checked by itself`);
  return notes;
}
const AD_SIGNALS = {
  unlisted: "No longer listed",
  duplicate: "Possible duplicate",
  incomplete: "Text incomplete",
};

/** The note above Hidden: how many verdicts may no longer hold. */
export const outdatedLine = (count: number) =>
  `${count} ${count === 1 ? "was" : "were"} checked before the ad, your search, your profile or chai changed`;

/** When applications close, from what the source reported. */
export function deadlineOf(metadata: Record<string, unknown> | undefined) {
  for (const key of [
    "deadline",
    "application_deadline",
    "valid_through",
    "closes_at",
  ]) {
    const value = metadata?.[key];
    if (typeof value === "string" && !Number.isNaN(Date.parse(value)))
      return value;
  }
  return null;
}

/**
 * The one signal a row may carry, most telling first: no longer listed,
 * a possible duplicate, or incomplete text.
 */
export function rowSignal(job: Pick<JobSummary, "signals" | "complete">) {
  if (job.signals?.no_longer_listed) return "unlisted" as const;
  if (job.signals?.duplicate) return "duplicate" as const;
  if (job.complete === false) return "incomplete" as const;
  return null;
}
/** A date can pass while the source still lists the ad. */
export const deadlinePassed = (deadline: string, now = new Date()) =>
  daysBetween(now, deadline) < 0;

/** Who put a job aside and when: "By Claude Code, yesterday". */
export function asideLine(
  dismissal: JobSummary["dismissal"],
  now = new Date(),
) {
  const by = dismissal?.by;
  const who = !by
    ? ""
    : by === "owner"
      ? "By you"
      : by === "system"
        ? "By the source"
        : `By ${by.replace(/^agent:/, "") || "AI"}`;
  if (!dismissal?.at) return who || "Not known";
  const age = daysBetween(dismissal.at, now);
  const day =
    age < 0 || age > 6
      ? `on ${dayText(dismissal.at, now)}`
      : ago(isoDay(new Date(dismissal.at)), now);
  return who ? `${who}, ${day}` : capital(day);
}

/** An amount: "78k", "72.5k", and in full below 10,000: "3,900". */
const money = (value: unknown, full: boolean) =>
  typeof value === "number"
    ? value >= 10_000 && !full
      ? `${formatNumber(Math.round(value / 100) / 10)}k`
      : formatNumber(value)
    : "";
/** A salary as the source gave it: "CHF 115–135k a year", or in `full`. */
export function salaryText(salary: unknown, full = false) {
  if (typeof salary === "string") return salary.trim();
  if (!salary || typeof salary !== "object") return "";
  const value = salary as Record<string, unknown>;
  const low = money(value.min_amount, full),
    high = money(value.max_amount, full);
  const range =
    low && high && low !== high
      ? // Thousands on both sides are said once: "78–90k".
        `${high.endsWith("k") ? low.replace(/k$/, "") : low}–${high}`
      : low || high;
  if (!range) return "";
  const interval =
    typeof value.interval === "string"
      ? ({ yearly: "a year", monthly: "a month", hourly: "an hour" } as const)[
          value.interval as "yearly"
        ] || value.interval
      : "";
  const bound = !low ? "up to" : !high ? "from" : "";
  return [bound, value.currency, range, interval].filter(Boolean).join(" ");
}

/** The pay as the site states it, else as the check read it in the ad. */
export function payOf(
  { site_salary, verdict }: JobSummary | Job,
  full = false,
) {
  const pay = verdict?.pay;
  const stated = salaryText(site_salary, full);
  if (stated || !pay) return stated;
  const { from, to, per } = pay;
  const salary = {
    ...pay,
    min_amount: from,
    max_amount: to,
    interval: per && (per === "hour" ? "an hour" : `a ${per}`),
  };
  return salaryText(salary, full);
}

/** What went wrong with a source, after its name. */
const FAILED: Record<Schema<"SourceFailure">["reason"], string> = {
  blocked: "was blocked by the site",
  not_found: "was not found at its address",
  no_response: "did not answer",
  invalid_config: "needs a change before it can be read",
  other: "could not be read",
};

/** The sources that fail, by name: "Data roles, Europe was blocked by the site." */
export const failedLine = (failures: Schema<"SourceFailure">[]) =>
  failures.map(({ name, reason }) => `${name} ${FAILED[reason]}.`).join(" ");
