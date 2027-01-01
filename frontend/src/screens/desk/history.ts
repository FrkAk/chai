// What happened to an application, and its interview brief, in words. No
// React: tests/desk.test.mjs runs it directly.
import type { Schema } from "../../api/client.ts";
import { capital, isoDay, named } from "../../ui/format.ts";
import type { Application } from "../applications/data";
import { newest } from "../applications/words.ts";

/** An entry of the history as it is read. */
export interface PastItem {
  id: string;
  /** Its ISO day. */
  day: string;
  what: string;
  more?: string;
  /** Said at once, and not only with every change. */
  main: boolean;
  /** The note it is, with what a change of it needs. */
  note?: {
    id: string;
    version: number;
    body: string;
    /** Who wrote it, and on which day. */
    by: string;
    day: string;
  };
}

/** Who did it: "You", the name of a program, or chai itself. */
function who(actor?: string | null) {
  if (actor === "owner") return "You";
  if (actor?.startsWith("agent:"))
    return actor.slice(6) || "An agent or script";
  return "Chai";
}
/** The same inside a sentence: "Note by you". */
export const by = (actor?: string | null) => who(actor).replace("You", "you");

const ANSWERS: Record<string, string> = {
  interview: "They invited you",
  offer: "They made an offer",
  rejection: "They said no",
  other: "They wrote to you",
};
const STATUS: Record<string, string> = {
  shortlisted: "Not finished",
  applied: "Applied",
  interview: "Interview",
  offer: "Offer",
};

/**
 * How the last closing is told: the event does not say how it ended. The
 * person ended it, also when a program wrote it down.
 */
function closing(app: Application, name: string): [string, string?] {
  const note = app.closing_note ?? undefined;
  const written =
    name === "You" ? note : `Recorded by ${name}${note ? `: ${note}` : ""}`;
  if (app.outcome === "accepted") return ["You accepted the offer", written];
  if (app.outcome === "rejected") return [`${name} closed it`];
  if (app.outcome === "no_response")
    return [`${name} closed it`, note ?? "No answer came"];
  return ["You stopped", written];
}

/** What is said about the smaller changes, which only "every change" shows. */
const CHANGES: Record<string, string> = {
  application_deleted: "Another application for this job deleted",
  cv_failed: "The CV could not be put together",
  cv_started: "Started putting a CV together",
  cv_stopped: "Stopped putting the CV together",
  document_created: "Paper added",
  document_deleted: "Paper deleted",
  document_used: "Paper used again",
  duplicate_cleared: "Job kept apart from one that looks the same",
  file_deleted: "File deleted",
  file_uploaded: "File added",
  job_added: "Job found",
  job_edited: "Details of the job corrected",
  job_judged: "Job checked",
  job_refreshed: "The source changed the ad",
  jobs_merged: "Merged with another job",
  note_deleted: "Note deleted",
  note_pinned: "Note pinned",
  note_unpinned: "Note unpinned",
  reply_edited: "Answer corrected",
  reply_removed: "Answer taken back",
};
/** What a change of the application touched. */
const FIELDS: Record<string, string> = {
  answers: "answers to their form",
  applied_at: "day it was sent",
  asked_again_on: "day you asked again",
  closed_on: "day it ended",
  closing_note: "note about the end",
  deadline: "deadline",
  outcome: "how it ended",
  priority: "priority",
  questions: "questions of their form",
  required_documents: "papers they want",
  requirements: "things they ask for",
  salary: "pay",
  news_on: "day to ask about news",
  snoozed_until: "day to wait until",
};
/** A smaller change in words, whatever the service calls it. */
function smaller(
  kind: string,
  payload: Record<string, unknown>,
  fields: string[],
) {
  if (kind === "triage_changed")
    return (
      { dismissed: "Job put aside", shortlisted: "Job circled" }[
        String(payload.to)
      ] ?? "Job taken back"
    );
  const touched = fields.flatMap((field) => FIELDS[field] ?? []);
  if (kind === "application_updated" && touched.length)
    return capital(`${named(touched, touched.length)} changed`);
  return CHANGES[kind] ?? "Something was changed";
}

/** One change of the application itself, or null for one of its fields. */
function moved(
  app: Application,
  item: Schema<"TimelineItem">,
  from: string,
  to: string,
  lastClosing?: string,
): [string, string?] {
  const name = who(item.actor);
  if (to === "closed")
    return item.id === lastClosing && app.stage === "closed"
      ? closing(app, name)
      : [`${name} closed it`];
  if (from === "closed") return [`${name} opened it again`];
  if (from === "shortlisted" && to === "applied") return [`${name} applied`];
  if (to === "shortlisted") return [`${name} took back the stamp “Applied”`];
  return [`${name} changed the status to ${STATUS[to] ?? to}`];
}

/** The note an entry is, if it is one. */
export function noteOf(item: Schema<"TimelineItem">): PastItem["note"] {
  if (item.type !== "note") return undefined;
  const { body, version } = item.note as { body: string; version: number };
  return {
    id: item.id,
    version,
    body,
    by: by(item.actor),
    day: isoDay(new Date(item.created_at)),
  };
}

/** The history of an application, newest first, as `useTimeline` reads it. */
export function past(
  items: Schema<"TimelineItem">[],
  app: Application,
): PastItem[] {
  const replies = new Map(app.replies.map((reply) => [reply.id, reply]));
  const rejection = app.outcome === "rejected" && newest(app, "rejection");
  const isClosing = ({ event }: Schema<"TimelineItem">) =>
    (event?.payload as { to?: string } | undefined)?.to === "closed";
  const lastClosing = items.find(isClosing)?.id;
  const askedAgain = (item: Schema<"TimelineItem">) =>
    !!(
      item.event?.payload as { fields?: string[] } | undefined
    )?.fields?.includes("asked_again_on");
  // An event only names its fields, so the last one stands for the day kept.
  const lastAsked = app.asked_again_on ? items.find(askedAgain)?.id : null;
  /** One entry in words. */
  function told(item: Schema<"TimelineItem">): PastItem {
    const base = { id: item.id, day: isoDay(new Date(item.created_at)) };
    const note = noteOf(item);
    if (note)
      return {
        ...base,
        what: `Note by ${note.by}`,
        more: note.body,
        main: true,
        note,
      };
    const event = item.event as {
      kind: string;
      payload?: Record<string, unknown>;
      subject?: { id?: string };
    };
    const payload = event.payload ?? {};
    const from = String(payload.from ?? "");
    const to = String(payload.to ?? "");
    const recorded = `Recorded by ${by(item.actor)}`;
    if (event.kind === "reply_added") {
      const reply = replies.get(event.subject?.id ?? "");
      // The card and the middle sheet already give the decision and their words.
      const said = rejection && reply === rejection;
      const what = said
        ? ANSWERS.other
        : (ANSWERS[reply?.kind ?? String(payload.kind)] ?? "They wrote");
      const note =
        said && (!app.closing_note || app.closing_note === reply.note)
          ? null
          : reply?.note;
      return {
        ...base,
        day: reply?.date ?? String(payload.date ?? base.day),
        what: reply ? what : `${what}. Taken back`,
        more: note || recorded,
        main: !!reply,
      };
    }
    if (event.kind === "application_created")
      return {
        ...base,
        what: `${who(item.actor)} circled this job`,
        main: true,
      };
    const fields = Array.isArray(payload.fields)
      ? (payload.fields as string[])
      : [];
    if (event.kind === "application_updated" && to && to !== from) {
      const [what, more] = moved(app, item, from, to, lastClosing);
      const sent = to === "applied" && from === "shortlisted" && app.applied_at;
      return {
        ...base,
        day: sent ? isoDay(new Date(sent)) : base.day,
        what,
        more,
        main: true,
      };
    }
    if (item.id === lastAsked)
      return {
        ...base,
        day: app.asked_again_on!,
        what: `${who(item.actor)} asked again`,
        main: true,
      };
    return {
      ...base,
      what: smaller(event.kind, payload, fields),
      more: recorded,
      main: false,
    };
  }
  return items
    .map((item) => ({ item, line: told(item) }))
    .sort(
      (a, b) =>
        b.line.day.localeCompare(a.line.day) ||
        b.item.created_at.localeCompare(a.item.created_at),
    )
    .map(({ item, line }) => ({
      ...line,
      main: line.main && (!!line.note || !!item.application_id),
    }));
}

/** The first words of a note that prepares an interview. */
const BRIEF = /^interview brief:\s*/i;
export const isBrief = (body: string) => BRIEF.test(body);

export interface Brief {
  title: string;
  parts: { heading: string; lines: string[]; items: string[] }[];
}

/** A brief as its title and parts: a heading, then sentences and "- " lines. */
export function readBrief(body: string, company: string): Brief {
  const [first, ...rest] = body.replace(BRIEF, "").split("\n");
  const start = `${company}, `;
  const title = (
    company && first.startsWith(start) ? first.slice(start.length) : first
  ).replace(/\.$/, "");
  return {
    title: title.charAt(0).toUpperCase() + title.slice(1),
    parts: rest
      .join("\n")
      .split(/\n\s*\n/)
      .map((block) => block.split("\n").filter((line) => line.trim()))
      .filter((lines) => lines.length)
      .map((lines) => {
        const isItem = (line: string) => /^\s*[-*•]\s+/.test(line);
        // A block without a heading is only sentences or only points.
        const named = lines.length > 1 && !isItem(lines[0]);
        const inside = named ? lines.slice(1) : lines;
        return {
          heading: named ? lines[0].replace(/:$/, "") : "",
          lines: inside.filter((line) => !isItem(line)),
          items: inside
            .filter(isItem)
            .map((line) => line.replace(/^\s*[-*•]\s+/, "")),
        };
      }),
  };
}
