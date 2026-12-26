import { usePlan } from "../../query/shell";
import { pots } from "../../shell/plan";
import { capital } from "../../ui/format";
import { Trouble, Waiting } from "../../ui/Trouble";
import { PROGRAMS } from "../ai/programs";
import { aboutPlan, isOtherAccount } from "./ai";
import type { Checks, Chosen } from "./useYourAi";

/** How much of the plan is used by all the person does, in the words of the teapot's sheet. */
export function PlanNow({ data, ai }: { data: Checks; ai: Chosen }) {
  const { harness } = data;
  const program = harness ? ai.programs.data?.[harness] : undefined;
  const isOther = isOtherAccount(data, program);
  const { isError, isFetching, isLoading, refetch, ...used } = usePlan(
    isOther ? null : harness,
    data.account,
  );
  // After a read that failed, the last answer is not about now.
  const plan = isError ? undefined : used.data;
  const limits = pots(plan, new Date(), isOther ? null : data.plan).filter(
    ({ says }) => says,
  );
  const isKnown = limits.some(({ level }) => level !== "closed");
  return (
    <section className="stack" aria-labelledby="plan">
      <h2 className="ch-sign" id="plan">
        How much of the plan is used
      </h2>
      {limits.length > 0 && (
        <div className="ch-rows" role="list" aria-label="Limits">
          {[...new Set(limits.map(({ says }) => says))].map((says) => (
            <div key={says} role="listitem">
              {capital(says!)}
            </div>
          ))}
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
