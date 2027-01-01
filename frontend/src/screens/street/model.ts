// What Street shows, derived from the applications: the things that need
// the person today, how the applications stand, and each building. No React:
// tested directly (tests/street.test.mjs).
import type { Schema } from "../../api/client";
import type { BuildingState } from "../../ui/art.ts";
import {
  capital,
  daysBetween,
  formatNumber,
  nearDay,
  isoDay,
} from "../../ui/format.ts";
import { href } from "../../shell/routes.ts";
import {
  byDeadline,
  deskHref,
  dueWords,
  nameOf,
  newCv,
  nextWords,
  standOf,
  talkDay,
  type ApplicationRow,
} from "../applications/words.ts";

/** One thing to do today, with the button that does it. */
export interface Thing {
  title: string;
  text: string;
  action: string;
  href: string;
  apps: ApplicationRow[];
  news?: ApplicationRow;
}

/** Whether a day is at most `days` away, or already gone. */
const within = (days: number, day: string | null | undefined, now: Date) =>
  !!day && daysBetween(now, day) <= days;

/** What an unfinished application still needs: "the CV and letter". */
function missingPart({ missing }: ApplicationRow) {
  const papers = [
    missing.includes("cv") && "CV",
    missing.includes("letter") && "letter",
  ].filter(Boolean);
  return papers.length ? `the ${papers.join(" and ")}` : "the application";
}

/** Interviews today and tomorrow, and offers to answer within a week. */
function appointments(apps: ApplicationRow[], now: Date): Thing[] {
  const talks = apps.filter(
    (app) =>
      ["applied", "interview"].includes(app.stage) &&
      app.next_interview &&
      ["today", "tomorrow"].includes(talkDay(app.next_interview, now)),
  );
  const offers = apps.filter(
    (app) => app.stage === "offer" && within(7, app.answer_by, now),
  );
  return [talks, offers].flatMap((group) => {
    const [first] = group;
    if (!first) return [];
    const one = group.length === 1;
    const talk = group === talks;
    return [
      {
        title: talk
          ? one
            ? `Interview with ${nameOf(first)}`
            : `${group.length} interviews`
          : one
            ? `Answer the offer from ${nameOf(first)}`
            : `Answer ${group.length} offers`,
        text: one
          ? talk
            ? nextWords(first, now)
            : daysBetween(now, first.answer_by!) < 0
              ? `They asked for an answer by ${nearDay(first.answer_by!, now)}`
              : capital(`by ${nearDay(first.answer_by!, now)}`)
          : group
              .map((app) => `${nameOf(app)}, ${nextWords(app, now)}`)
              .join(" · "),
        action: one ? "Open" : "Open the first",
        href: deskHref(first.id),
        apps: group,
      },
    ];
  });
}

/** The CVs that chai made and nobody has looked at, or those it could not make, as one thing. */
function newCvs(
  apps: ApplicationRow[],
  state: "review" | "failed",
  now: Date,
): Thing[] {
  const waiting = apps.filter((app) => newCv(app) === state).sort(byDeadline);
  const [first] = waiting;
  if (!first) return [];
  const due = first.deadline && dueWords(first.deadline, now);
  const one = waiting.length === 1;
  const made = state === "review";
  return [
    {
      title: one
        ? made
          ? `Look at the new CV for ${nameOf(first)}`
          : `The new CV for ${nameOf(first)} was not made`
        : made
          ? `Look at ${waiting.length} new CVs`
          : `${waiting.length} new CVs were not made`,
      text: one
        ? capital(
            due ||
              (made ? "use it, or throw it away" : "see why, and start again"),
          )
        : [`Start with ${nameOf(first)}`, due].filter(Boolean).join(", "),
      action: one ? (made ? "Look at it" : "See why") : "Open the first",
      href: href("application", { id: first.id }, { look: "writing" }),
      apps: waiting,
    },
  ];
}

/** The applications ready to send, as one thing: start with the first one due. */
function toSend(ready: ApplicationRow[], now: Date): Thing[] {
  const [first] = ready;
  if (!first) return [];
  const due = first.deadline && dueWords(first.deadline, now);
  const one = ready.length === 1;
  return [
    {
      title: one
        ? `Send the application to ${nameOf(first)}`
        : `Send ${ready.length} finished applications`,
      text: one
        ? capital(due || "it is ready")
        : [`Start with ${nameOf(first)}`, due].filter(Boolean).join(", "),
      action: one ? "Open" : "Open the first",
      href: deskHref(first.id),
      apps: ready,
    },
  ];
}

/** Unfinished applications due within a week, as one thing. */
function toFinish(open: ApplicationRow[], now: Date): Thing[] {
  const [first] = open;
  if (!first) return [];
  const due = dueWords(first.deadline!, now);
  const late = due.startsWith("was");
  const one = open.length === 1;
  return [
    {
      title: one
        ? `Finish ${missingPart(first)} for ${nameOf(first)}`
        : `Finish ${open.length} applications${late ? "" : " due this week"}`,
      text: one ? capital(due) : `The first ${late ? "" : "is "}${due}`,
      action: one ? "Open" : "Open the first",
      href: deskHref(first.id),
      apps: open,
    },
  ];
}

/** Applications ready to send with a point that is open but holds nothing back, as one thing. */
function toCheck(ready: ApplicationRow[]): Thing[] {
  const open = ready.filter((app) => app.open_requirements > 0);
  const [first] = open;
  if (!first) return [];
  const one = open.length === 1;
  const points = open.reduce((sum, app) => sum + app.open_requirements, 0);
  return [
    {
      title: `Look at ${one ? nameOf(first) : `${open.length} applications`} once more`,
      text:
        points === 1
          ? "One thing they ask for is still open"
          : `${points} things they ask for are still open`,
      action: one ? "Open" : "Open the first",
      href: deskHref(first.id),
      apps: open,
    },
  ];
}

/**
 * Sent applications that have been quiet for long, as one thing: those it is
 * time to `close`, or those it is time to `ask_again` about.
 */
function quiet(
  apps: ApplicationRow[],
  reminder: "close" | "ask_again",
  closeDays: number,
): Thing[] {
  const due = apps.filter((app) => app.reminder === reminder);
  const [first] = due;
  if (!first) return [];
  const close = reminder === "close";
  if (due.length === 1)
    return [
      {
        title: `${nameOf(first)}, quiet for ${first.quiet_days} days`,
        text: close ? "Ask again, or close it" : "Ask again, or wait",
        action: "Decide",
        href: deskHref(first.id),
        apps: due,
      },
    ];
  const least = Math.min(...due.map((app) => app.quiet_days ?? 0));
  return [
    {
      title: `${due.length} are quiet for ${Math.min(closeDays, least)} days or more`,
      text: close ? "Close them together, or ask again" : "Ask again, or wait",
      action: "Go through them",
      href: href(
        "applications",
        {},
        { stage: "applied", waiting: close ? "1" : "ask" },
      ),
      apps: due,
    },
  ];
}

/** Everything that needs the person today, the most pressing first. */
export const thingsToday = (
  apps: ApplicationRow[],
  closeDays: number,
  now = new Date(),
): Thing[] => {
  const dates = appointments(apps, now);
  const scheduled = new Set(dates.flatMap((thing) => thing.apps));
  const pending = apps.filter(
    (app) => app.stage === "shortlisted" && !newCv(app),
  );
  const missing = pending.filter(
    (app) =>
      !app.ready && app.missing.includes("cv") && !within(7, app.deadline, now),
  );
  const ready = pending.filter((app) => app.ready).sort(byDeadline);
  const send = toSend(
    ready.filter((app) => !app.open_requirements),
    now,
  );
  const finish = toFinish(
    pending
      .filter((app) => !app.ready && within(7, app.deadline, now))
      .sort(byDeadline),
    now,
  );
  const check = toCheck(ready);
  // A point to check goes before sending, unless another application is due sooner.
  const work = ready[0]?.open_requirements
    ? finish.length &&
      finish[0].apps[0].deadline! < (ready[0].deadline || "9999")
      ? [...finish, ...check, ...send]
      : [...check, ...send, ...finish]
    : [...send, ...finish, ...check];
  const [first] = missing;
  if (first)
    work.push({
      title:
        missing.length === 1
          ? `Make the CV for ${nameOf(first)}`
          : `${missing.length} jobs still need a CV`,
      text:
        missing.length === 1
          ? String(first.job.title || "")
          : `Start with ${nameOf(first)}`,
      action: missing.length === 1 ? "Open" : "Open the first",
      href: deskHref(first.id),
      apps: missing,
    });
  const sent = apps.filter(
    (app) => app.stage === "applied" && !scheduled.has(app),
  );
  const reminders = [
    ...quiet(sent, "close", closeDays),
    ...quiet(sent, "ask_again", closeDays),
  ];
  const waiting = sent.filter((app) => app.news_due && !app.reminder);
  const [news] = waiting;
  if (news)
    reminders.push({
      title: `Any news from ${nameOf(news)}?`,
      text: [
        news.job.title,
        waiting.length > 1 && `and ${waiting.length - 1} more`,
      ]
        .filter(Boolean)
        .join(" · "),
      action: "Open",
      href: deskHref(news.id),
      apps: waiting,
      news,
    });
  else {
    // When the two reminders coincide, ask on the same row.
    const next = sent.find((app) => app.news_due);
    const row = next && reminders.find((thing) => thing.apps.includes(next));
    if (row) row.news = next;
  }
  return [
    ...dates,
    ...newCvs(apps, "review", now),
    ...newCvs(apps, "failed", now),
    ...work,
    ...reminders,
  ];
};

const NUMBERS = ["One", "Two", "Three", "Four", "Five", "Six"];

/** Only work with a date today gets today's heading. */
export function thingsSign(things: Thing[], now = new Date()) {
  const count = things.length;
  if (!count) return "Nothing scheduled today";
  const today = isoDay(now);
  const dated = things.some((thing) =>
    thing.apps.some((app) =>
      app.stage === "shortlisted"
        ? app.deadline === today
        : app.stage === "offer"
          ? app.answer_by === today
          : (app.next_interview &&
              talkDay(app.next_interview, now) === "today") ||
            app.ask_again_on === today ||
            app.close_on === today,
    ),
  );
  return dated
    ? `${NUMBERS[count - 1] ?? count} thing${count === 1 ? "" : "s"} today`
    : "Left to do";
}

/** How many applications stand beside the street before "All open applications". */
export const SHOWN = 10;

/** Open applications in the same order as their buildings. */
export function standing(apps: ApplicationRow[]) {
  return apps.filter((app) => app.stage !== "closed").slice(0, SHOWN);
}

/** What a building shows of its application, or null for an empty plot. */
export function buildingState(app: ApplicationRow): BuildingState | null {
  const stage = standOf(app);
  if (stage === "shortlisted") return app.empty ? null : "draft";
  if (stage === "closed" && app.outcome === "accepted") return "accepted";
  return stage;
}

/** What the sign at a building says: "Bank clerk - Larchmont Bank". */
export const signOf = (app: Pick<ApplicationRow, "job">) =>
  [app.job.title, app.job.company].filter(Boolean).join(" - ") || nameOf(app);

/** A building in one sentence: its sign, "applied. Quiet for 52 days". */
export function buildingWords(app: ApplicationRow, now = new Date()) {
  const stage = standOf(app);
  const says =
    app.outcome === "accepted"
      ? "you took this job"
      : stage === "ready"
        ? "ready to send"
        : stage === "shortlisted"
          ? "not finished"
          : stage;
  return `${signOf(app)}, ${says}. ${nextWords(app, now)}`;
}

const STANDS: Record<BuildingState, string> = {
  draft: "Lights off. It still needs work.",
  ready: "Lamp over the door. Everything is there.",
  applied: "One light on. They have your papers.",
  interview: "Door open. They want to talk.",
  offer: "Flag up. You have an offer.",
  accepted: "Your door. The flag stays up.",
  closed: "Shutters down. The street goes on.",
};

/** What one sees at a building, and what it means. */
export function standsWords(app: ApplicationRow) {
  const state = buildingState(app);
  return state ? STANDS[state] : "An empty plot. Nothing is written yet.";
}

/** The street is long: with more buildings, its last place leads to the closed ones. */
const MANY = 12;

/**
 * The buildings on the street, and once it is long, how many closed ones stand
 * round the corner.
 */
export function streetOf(apps: ApplicationRow[]) {
  const shown = apps.filter((app) => app.on_street);
  return {
    shown,
    long: shown.length > MANY,
    corner: apps.filter((app) => app.stage === "closed" && !app.on_street)
      .length,
  };
}

/** Why no new job is there, and what leads to more: `action` opens the sources. */
export function whyNothing(
  sources: Schema<"Collection">,
  /** There were jobs before. */
  before: boolean,
): { text: string; action?: string } {
  const all = sources.source_count;
  const failing = sources.sources_failing ?? 0;
  const paused = sources.enabled ? all - sources.enabled_sources : all;
  /** "2 of your 5 sources". */
  const some = (count: number) =>
    all === 1
      ? "your one source"
      : `${formatNumber(count)} of your ${formatNumber(all)} sources`;
  if (!all)
    return {
      text: before
        ? "Nothing new. Chai does not know yet where to look for jobs."
        : "No jobs yet. They arrive as soon as chai knows where to look.",
      action: "Choose where chai looks",
    };
  if (paused === all)
    return {
      text: "Chai is not looking for new jobs. You paused it.",
      action: "See where chai looks",
    };
  if (failing)
    return {
      text: `Nothing new so far, but chai could not read ${some(failing)}.`,
      action: "See what happened",
    };
  if (sources.running_tasks + sources.queued_tasks)
    return { text: "Nothing new so far. Chai is looking right now." };
  if (paused)
    return {
      text: `Nothing new. You paused ${some(paused)}.`,
      action: "See where chai looks",
    };
  return { text: "Nothing new. That is all for today." };
}
