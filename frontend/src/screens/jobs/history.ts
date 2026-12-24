// What happened to a job, in words. No React: tests/jobs.test.mjs runs it directly.
import { capital } from "../../ui/format.ts";
import { actorPhrase, VERDICTS } from "./summary.ts";

const EVENTS: Record<string, string> = {
  job_added: "Found",
  job_check_refused: "No opinion",
  job_check_failed: "No opinion",
  job_refreshed: "Its source changed the ad",
  job_edited: "Details corrected",
  jobs_merged: "Merged with another job",
  duplicate_cleared: "Kept apart from a job that looks the same",
  application_created: "Application started",
  application_updated: "Application changed",
  application_deleted: "Application removed",
  note_deleted: "Note deleted",
  note_pinned: "Note pinned",
  note_unpinned: "Note unpinned",
  verdict_kept: "Kept",
  verdict_unkept: "Hidden again",
};
/** What a recorded change is called in the history, before who made it. */
export function eventTitle(
  event: { kind?: unknown; payload?: unknown },
  actor?: string | null,
): string {
  const kind = String(event.kind ?? "");
  if (kind === "job_added" && actor === "owner") return "Added";
  const payload = (event.payload ?? {}) as Record<string, unknown>;
  if (kind === "triage_changed") {
    if (payload.to === "dismissed") return "Put aside";
    if (payload.to === "shortlisted") return "Circled";
    return payload.from === "dismissed" ? "Taken back" : "New again";
  }
  if (kind === "job_judged") {
    const verdict = VERDICTS[payload.verdict as keyof typeof VERDICTS];
    return verdict ? `Checked: ${verdict.toLowerCase()}` : "Checked";
  }
  return EVENTS[kind] || capital(kind.replaceAll("_", " "));
}
/** The same with who made it: "Circled by you". */
export function eventLine(
  event: Parameters<typeof eventTitle>[0],
  actor?: string | null,
) {
  const title = eventTitle(event, actor);
  if (event.kind === "job_refreshed") return title;
  if (event.kind === "duplicate_cleared" && actor === "owner")
    return "You kept it apart from a job that looks the same";
  return [title, actorPhrase(actor)]
    .filter(Boolean)
    .join(event.kind === "verdict_unkept" ? ", " : " ");
}
