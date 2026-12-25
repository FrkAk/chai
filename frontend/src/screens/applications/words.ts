// What the street, the list and the desk say about an application: where it
// stands and what comes next, with its day. No React: tested directly.
import { ApiError, type Schema } from "../../api/client.ts";
import { href } from "../../shell/routes.ts";
import {
  capital,
  dayName,
  dayOf,
  daysBetween,
  fullDay,
  nearDay,
  plural,
} from "../../ui/format.ts";
import { langOf } from "../jobs/summary.ts";

export type ApplicationRow = Schema<"ApplicationRow">;
export type StageKey =
  "shortlisted" | "ready" | "applied" | "interview" | "offer" | "closed";

/** The stage shown: a shortlisted application with nothing missing is ready. */
export function stageOf(
  app: Pick<ApplicationRow, "stage" | "ready">,
): StageKey {
  if (app.stage === "shortlisted") return app.ready ? "ready" : "shortlisted";
  return (
    ["applied", "interview", "offer", "closed"].includes(app.stage)
      ? app.stage
      : "shortlisted"
  ) as StageKey;
}

/** The words of a priority: 1 is First. */
export const PRIORITIES = ["First", "High", "Medium", "Low", "Last"];

/** The stages in the words of the screen. */
export const STAGE_NAMES: Record<StageKey, string> = {
  shortlisted: "Not finished",
  ready: "Ready",
  applied: "Applied",
  interview: "Interview",
  offer: "Offer",
  closed: "Closed",
};

/** How an application ended, as the person says it. */
export const ENDS: Record<string, string> = {
  rejected: "They said no",
  no_response: "No reply",
  not_pursued: "I stopped",
  accepted: "I took the job",
};

/** The days without an answer until a list names its own. */
export const NO_REPLY_DAYS = 30;

/** Whether the employer has it: sent, and not closed. */
export const isSent = (stage: string) =>
  ["applied", "interview", "offer"].includes(stage);

/** Whose application it is: the company, else the role. */
export const nameOf = ({ job }: Pick<ApplicationRow, "job">) =>
  String(job.company || job.title || "A job without a title");

/** The language of the ad, for its words. */
export const languageOf = ({ job }: Pick<ApplicationRow, "job">) =>
  langOf(job as Pick<Schema<"JobSummary">, "signals">);

/** Where an application goes: its desk. */
export const deskHref = (id: string) => href("application", { id });

/** A deadline: "due today", "due on Sunday", "due 9 January", "was due on 9 January". */
export function dueWords(deadline: string, now = new Date()) {
  const days = daysBetween(now, deadline);
  const day = nearDay(deadline, now);
  if (days < 0) return days === -1 ? `was due ${day}` : `was due on ${day}`;
  return days > 1 && days < 7 ? `due on ${day}` : `due ${day}`;
}

/** Who comes first, wherever there is an order: the next deadline, then the priority, then the oldest. */
export const byDeadline = (a: ApplicationRow, b: ApplicationRow) =>
  (a.deadline || "9999").localeCompare(b.deadline || "9999") ||
  (a.priority ?? 9) - (b.priority ?? 9) ||
  a.created_at.localeCompare(b.created_at);

/** An interview as it was agreed: a day, and a time where it takes place. */
export type Talk = Schema<"InterviewTime">;

/** The moment an interview begins; a day without a time begins at midnight here. */
const startOf = ({ day, time, offset }: Talk) =>
  time ? Date.parse(`${day}T${time}${offset ?? ""}`) : +dayOf(day);

/** The moment of the next interview, or of the day to answer an offer by. */
export function appointment(app: ApplicationRow) {
  if (app.stage === "offer") return app.answer_by && +dayOf(app.answer_by);
  return ["applied", "interview"].includes(app.stage) && app.next_interview
    ? startOf(app.next_interview)
    : null;
}

/** The place of a time zone: "Europe/Berlin" is Berlin. */
export const placeOf = (timezone: string) =>
  timezone.split("/").pop()!.replaceAll("_", " ");

/** "9", "9:30", "09.30" and "0930" as "09:30"; null when it is no time of day. */
export function readTime(typed: string) {
  if (!typed.trim()) return "";
  const [, hour, minute = "00"] =
    typed.trim().match(/^([01]?\d|2[0-3])(?:[:.]?([0-5]\d))?$/) ?? [];
  return hour ? `${hour.padStart(2, "0")}:${minute}` : null;
}

/** The place of an interview whose time is not the one here: " in Pago Pago". */
export const elsewhere = ({ timezone }: Talk) =>
  timezone && timezone !== Intl.DateTimeFormat().resolvedOptions().timeZone
    ? ` in ${placeOf(timezone)}`
    : "";

/** The day of an interview as they say it where it is: "tomorrow", "Thursday". */
export function talkDay({ day, timezone }: Talk, now = new Date()) {
  try {
    const timeZone = timezone ?? undefined;
    // Sweden writes a day as ISO does.
    return nearDay(day, dayOf(now.toLocaleDateString("sv-SE", { timeZone })));
  } catch {
    return nearDay(day, now); // This browser does not know the zone.
  }
}

/**
 * When an interview is: "Thursday, 16:00", or in `full` "Thursday 24 December,
 * 16:00". A time in another time zone names its place.
 */
export const interviewWords = (talk: Talk, now = new Date(), full = false) =>
  (full ? fullDay(talk.day, now) : capital(talkDay(talk, now))) +
  (talk.time ? `, ${talk.time}${elsewhere(talk)}` : "");

/** What says where an application stands. */
type Standing = Pick<ApplicationRow, "stage" | "ready" | "cv_writing">;

/** What chai does about the CV of an application that was not sent. */
const NEW_CV = {
  running: "Chai is putting the CV together",
  review: "Look at the new CV",
  failed: "The new CV was not made",
};
const NEW_CV_STATUS = { running: "In progress", review: "New CV" };

/**
 * How the CV that chai makes stands, until the application is sent. An older
 * CV can be here meanwhile; the service says when a later one settles it.
 */
export const newCv = (app: Standing) =>
  app.stage === "shortlisted" ? app.cv_writing : null;

/**
 * The stage on Street, in the list, on the desk and in Search: not ready
 * while a new CV is made or waits for a look. One that failed changes nothing.
 */
export const standOf = (app: Standing): StageKey =>
  ["running", "review"].includes(newCv(app) ?? "")
    ? "shortlisted"
    : stageOf(app);

/** The status in words, while there is no stamp for it. */
export function statusWords(app: Standing) {
  const writing = newCv(app);
  return writing && writing !== "failed"
    ? NEW_CV_STATUS[writing]
    : STAGE_NAMES[standOf(app)];
}

/** Where a line about an application leads: to its desk, or to why its new CV was not made. */
export const lineHref = (app: ApplicationRow) =>
  newCv(app) === "failed"
    ? href("application", { id: app.id }, { look: "writing" })
    : deskHref(app.id);

/** What an application still needs, or how its new CV stands, with the deadline. */
function needs(app: ApplicationRow, now: Date) {
  const writing = newCv(app);
  return [
    writing && NEW_CV[writing],
    missingPhrase(app.missing.filter((item) => !writing || item !== "cv")),
    app.deadline && capital(dueWords(app.deadline, now)),
  ]
    .filter(Boolean)
    .join(". ");
}

/** What comes next for an application, in one line under its name. */
export function nextWords(app: ApplicationRow, now = new Date()): string {
  const reply = app.last_reply?.date;
  const answered = typeof reply === "string" && nearDay(reply, now);
  switch (stageOf(app)) {
    case "offer":
      if (app.answer_by) return `Answer by ${nearDay(app.answer_by, now)}`;
      return answered ? `Since ${answered}` : "No day to answer by";
    case "interview":
      if (app.next_interview) return interviewWords(app.next_interview, now);
      return answered ? `Invited ${onDay(answered)}` : "No day set yet";
    case "applied":
      if (app.next_interview) return interviewWords(app.next_interview, now);
      if (app.quiet_days) return `Quiet for ${plural(app.quiet_days, "day")}`;
      if (app.asked_again_on === app.quiet_since) return "Asked again today";
      return reply === app.quiet_since ? "They wrote today" : "Sent today";
    case "closed":
      return app.closed_on
        ? `Closed ${onDay(nearDay(app.closed_on, now))}`
        : "Closed";
    default:
      if (newCv(app)) return needs(app, now);
      return app.deadline
        ? capital(dueWords(app.deadline, now))
        : missingPhrase(app.missing) || "No deadline";
  }
}

/** How it ended and when: "They said no on 5 December". */
function endWords(
  { outcome, closed_on, last_reply }: ApplicationRow,
  now: Date,
) {
  const said = outcome === "rejected" && last_reply?.kind === "rejection";
  const day = said ? String(last_reply.date) : closed_on;
  const on = day ? ` ${onDay(nearDay(day, now))}` : "";
  switch (outcome) {
    case "rejected":
      return `They said no${on}`;
    case "no_response":
      return `No reply. Closed${on}`;
    case "accepted":
      return `You took this job${on}`;
    default:
      return `You stopped${on}`;
  }
}

/** What to do or to wait for, with its days: one line of the list. */
export function nextInFull(app: ApplicationRow, now = new Date()): string {
  const due = app.deadline && capital(dueWords(app.deadline, now));
  const quiet = app.quiet_days
    ? `Quiet for ${plural(app.quiet_days, "day")}`
    : nextWords(app, now);
  switch (standOf(app)) {
    case "ready":
      return newCv(app)
        ? needs(app, now)
        : [app.open_requirements ? "Check what they ask for" : "Send it", due]
            .filter(Boolean)
            .join(". ");
    case "shortlisted":
      return needs(app, now);
    case "closed":
      return endWords(app, now);
    case "offer":
      return nextWords(app, now);
  }
  if (app.next_interview) return interviewWords(app.next_interview, now, true);
  if (app.stage === "interview") return nextWords(app, now);
  if (app.reminder === "close") return `${quiet}. Ask again, or close it`;
  if (app.reminder) return `${quiet}. Time to ask again`;
  // The day the silence began: they were asked again, they wrote, or it was sent.
  const since = app.quiet_since;
  const began =
    since === app.asked_again_on
      ? "Asked again"
      : since === app.last_reply?.date
        ? "They wrote"
        : "Sent";
  const waits =
    app.snoozed_until && daysBetween(now, app.snoozed_until) > 0
      ? `. You wait until ${dayName(app.snoozed_until, now)}`
      : "";
  return since && app.quiet_days
    ? `${began} ${onDay(nearDay(since, now)).replace(/^on /, "")}. ${quiet}${waits}`
    : quiet;
}

/** A near day inside a sentence: "on 9 January", but "today" alone. */
const onDay = (day: string) => (/^(yester|to)/.test(day) ? day : `on ${day}`);

const DOCUMENT_WORDS: Record<string, string> = { cv: "CV", letter: "letter" };

/** "Missing: CV, letter" or "Missing: 1 requirement"; empty when nothing is. */
export function missingPhrase(missing: string[] = []) {
  const documents = missing
    .filter((item) => DOCUMENT_WORDS[item])
    .map((item) => DOCUMENT_WORDS[item]);
  const requirements = missing.filter((item) =>
    item.startsWith("requirement:"),
  ).length;
  const words = [
    ...documents,
    ...(requirements ? [plural(requirements, "requirement")] : []),
  ];
  return words.length ? `Missing: ${words.join(", ")}` : "";
}

/** The newest answer of one kind. A row of the list has no answers in it. */
export const newest = (
  { replies = [] }: { replies?: Schema<"Application">["replies"] },
  kind: string,
) =>
  replies
    .filter((reply) => reply.kind === kind)
    .reduce<(typeof replies)[number] | null>(
      (last, reply) =>
        last && last.created_at > reply.created_at ? last : reply,
      null,
    );

/**
 * The invitation whose interview is shown: the next one, else the newest while
 * it has no time, else the one that was last.
 */
export function meetingOf(
  app: Pick<Schema<"Application">, "next_interview"> &
    Parameters<typeof newest>[0],
) {
  const next = app.next_interview?.reply_id;
  const last = newest(app, "interview");
  if (!next && !last?.interview) return last;
  const start = ({ interview }: { interview?: Talk | null }) =>
    interview ? startOf(interview) : 0;
  return app.replies!.reduce((one, other) =>
    other.id === next || (one.id !== next && start(other) > start(one))
      ? other
      : one,
  );
}

/** Why a change was not kept, and what to do about it. */
export function refusal(error: unknown) {
  if (!(error instanceof ApiError))
    return "Chai did not answer, so it may have happened anyway. Look before you try again.";
  if (error.code === "application_has_replies")
    return "They answered this one, so it was sent.";
  if (error.currentVersion !== undefined)
    return "This application changed somewhere else meanwhile. Look at it, then try again.";
  return error.fields[0] || error.message;
}
