// What stands in the sheet of the teapot below its first line: how far the
// checks are, what is read now, what runs beside them and the plan.
import { Fragment, useEffect, useState, type RefObject } from "react";
import type { Schema } from "../api/client";
import { useMatching, usePlan } from "../query/shell";
import { capital, formatNumber, inert, plural } from "../ui/format";
import Answers from "./Answers";
import { runSays, type Now } from "./aiWords";
import { hasLeft, onceMore, openLimits, question } from "./limit";
import type { Checks } from "./needs";
import { planPots } from "./plan";
import { around, roughly } from "./progress";
import { href } from "./router";

/** Where the checks stop next because of this limit, if they are on and it holds nothing yet. */
const stopOf = (checks: Checks | undefined, kind: "short" | "long") => {
  const limit = checks?.enabled ? checks.plan?.[kind] : null;
  return limit?.used_percent != null && !limit.holds && !limit.goes_past
    ? limit.stops_at
    : null;
};

/** When all waiting jobs are checked, or what stops the checks before that. */
function Ends({
  checks,
  now,
  works,
}: {
  checks: Checks;
  now: Date;
  works?: boolean;
}) {
  const { ends_at, goes_on, goes_on_at, later } = checks.progress;
  if (checks.state === "daily_limit")
    return (
      <p>
        {/* Not "a day": after midnight nothing is checked today yet. */}
        The daily limit is reached: {plural(checks.used_today, "check")} in the
        last 24 hours.
        {works &&
          checks.resume_at &&
          ` The checks go on ${onceMore(checks.resume_at, now, true)}.`}
      </p>
    );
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
  now: { counts, more, needs, works },
  program,
  others = [],
  box,
}: {
  checks?: Checks;
  now: Now;
  /** Whose plan it shows. */
  program: Schema<"AiRun">["program"] | null;
  /** What the person allowed once and the first line does not say. */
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
  const used = usePlan(program, checks?.account);
  const own = program === checks?.harness ? checks : undefined;
  const pots = planPots(used.isSuccess ? used.data : undefined, now, own?.plan);
  const close = () => box.current?.hidePopover();

  const { checked_today = 0, goes_on, reading = [] } = checks?.progress ?? {};
  const all = checks ? checked_today + checks.waiting : 0;
  const far = checks?.enabled && !needs && all > 0;
  const second = needs?.why ?? (counts && far ? null : more);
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
          <Ends checks={checks} now={now} works={works} />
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
      {others.length > 0 && (
        <>
          <p className="used">
            <small>Beside it</small>
          </p>
          {others.map((run) => (
            <p key={run.purpose}>{runSays(run)}.</p>
          ))}
          {goes_on && <p>The checks go on.</p>}
        </>
      )}
      <p className="used">
        <small>
          How much of the plan is used{pots.length ? "" : ": not known"}
        </small>
      </p>
      {pots.map(({ kind, pot }, at) => {
        const stop = stopOf(own, kind);
        return (
          <Fragment key={kind}>
            <p>
              {capital(
                (pots.length > 1 ? ["top pot, ", "lower pot, "][at] : "") +
                  pot.says,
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
