// What the desk says about an application, in words. No React:
// tests/desk.test.mjs runs it directly.
import {
  capital,
  dayName,
  daysBetween,
  isoDay,
  nearDay,
  plural,
} from "../../ui/format.ts";
import type { Application } from "../applications/data";
import {
  dueWords,
  interviewWords,
  meetingOf,
  missingPhrase,
  newCv,
  standOf,
  statusWords,
} from "../applications/words.ts";

/** How long ago something was, in whole words: "12 minutes ago". */
export function since(at: number, now = Date.now()) {
  const minutes = Math.round((now - at) / 60_000);
  if (minutes < 60) return `${plural(Math.max(1, minutes), "minute")} ago`;
  const hours = Math.round(minutes / 60);
  return hours < 24
    ? `${plural(hours, "hour")} ago`
    : `on ${dayName(isoDay(new Date(at)), new Date(now))}`;
}

/** What to do next with an application that is ready to send. */
export function sendBy(deadline?: string | null, now = new Date()) {
  if (!deadline) return "send it. The ad names no last day";
  const days = daysBetween(now, deadline);
  if (days < 0)
    return `see if they still take applications. The last day was ${dayName(deadline, now)}`;
  if (days === 0) return "send it today. It closes today";
  if (days === 1) return "send it today. It closes tomorrow";
  return `send it before ${dayName(deadline, now)}`;
}

/** What the building of an application says, and what comes next. */
interface Standing {
  /** In a few bold words: "Quiet for 52 days". */
  lead: string;
  line: string;
  /** Null as long as it is not known. */
  next: string | null;
  /** The next step is on this desk. */
  here?: boolean;
}

/** What is told about an application: a row of a list has no answers in it. */
type Told = Pick<
  Application,
  | "answer_by"
  | "applied_at"
  | "ask_again_on"
  | "asked_again_on"
  | "closed_on"
  | "cv_writing"
  | "deadline"
  | "documents_count"
  | "last_reply"
  | "missing"
  | "next_interview"
  | "open_requirements"
  | "outcome"
  | "quiet_days"
  | "quiet_since"
  | "ready"
  | "reminder"
  | "snoozed_until"
  | "stage"
> & { replies?: Application["replies"] };

/** What to finish first, for an application that was not sent. */
function finish(app: Told, now: Date) {
  if (app.deadline)
    return daysBetween(now, app.deadline) < 0
      ? sendBy(app.deadline, now)
      : `finish it by ${nearDay(app.deadline, now)}`;
  const writing = newCv(app);
  if (writing === "running") return "wait for the new CV";
  if (writing === "failed")
    return app.missing.includes("cv")
      ? "start again, or add your own PDF"
      : "start again, or keep the CV you have";
  if (app.missing.includes("cv")) return "add your CV";
  return app.missing.includes("letter")
    ? "add your letter"
    : "do what they ask for";
}

/** How a closed application ended, with its day. */
function ending(app: Told, now: Date) {
  const on = app.closed_on ? ` on ${dayName(app.closed_on, now)}` : "";
  if (app.outcome === "rejected")
    return `They said no${on}${met(app) ? ", after an interview" : ""}.`;
  if (app.outcome === "no_response")
    return `No answer came. You closed it${on}.`;
  return app.applied_at
    ? `You stopped${on}.`
    : `You stopped${on}. It was never sent.`;
}

/** Whether they wanted to talk at some time. */
export const met = ({ replies = [] }: Pick<Told, "replies">) =>
  replies.some(({ kind }) => kind === "interview");

/**
 * Where an application stands. `waiting` counts the others still open; it is
 * undefined until they are read.
 */
export function standing(
  app: Told,
  waiting?: number,
  now = new Date(),
): Standing {
  const papers = app.documents_count
    ? "nothing. Your papers are kept"
    : "nothing";
  const stage = standOf(app);
  if (stage === "ready") {
    const line = newCv(app) ? "The new CV was not made." : "";
    const lead = "Ready to send";
    if (app.open_requirements)
      return {
        lead,
        line: app.deadline
          ? [line, capital(dueWords(app.deadline, now)) + "."]
              .filter(Boolean)
              .join(" ")
          : line,
        next: "check what they ask for",
        here: true,
      };
    return { lead, line, next: sendBy(app.deadline, now) };
  }
  if (newCv(app) === "review")
    return {
      lead: "New version to look at",
      line: missingPhrase(app.missing),
      next: "use it, or throw it away",
    };
  if (stage === "shortlisted")
    return {
      lead: statusWords(app),
      line: missingPhrase(app.missing),
      next: finish(app, now),
    };
  if (app.outcome === "accepted")
    return {
      lead: "Your door",
      line: "You took this job.",
      next:
        waiting === undefined
          ? null
          : waiting
            ? "tell the others who are waiting"
            : papers,
    };
  if (app.stage === "closed")
    return {
      lead: app.outcome === "rejected" ? "Closed" : "Shutters down",
      line: ending(app, now),
      next: papers,
    };
  if (app.stage === "offer")
    return {
      lead: "Flag up",
      line: "You have an offer.",
      next: app.answer_by
        ? `answer by ${dayName(app.answer_by, now)}`
        : "answer them",
    };
  if (app.stage === "interview") {
    const next = app.next_interview;
    return {
      lead: "Door open",
      line: "They want to talk.",
      next: next
        ? `interview on ${interviewWords(next, now, true)}`
        : meetingOf(app)?.interview
          ? "wait for their answer"
          : "find a time with them",
    };
  }
  const quiet = app.quiet_days ?? 0;
  const reply = app.last_reply?.date;
  const lead = quiet ? `Quiet for ${plural(quiet, "day")}` : "Sent";
  const line =
    app.asked_again_on && app.asked_again_on === app.quiet_since
      ? `You asked again on ${dayName(app.asked_again_on, now)}.`
      : typeof reply === "string"
        ? `They wrote on ${dayName(reply, now)}.`
        : app.applied_at
          ? `You sent it on ${dayName(isoDay(new Date(app.applied_at)), now)}.`
          : "You sent it.";
  if (app.reminder) return { lead, line, next: "ask again, or close it" };
  if (app.snoozed_until && daysBetween(now, app.snoozed_until) > 0)
    return {
      lead,
      line,
      next: `wait until ${dayName(app.snoozed_until, now)}`,
    };
  if (
    app.last_reply?.kind === "other" &&
    app.asked_again_on !== app.quiet_since
  )
    return { lead, line, next: "open Notes", here: true };
  return {
    lead,
    line,
    next: app.ask_again_on
      ? `ask again on ${dayName(app.ask_again_on, now)}`
      : "wait for their answer",
  };
}

/** The longest company name the button Next takes. A narrow phone cuts it further. */
const SHORT = 13;

/**
 * A company as its first words that fit into a button: "Meridian" for Meridian
 * Insurance Group. At least one word stays, and never only an article.
 */
export function shortName(company: string) {
  const words = company
    .trim()
    .replace(/^the\s+/i, "")
    .split(/\s+/);
  let name = words[0];
  for (const word of words.slice(1)) {
    if (`${name} ${word}`.length > SHORT) break;
    name += ` ${word}`;
  }
  return name.replace(/(\s+(of|for|and|und|de|der|&)|[,.])+$/i, "");
}
