// What Street shows, derived from the applications: the things that need
// the person today, how the applications stand, and each building. No React:
// tested directly (tests/street.test.mjs).
import type { Schema } from "../../api/client";
import type { BuildingState } from "../../ui/art.ts";
import {
  capital,
  dayOf,
  daysBetween,
  formatNumber,
  nearDay,
} from "../../ui/format.ts";
import { href } from "../../shell/routes.ts";
import {
  appointment,
  byDeadline,
  deskHref,
  dueWords,
  nameOf,
  newCv,
  nextWords,
  standOf,
  talkDay,
  type ApplicationRow,
  type StageKey,
} from "../applications/words.ts";

/** One thing to do today, with the button that does it. */
export interface Thing {
  title: string;
  text: string;
  action: string;
  href: string;
  /** The applications it names, which the list beside it need not repeat. */
  ids: string[];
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
  return [
    ...talks.map((app) => ({
      title: `Interview with ${nameOf(app)}`,
      text: nextWords(app, now),
      action: "Open",
      href: deskHref(app.id),
      ids: [app.id],
    })),
    ...offers.map((app) => ({
      title: `Answer the offer from ${nameOf(app)}`,
      text:
        daysBetween(now, app.answer_by!) < 0
          ? `They asked for an answer by ${nearDay(app.answer_by!, now)}`
          : capital(`by ${nearDay(app.answer_by!, now)}`),
      action: "Open",
      href: deskHref(app.id),
      ids: [app.id],
    })),
  ];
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
      ids: waiting.map((app) => app.id),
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
      ids: [first.id],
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
      ids: open.map((app) => app.id),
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
      ids: open.map((app) => app.id),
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
        ids: [first.id],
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
      ids: due.map((app) => app.id),
    },
  ];
}

/** Everything that needs the person today, the most pressing first. */
export const thingsToday = (
  apps: ApplicationRow[],
  closeDays: number,
  now = new Date(),
): Thing[] => {
  // While a new CV is open, nothing else is asked of an application.
  const rest = apps
    .filter(
      (app) =>
        app.stage === "shortlisted" &&
        !newCv(app) &&
        (app.ready || within(7, app.deadline, now)),
    )
    .sort(byDeadline);
  const ready = rest.filter((app) => app.ready);
  const send = toSend(ready, now);
  const finish = toFinish(
    rest.filter((app) => !app.ready),
    now,
  );
  const check = toCheck(ready);
  // Only the first application to send can bring its request forward.
  const work = ready[0]?.open_requirements
    ? rest[0].ready
      ? [check, send, finish]
      : [finish, check, send]
    : [send, finish, check];
  return [
    ...appointments(apps, now),
    ...newCvs(apps, "review", now),
    ...newCvs(apps, "failed", now),
    ...work.flat(),
    ...quiet(apps, "close", closeDays),
    ...quiet(apps, "ask_again", closeDays),
  ];
};

const NUMBERS = ["One", "Two", "Three", "Four", "Five", "Six"];

/** The sign over them: "Three things today". */
export const thingsSign = (count: number) =>
  count
    ? `${NUMBERS[count - 1] ?? count} thing${count === 1 ? "" : "s"} today`
    : "Nothing scheduled today";

const STANDING: StageKey[] = [
  "offer",
  "interview",
  "ready",
  "applied",
  "shortlisted",
];
/** What decides who comes first within a stage: what comes next. */
function nextMoment(app: ApplicationRow) {
  const day = (app.stage === "applied" && app.quiet_since) || app.deadline;
  return appointment(app) || (day ? +dayOf(day) : Infinity);
}

/** How many applications stand beside the street before "All open applications". */
export const SHOWN = 4;

/**
 * How the applications stand: a few of the open ones, of every stage at least
 * one if there is room, and first those that today does not name.
 */
export function standing(apps: ApplicationRow[], things: Thing[]) {
  const named = new Set(things.flatMap(({ ids }) => ids));
  return STANDING.flatMap((stage, index) =>
    apps
      .filter((app) => standOf(app) === stage)
      .sort(
        (a, b) =>
          +named.has(a.id) - +named.has(b.id) || nextMoment(a) - nextMoment(b),
      )
      .map((app, place) => ({
        app,
        index,
        // A CV in progress is not on today's sheet. Keep it in sight here.
        place: newCv(app) === "running" ? -1 : place,
      })),
  )
    .sort((a, b) => a.place - b.place)
    .slice(0, SHOWN)
    .sort((a, b) => a.index - b.index)
    .map(({ app }) => app);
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

/** The street is long: with more buildings a line above it says where one is. */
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
