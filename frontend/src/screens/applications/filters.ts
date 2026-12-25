// The list's state in its address: `#applications?stage=ready&sort=deadline`.
// The server reads every filter, so counts and "Show more" agree with the rows.
// No React: tested directly.
import { isoDay } from "../../ui/format.ts";
import {
  SORTS,
  STAGE_FILTERS,
  type SortKey,
  type StageFilter,
} from "./list.ts";
import { ENDS } from "./words.ts";

export interface Filters {
  stage: StageFilter;
  q: string;
  sort: SortKey;
  outcome: string;
  priority: string;
  deadline: string;
  source: string;
  /** Quiet for long: time to `close` them, or to ask again. */
  waiting: "" | "close" | "ask_again";
  /** Go to "How it is going" at the end of the list. */
  stats: boolean;
}

export const DEADLINES: Record<string, string> = {
  week: "Within 7 days",
  overdue: "Overdue",
  set: "Has one",
  none: "None",
};

/** The values of `waiting` in an address. */
const WAITING = { "1": "close", ask: "ask_again" } as const;

export function readFilters(query: URLSearchParams): Filters {
  /** The value of a key when it is one of those it can have. */
  const known = (key: string, values: object) => {
    const value = query.get(key) ?? "";
    return Object.hasOwn(values, value) ? value : "";
  };
  const stage = (query.get("stage") ?? "all") as StageFilter;
  const priority = query.get("priority") ?? "";
  return {
    stage: STAGE_FILTERS.includes(stage) ? stage : "all",
    q: query.get("q") ?? "",
    sort: (known("sort", SORTS) || "needs") as SortKey,
    outcome: known("outcome", ENDS),
    priority: /^[1-5]$/.test(priority) ? priority : "",
    deadline: known("deadline", DEADLINES),
    source: query.get("source") ?? "",
    waiting: WAITING[known("waiting", WAITING) as keyof typeof WAITING] ?? "",
    stats: query.get("section") === "stats",
  };
}

/** The address query of a set of filters; defaults are left out. */
export function writeFilters(filters: Filters): Record<string, string> {
  const query: Record<string, string> = {};
  if (filters.stats) query.section = "stats";
  if (filters.stage !== "all") query.stage = filters.stage;
  if (filters.q) query.q = filters.q;
  if (filters.sort !== "needs") query.sort = filters.sort;
  for (const key of SELECTS) if (filters[key]) query[key] = filters[key];
  if (filters.waiting)
    query.waiting = filters.waiting === "close" ? "1" : "ask";
  return query;
}

/**
 * The days a deadline filter covers, counted from today where the dashboard
 * is: Within 7 days is today to a week from today.
 */
export function deadlineQuery(deadline: string, now = new Date()) {
  const day = (offset: number) => {
    const date = new Date(now);
    date.setDate(date.getDate() + offset);
    return isoDay(date);
  };
  return (
    {
      week: { deadline_since: day(0), deadline_until: day(7) },
      overdue: { deadline_until: day(-1) },
      set: { has_deadline: true },
      none: { has_deadline: false },
    }[deadline] ?? {}
  );
}

/** The four selects of the filter. */
const SELECTS = ["priority", "deadline", "source", "outcome"] as const;

/** How many of the four selects are set. */
export const filterCount = (filters: Filters) =>
  SELECTS.filter((key) => filters[key]).length;

/** The four selects back at "Any". */
export const unfiltered = Object.fromEntries(
  SELECTS.map((key) => [key, ""]),
) as Pick<Filters, (typeof SELECTS)[number]>;

/** Every application again, in the order that was chosen. */
export const everything: Partial<Filters> = {
  ...unfiltered,
  stage: "all",
  q: "",
  waiting: "",
};
