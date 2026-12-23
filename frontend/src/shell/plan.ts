// How full the two pots are, and the same in words. No React: tests/shell.test.mjs runs it directly.
import type { Schema } from "../api/client";
import { duration, nearTime } from "../ui/format.ts";

/** How full a pot is, in the order of the picture. Nobody can look into a closed one. */
export const LEVELS = ["full", "half", "little", "empty", "closed"] as const;

type Window = Schema<"Window">;
export interface Pot {
  level: (typeof LEVELS)[number];
  /** "5 hours: 30% used, until 18:00". Without it there is no such limit. */
  says?: string;
}

const MINUTE = 60_000;
const DAY = 24 * 60;
/** The service and this page each keep a reading for 15 minutes. An older one is of a sleep or a read that hangs. */
const KEEPS = 35 * MINUTE;

/** One limit. After its reset, or long after it was read, the old number says nothing. */
function potOf(
  { minutes, resets_at, used_percent }: Window,
  readAt: string,
  now: Date,
): Pot {
  const name = duration(minutes);
  const end = new Date(resets_at ?? Date.parse(readAt) + minutes * MINUTE);
  if (end <= now || +now - Date.parse(readAt) > KEEPS)
    return { level: "closed", says: `${name}: not known` };
  return {
    level:
      used_percent < 30
        ? "full"
        : used_percent < 70
          ? "half"
          : used_percent < 100
            ? "little"
            : "empty",
    // A limit that is nearly reached is not reached.
    says:
      `${name}: ${Math.floor(used_percent)}% used` +
      (resets_at ? `, until ${nearTime(resets_at, now, true)}` : ""),
  };
}

/** One limit as the checks know it, which can be only that there is one. */
function potFrom(
  { minutes, until, used_percent }: Schema<"PlanLimit">,
  now: Date,
): Pot {
  if (minutes === null) return { level: "closed", says: "limit not known" };
  return used_percent === null
    ? { level: "closed", says: `${duration(minutes)}: not known` }
    : potOf(
        { minutes, used_percent, resets_at: until },
        now.toISOString(),
        now,
      );
}

/**
 * The upper pot is the limit of some hours and the lower one that of the week.
 * A plan with only one of them has it in the upper pot. They are told apart by
 * their length, as the service does, since a program may give them in any order.
 * What the checks know of a limit, `limits`, comes first, also that it is not
 * known: they act by it, and it is read more often than the plan.
 */
export function pots(
  plan: Schema<"Plan"> | undefined,
  now: Date,
  limits?: Schema<"PlanLimits"> | null,
): Pot[] {
  const closed: Pot = { level: "closed" };
  const windows = plan?.state === "known" ? plan.windows : [];
  const known = [
    {
      limit: limits?.short,
      same: windows.filter(({ minutes }) => minutes <= DAY * 1.05),
    },
    {
      limit: limits?.long,
      same: windows.filter(({ minutes }) => minutes >= 7 * DAY * 0.95),
    },
  ].flatMap(({ limit, same }) => {
    if (limit) return [potFrom(limit, now)];
    // Of two alike, the fuller one ends the work first.
    const [first] = same.sort((a, b) => b.used_percent - a.used_percent);
    return first ? [potOf(first, plan!.read_at!, now)] : [];
  });
  return [known[0] ?? closed, known[1] ?? closed];
}
