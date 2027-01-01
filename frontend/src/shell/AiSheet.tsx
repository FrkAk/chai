// What stands in the sheet of the teapot below its first line, which is the one
// of the header: how the checks stand and how far they are, what is read now,
// what else runs, and their plan.
import { Fragment, useEffect, useState, type RefObject } from "react";
import type { Schema } from "../api/client";
import { useMatching, usePlan } from "../query/shell";
import { capital, formatNumber, inert, plural } from "../ui/format";
import Answers from "./Answers";
import { holdOf } from "./ai";
import { runSays, type Now } from "./aiWords";
import { hasLeft, NAMES, onceMore, openLimits, question } from "./limit";
import { needsYou, type Checks } from "./needs";
import { planPots } from "./plan";
import { around, checksSay, roughly } from "./progress";
import { href } from "./router";

/** Where the checks stop next because of this limit, if they are on and it holds nothing yet. */
const stopOf = (checks: Checks | undefined, kind: "short" | "long") => {
  const limit = checks?.enabled ? checks.plan?.[kind] : null;
  return limit?.used_percent != null && !limit.holds && !limit.goes_past
    ? limit.stops_at
    : null;
};

/** When all waiting jobs are checked, or what stops the checks before that. */
function Ends({ checks, now }: { checks: Checks; now: Date }) {
  const { ends_at, goes_on, goes_on_at, later } = checks.progress;
  if (!goes_on) return null;
  if (!ends_at) return <p>The time left is not known yet.</p>;
  if (goes_on_at)
    return (
      <p>
        The daily limit stops the checks {around(ends_at, now)}. They go on{" "}
        {onceMore(goes_on_at, now, true)}.
      </p>
    );
  const left = roughly(ends_at, now);
  const canStop = stopOf(checks, "short") ?? stopOf(checks, "long");
  return (
    <p>
      {left ? (
        <>
          About <strong>{left}</strong> left, until {around(ends_at, now)}
          {canStop && ", if the plan lasts"}.
        </>
      ) : (
        "A few minutes left."
      )}
      {later > 0 &&
        ` ${plural(later, "job is", "jobs are")} tried again later.`}
    </p>
  );
}

/** Drawn only while the sheet is open: it reads and counts seconds meanwhile. */
export default function AiSheet({
  checks,
  now: { more },
  program,
  others = [],
  box,
}: {
  checks?: Checks;
  now: Now;
  /** Whose plan the pots of the header show. */
  program: Schema<"AiRun">["program"] | null;
  /** What the person allowed once. The first of them is the first line. */
  others?: Checks["runs"];
  /** The sheet itself. */
  box: RefObject<HTMLElement | null>;
}) {
  useMatching(undefined, checks && [checks.state]);
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);
  // The plan of the checks, whatever else runs, but never that of another account.
  const harness =
    checks?.state === "account_changed" ? null : (checks?.harness ?? program);
  const used = usePlan(harness, checks?.account);
  const pots = planPots(
    used.isSuccess ? used.data : undefined,
    now,
    harness && checks?.plan,
  );
  const close = () => box.current?.hidePopover();

  const { checked_today = 0, reading = [] } = checks?.progress ?? {};
  const needs =
    checks && needsYou(checks) ? holdOf({ ...checks, enabled: true }) : null;
  const all = checks ? checked_today + checks.waiting : 0;
  const far = checks?.enabled && !needs && all > 0;
  const second = checks ? checksSay(checks, now) : more;
  return (
    <>
      {second && <p>{second}</p>}
      {far && (
        <>
          <div
            className="bar"
            style={{ backgroundSize: `${(100 * checked_today) / all}%` }}
          />
          <p>
            <span className="ch-row">
              <span>
                <strong>{formatNumber(checked_today)}</strong> checked today
              </span>
              <span>
                <strong>{formatNumber(checks.waiting)}</strong> waiting
              </span>
            </span>
          </p>
          <Ends checks={checks} now={now} />
        </>
      )}
      {reading.length > 0 && (
        <>
          <p className="used">
            <small>
              Now: {plural(reading.length, "agent")}, 1 job
              {reading.length > 1 && " each"}
            </small>
          </p>
          {reading.map(({ job_id, title, company, since }) => (
            <p key={job_id}>
              <span className="ch-row">
                <span>
                  {inert([title, company].filter(Boolean).join(", "))}
                  {checks!.asked.some((job) => job.job_id === job_id) &&
                    ". You asked for it"}
                </span>
                <small>
                  {Math.max(0, Math.round((+now - Date.parse(since)) / 1000))}
                  &nbsp;s
                </small>
              </span>
            </p>
          ))}
        </>
      )}
      {others.length > 1 && (
        <>
          <p className="used">
            <small>Beside it</small>
          </p>
          {others.slice(1).map((run) => (
            <p key={run.purpose}>{runSays(run)}.</p>
          ))}
        </>
      )}
      <p className="used">
        <small>
          How much of the {harness && `${NAMES[harness]} `}plan is used
          {pots.length ? "" : ": not known"}
        </small>
      </p>
      {pots.map(({ kind, pot }, at) => {
        const stop = stopOf(checks, kind);
        return (
          <Fragment key={kind}>
            <p>
              {capital(
                (pots.length > 1 && harness === program
                  ? ["top pot, ", "lower pot, "][at]
                  : "") + pot.says,
              )}
            </p>
            {stop && <p>The checks stop at {stop}%.</p>}
          </Fragment>
        );
      })}
      {checks &&
        openLimits(checks).map((limit) => {
          const { used, then } = question(checks, limit);
          return (
            <Fragment key={limit}>
              <p className="used">
                {used} {then}
                {checks.plan![limit]!.holds &&
                  hasLeft(checks) &&
                  " What you start yourself still runs."}
              </p>
              <Answers
                checks={checks}
                limit={limit}
                // A second press would be about what comes next, unread.
                onDone={close}
                onLost={() => box.current?.focus()}
              />
            </Fragment>
          );
        })}
      <a
        href={needs?.to ?? href("settings", {}, { section: "preparation" })}
        onClick={close}
      >
        {needs?.act ?? "AI settings"}
      </a>
    </>
  );
}
