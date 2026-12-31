import { useRef } from "react";
import { usePlan } from "../../query/shell";
import Answers from "../../shell/Answers";
import { openLimits, type LimitKind } from "../../shell/limit";
import { planPots } from "../../shell/plan";
import { capital } from "../../ui/format";
import { Trouble, Waiting } from "../../ui/Trouble";
import { PROGRAMS } from "../ai/programs";
import { aboutPlan, isOtherAccount, planHold } from "./ai";
import type { Checks, Chosen } from "./useYourAi";

/** Read the new state of this same row when a pressed button goes away. */
function LimitRow({
  kind,
  text,
  checks,
}: {
  kind: LimitKind;
  text: string;
  checks?: Checks;
}) {
  const row = useRef<HTMLDivElement>(null);
  return (
    <div className="plan-limit" role="listitem" ref={row} tabIndex={-1}>
      <div>{capital(text)}</div>
      {checks && (
        <div className="ch-row wrap">
          <Answers
            checks={checks}
            limit={kind}
            onLost={() => row.current?.focus({ preventScroll: true })}
          />
        </div>
      )}
    </div>
  );
}

/** How much of the plan is used by all the person does, in the words of the teapot's sheet. */
export function PlanNow({
  data,
  ai,
  stale,
}: {
  data: Checks;
  ai: Chosen;
  stale: boolean;
}) {
  const { harness } = data;
  const program = harness ? ai.programs.data?.[harness] : undefined;
  const isOther = isOtherAccount(data, program);
  const { isError, isFetching, isLoading, refetch, ...used } = usePlan(
    isOther ? null : harness,
    data.account,
  );
  // After a read that failed, the last answer is not about now.
  const plan = isError ? undefined : used.data;
  const rows = planPots(plan, new Date(), isOther ? null : data.plan);
  const limits = rows.map(({ pot }) => pot);
  const hold = planHold(data);
  const offer =
    stale || isOther
      ? []
      : openLimits(data).filter(
          (kind) => kind !== hold && data.plan?.[kind]?.asks,
        );
  const isKnown = limits.some(({ level }) => level !== "closed");
  return (
    <section className="stack" aria-labelledby="plan">
      <h2 className="ch-sign" id="plan">
        How much of the plan is used
      </h2>
      {limits.length > 0 && (
        <div className="ch-rows" role="list" aria-label="Limits">
          {rows.map(({ kind, pot }, index) =>
            pot.says &&
            (offer.includes(kind) ||
              limits.findIndex(({ says }) => says === pot.says) === index) ? (
              <LimitRow
                key={kind}
                kind={kind}
                text={pot.says}
                checks={offer.includes(kind) ? data : undefined}
              />
            ) : null,
          )}
        </div>
      )}
      {isLoading && !isKnown ? (
        <Waiting>{`Asking ${PROGRAMS[harness!].name}.`}</Waiting>
      ) : isError ? (
        <Trouble
          title="Could not read the plan"
          trying={isFetching}
          onRetry={() => void refetch()}
        >
          {isKnown
            ? "These are the last numbers the job checks know."
            : "Chai did not answer."}
        </Trouble>
      ) : (
        aboutPlan(data, program, plan, limits).map((text) => (
          <p key={text}>{text}</p>
        ))
      )}
    </section>
  );
}
