import { lazy, Suspense, type ReactNode } from "react";
import { onDevice } from "../../api/client";
import { useMatching } from "../../query/shell";
import { loaded } from "../../shell/Broken";
import { part } from "../../shell/part";
import { href, navigate, useRoute } from "../../shell/router";
import { Button } from "../../ui/Button";
import { AT_COMPUTER, TRY_AGAIN } from "../../ui/computer";
import { Trouble, Waiting } from "../../ui/Trouble";
import { useSources } from "../sources/queries";
import { Looking } from "./Looking";

/** Only a visit from Add a job needs the ad. */
const AddedJob = part<{ id: string }>(
  () =>
    import("../../shell/AddJob").then(({ AddedJob }) => ({
      default: AddedJob,
    })),
  null,
);

const Review = part(
  () => import("./Review"),
  <Waiting>Opening your choices.</Waiting>,
);

/** What the AI does from now on: loaded for this step only. */
const AiStands = lazy(() => loaded(() => import("./AiStands")));

/** One of the things that happen from now on. */
const Does = ({ where, children }: { where: string; children: ReactNode }) => (
  <div>
    <strong>{where}</strong> {children}
  </div>
);

/** The end: what happens next, what a person does, and what the AI does. */
export default function Open() {
  const checks = useMatching();
  const id = useRoute().query.get("job");
  if (!checks.data)
    return checks.isError ? (
      <Trouble
        title="Could not read your settings"
        onRetry={() => void checks.refetch()}
      >
        {TRY_AGAIN}
      </Trouble>
    ) : (
      <Waiting>Opening your choices.</Waiting>
    );
  return (
    <>
      {id && <AddedJob id={id} />}
      {!checks.data.before_start ? (
        <Started />
      ) : onDevice ? (
        <>
          <h1 className="ch-sign" tabIndex={-1}>
            Before chai starts
          </h1>
          <p>{AT_COMPUTER}</p>
        </>
      ) : (
        <Review />
      )}
    </>
  );
}

/** Existing searches keep their own controls. */
function Started() {
  const { data } = useSources();
  return (
    <>
      <h1 className="ch-sign" tabIndex={-1}>
        Your street is open
      </h1>
      <div className="ch-rows">
        {!!data?.items.length && (
          <Does where="In the morning">
            new jobs are in the paper. Circle the ones you like.
          </Does>
        )}
        <Does where="At the desk">you prepare a CV and send it yourself.</Does>
        <Does where="On the street">you see how each one is going.</Does>
        <Suspense fallback={null}>
          <AiStands />
        </Suspense>
      </div>
      <div className="more">
        <Looking>
          <div className="ch-note">
            <div className="ch-lead">Chai looks nowhere yet</div>
            <p>New jobs come once you say where.</p>
            <a className="ch-btn" href={href("setup", {}, { step: "jobs" })}>
              Choose where to look
            </a>
          </div>
        </Looking>
      </div>
      <div className="foot">
        <Button onClick={() => navigate(href("setup", {}, { step: "jobs" }))}>
          Back
        </Button>
        <Button main onClick={() => navigate(href("street"))}>
          Go to Street
        </Button>
      </div>
    </>
  );
}
