// When the AI needs the person. The first screen loads this; why, and what
// helps, stands in ai.ts.
import type { Schema } from "../api/client";

export type Checks = Schema<"Matching">;

/** The states that need the person. A pause does not: they chose it. */
const NEEDS_YOU = [
  "account_changed",
  "cli_missing",
  "codex_warning",
  "failed",
  "helper_failed",
  "model_unavailable",
  "no_runner",
  "not_allowed",
  "pending_login",
  "recovery_required",
  "search_not_described",
] as const satisfies Checks["state"][];
export type NeedsYou = (typeof NEEDS_YOU)[number];

/** Whether the AI needs the person. A failed check with a time tries again by itself. */
export const needsYou = <C extends Pick<Checks, "state" | "resume_at">>(
  checks: C,
): checks is C & { state: NeedsYou } =>
  (NEEDS_YOU as readonly string[]).includes(checks.state) &&
  !(checks.state === "failed" && checks.resume_at);

/** Whether the check of one job, which the person asked for, ends within minutes. */
export const asksForOne = ({ asked, state }: Pick<Checks, "asked" | "state">) =>
  state !== "pending_quota" && asked.some((job) => job.state !== "failed");

/** What the AI does now because the person allowed it once. */
export const allowedOnce = ({ runs }: Pick<Checks, "runs">) =>
  runs.find(({ purpose }) => purpose !== "check_job");
