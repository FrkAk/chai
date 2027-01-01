// The list of all applications: its groups and orders, what can be done with
// several at once, and how a change is taken back. No React: tested directly.
import type { Schema } from "../../api/client";
import { isoDay, plural } from "../../ui/format.ts";
import {
  appointment,
  byDeadline,
  isSent,
  newest,
  standOf,
  stageOf,
  type ApplicationRow,
  type StageKey,
} from "./words.ts";

type Application = Schema<"Application">;
type NewReply = Schema<"NewReply">;
type Reply = Application["replies"][number];
export type Patch = Omit<Schema<"ApplicationPatch">, "expected_version">;
export type StageFilter = StageKey | "all";
export type SortKey = "needs" | "deadline" | "updated" | "applied";

/** The tabs of the list, in the order an application goes. */
export const STAGE_FILTERS: StageFilter[] = [
  "all",
  "shortlisted",
  "ready",
  "applied",
  "interview",
  "offer",
  "closed",
];

/** How many applications a tab holds. The server counts the ready ones in both. */
export function tabCount(counts: Record<string, number>, tab: StageFilter) {
  const of = (stage: string) => counts[stage] ?? 0;
  if (tab === "all")
    return ["shortlisted", "applied", "interview", "offer", "closed"]
      .map(of)
      .reduce((sum, count) => sum + count);
  return tab === "shortlisted" ? of("shortlisted") - of("ready") : of(tab);
}

export const SORTS: Record<SortKey, string> = {
  needs: "Most urgent first",
  deadline: "By deadline",
  updated: "Last changed first",
  applied: "Last sent first",
};

/** The groups of "Most urgent first". */
export const GROUPS = [
  "Interviews and answers due",
  "Ready to send",
  "Not finished",
  "Quiet for a long time",
  "Everything else",
];

/** The group of an application, as its place in `GROUPS`. */
export function groupOf(app: ApplicationRow) {
  const stage = standOf(app);
  if (appointment(app)) return 0;
  if (stage === "ready") return 1;
  if (stage === "shortlisted") return 2;
  return app.reminder ? 3 : 4;
}

type Order = (a: ApplicationRow, b: ApplicationRow) => number;
/** Compare a day or a moment; those without one come last. */
const by =
  (
    when: (app: ApplicationRow) => string | number | null | undefined,
    down = 1,
  ): Order =>
  (a, b) => {
    const [one, other] = [when(a), when(b)];
    if (!one || !other) return +!one - +!other;
    return (+(one > other) - +(one < other)) * down;
  };
const byCreated = by((app) => app.created_at);
const byUpdated = by((app) => app.updated_at, -1);
const STAGES: StageKey[] = ["offer", "interview", "applied", "closed"];
const byStage: Order = (a, b) =>
  STAGES.indexOf(stageOf(a)) - STAGES.indexOf(stageOf(b));

/** The orders that decide, one after the other, in each group. */
const IN_GROUP: Order[][] = [
  [by(appointment)],
  [byDeadline, byCreated],
  [byDeadline, byCreated],
  [by((app) => app.quiet_since)],
  [byStage, by((app) => app.closed_on ?? app.quiet_since, -1)],
];
const IN_SORT: Record<Exclude<SortKey, "needs">, Order[]> = {
  deadline: [byDeadline, byCreated],
  updated: [],
  applied: [by((app) => app.applied_at, -1)],
};

/** The rows in the chosen order; "Most urgent first" goes group by group. */
export function sortRows(items: ApplicationRow[], sort: SortKey) {
  return [...items].sort((a, b) => {
    const group = groupOf(a) - groupOf(b);
    if (sort === "needs" && group) return group;
    const orders = sort === "needs" ? IN_GROUP[groupOf(a)] : IN_SORT[sort];
    for (const order of [...orders, byUpdated]) {
      const found = order(a, b);
      if (found) return found;
    }
    return 0;
  });
}

export type Several = "no_reply" | "close" | "reopen" | "priority";
/** Whether it can be closed as "No reply": it was sent, and is still open. */
export const canNoReply = (app: ApplicationRow) =>
  app.stage !== "closed" && !!app.applied_at;
/** Whether something can be done with one application, as the server decides. */
const CAN: Record<Several, (app: ApplicationRow) => boolean> = {
  no_reply: canNoReply,
  close: (app) => app.stage !== "closed",
  reopen: (app) => app.stage === "closed",
  priority: (app) => app.stage !== "closed",
};
/** Whether it can be done with every picked application. */
export const canAll = (picked: ApplicationRow[], what: Several) =>
  picked.every(CAN[what]);

/** The ways these applications can have ended. */
export const canEnd = (apps: (ApplicationRow & { replies?: Reply[] })[]) => ({
  no_response: apps.every((app) => !!app.applied_at),
  accepted: apps.every(
    (app) => app.stage === "offer" || !!newest(app, "offer"),
  ),
});

/** The status that is written down: by the answers, else by the day it was sent. */
export function recorded({
  applied_at,
  replies,
}: Pick<Application, "applied_at" | "replies">) {
  const came = (kind: string) => replies.some((reply) => reply.kind === kind);
  if (came("offer")) return "offer";
  if (came("interview")) return "interview";
  return applied_at ? "applied" : "shortlisted";
}

/** What opens a closed application again. */
export const reopened = (app: Application): Patch => ({ stage: recorded(app) });

/** Whether an answer can be written down: it was sent, or closed without one. */
export const canAnswer = (app: ApplicationRow) =>
  isSent(app.stage) || app.outcome === "no_response";

/** What stamps an application as sent, today or on an earlier `day`. */
export const sentOn = (day?: string): Patch => ({
  stage: "applied",
  ...(day &&
    day !== isoDay() && {
      applied_at: new Date(`${day}T12:00:00`).toISOString(),
    }),
});

/**
 * Whether a paper added at `added` was here at `sent`, or came later. A stamp
 * with only a day stands at noon, so on that day itself nobody can tell.
 */
export function wasSent(added: string, sent: string) {
  const [from, to] = [new Date(added), new Date(sent)];
  if (+to !== new Date(to).setHours(12, 0, 0, 0)) return from <= to;
  return isoDay(from) === isoDay(to) ? null : from < to;
}

/** What the status of an application consists of, for taking a change back. */
const STATUS = [
  "stage",
  "outcome",
  "applied_at",
  "closed_on",
  "concluded_on",
  "closing_note",
] as const;
const PLAN = [
  "deadline",
  "priority",
  "required_documents",
  "questions",
  "answers",
] as const;

/** What an answer says, for writing it down again. */
const said = ({ date, note, interview, answer_by }: Reply) => ({
  date,
  note: note || null,
  interview: interview ?? null,
  answer_by: answer_by ?? null,
  remove: false,
});

/**
 * The change that takes a change back: `before` is the application as it was,
 * `after` as the server returned it. An answer that came with it goes again,
 * and one that went or was put right is as it was.
 */
export function undoOf(before: Application, after: Application): Patch {
  const back: Record<string, unknown> = {};
  /** Whether the change touched something. */
  const moved = (key: keyof Application) =>
    JSON.stringify(before[key] ?? null) !== JSON.stringify(after[key] ?? null);
  for (const reply of before.replies) {
    const now = after.replies.find(({ id }) => id === reply.id);
    // Recording an answer moves the status by itself.
    if (!now)
      return {
        reply: { kind: reply.kind as NewReply["kind"], ...said(reply) },
      };
    if (JSON.stringify(said(now)) !== JSON.stringify(said(reply)))
      return { reply: { id: reply.id, ...said(reply) } };
  }
  for (const key of PLAN) if (moved(key)) back[key] = before[key] ?? null;
  const came = after.replies.find(
    ({ id }) => !before.replies.some((reply) => reply.id === id),
  );
  if (came) back.reply = { id: came.id, remove: true };
  if (came || STATUS.some(moved))
    for (const key of STATUS) back[key] = before[key] ?? null;
  // Only a sent application that waits can carry reminders.
  const waits = before.stage === "applied";
  if (waits && moved("news_on")) back.news_on = before.news_on ?? null;
  if (waits && moved("asked_again_on"))
    back.asked_again_on = before.asked_again_on ?? null;
  if ((waits || before.outcome === "no_response") && moved("snoozed_until"))
    back.snoozed_until = before.snoozed_until ?? null;
  return back as Patch;
}

/** How fast the answers came. Only those with a day are counted for it. */
export function pace(answers: number, days: number | null | undefined) {
  if (days == null) return "";
  const within = Math.ceil(days);
  const time = within ? plural(within, "day") : "";
  if (answers === 1) return time ? ` after ${time}` : " the same day";
  return `. Where chai knows the day, half of the answers came ${time ? `within ${time}` : "the same day"}`;
}
