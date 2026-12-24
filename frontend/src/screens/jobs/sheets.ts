import type { Job, JobSummary } from "./model";

/** A sheet over the page: what it does, and with which job. */
export type SheetOf =
  | { kind: "correct" | "merge" | "found"; job: Job }
  | { kind: "forget"; jobs: JobSummary[] };
export type OpenSheet = (sheet: SheetOf) => void;
