import { needsYou, type Checks, type NeedsYou } from "./needs.ts";
import { href } from "./routes.ts";

/** Why no job is checked, and the page that puts it right. */
export interface Hold {
  why?: string;
  /** The words of the link. */
  act: string;
  to: string;
}
const yourAi = href("settings", {}, { section: "preparation" });
const OFF: Hold = { act: "Turn it on", to: yourAi };
/** What has to be done by the person before jobs are checked again. */
const HELD: Record<NeedsYou | "automation_paused", Hold> = {
  account_changed: {
    why: "It does not show the sign-in you allowed.",
    act: "Look at the account",
    to: yourAi,
  },
  automation_paused: {
    why: "Chai is paused.",
    act: "See the sources",
    to: href("sources"),
  },
  cli_missing: {
    why: "Chai did not find its harness.",
    act: "See what to do",
    to: yourAi,
  },
  codex_warning: {
    why: "Codex reported a warning.",
    act: "See what to do",
    to: yourAi,
  },
  failed: {
    why: "It cannot read its list of past checks.",
    act: "See what to do",
    to: yourAi,
  },
  helper_failed: {
    why: "The checks stopped several times.",
    act: "See what to do",
    to: yourAi,
  },
  model_unavailable: {
    why: "Your account does not have this model.",
    act: "See what to do",
    to: yourAi,
  },
  no_runner: {
    why: "Nothing runs the checks.",
    act: "See what to do",
    to: yourAi,
  },
  not_allowed: {
    why: "You have not allowed it yet.",
    act: "See what it needs",
    to: yourAi,
  },
  pending_login: {
    why: "It is signed out.",
    act: "See how to sign in",
    to: yourAi,
  },
  recovery_required: {
    why: "The recovery of your data is not finished.",
    act: "See what to do",
    to: yourAi,
  },
  search_not_described: {
    why: "You have not said yet what you look for.",
    act: "Write it down",
    to: href("preferences"),
  },
};

/** What keeps new jobs from being checked; null while they are, or will be by themselves. */
export function holdOf(
  checks: Pick<Checks, "enabled" | "state" | "resume_at" | "harness">,
) {
  if (!checks.enabled || checks.state === "off") return OFF;
  if (checks.state === "automation_paused") return HELD.automation_paused;
  if (checks.state === "account_changed" && checks.harness === "antigravity")
    return {
      why: "The permission needs updating.",
      act: "Review permission",
      to: yourAi,
    };
  return needsYou(checks) ? HELD[checks.state] : null;
}

/** The limits of the plan that hold the checks, one or both. */
export const holding = (plan: Checks["plan"]) =>
  [plan?.short, plan?.long].flatMap((limit) => (limit?.holds ? [limit] : []));

/** That new jobs are not checked now, and why. */
export const notNow = (hold: Hold, name: string) =>
  hold === OFF
    ? `${name} is off for new jobs.`
    : `${name} does not check new jobs now. ${hold.why}`;
