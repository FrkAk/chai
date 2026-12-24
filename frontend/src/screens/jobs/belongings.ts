// What goes with a job that is deleted. No React: tested directly.
import type { Schema } from "../../api/client";
import { named, plural } from "../../ui/format.ts";

type Counts = Pick<
  Schema<"Job">,
  "application_count" | "document_count" | "note_count"
>;

/** "Its application, 2 papers and 3 notes", or nothing for a job without any. */
export function belongings(job: Counts) {
  const all = [
    job.application_count === 1
      ? "application"
      : job.application_count > 1 &&
        plural(job.application_count, "application"),
    job.document_count > 0 && plural(job.document_count, "paper"),
    job.note_count > 0 && plural(job.note_count, "note"),
  ].filter((part) => typeof part === "string");
  return all.length > 0 && `Its ${named(all, 3)}`;
}
