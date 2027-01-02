import { useState } from "react";
import { ApiError } from "../../api/client";
import { href, navigate } from "../../shell/router";
import { film } from "../../ui/art";
import { Button, TextButton } from "../../ui/Button";
import { TRY_AGAIN } from "../../ui/computer";
import { formatTime } from "../../ui/format";
import { streetLight } from "../../ui/look";
import { Reel } from "../../ui/Reel";
import { Sheet } from "../../ui/Sheet";
import { useSlip } from "../../ui/Slip";
import { Trouble } from "../../ui/Trouble";
import type { Application } from "../applications/data";
import { Refused } from "../applications/Refused";
import { refusal } from "../applications/words";
import {
  cutOff,
  STILL_WAITS,
  useReprint,
  type useRun,
  useStop,
  type Run,
} from "./cv";
import { failure, interrupted } from "./cvWords";
import { MakeCv } from "./sheets";
import { lookAt } from "./where";

const STEPS = [
  ["checking", "Checking the sign-in"],
  ["choosing", "Writing the CV"],
  ["making_pdf", "Making the PDF"],
] as const;

/** It is on its way: how far it is, and leaving or stopping it. */
function OnItsWay({ app, run }: { app: Application; run: Run }) {
  const { say } = useSlip();
  // The papers come first. Read again, this page would say that it was stopped.
  const stop = useStop(app.id, () => {
    navigate(lookAt(app.id, "papers"));
    say({ text: "Stopped. Your papers are as they were." });
  });
  const at = STEPS.findIndex(([step]) => step === run.step);
  // Without the AI only the PDF is made again.
  const steps = run.uses_ai ? STEPS : STEPS.slice(-1);

  return (
    <Sheet
      title="CV, a new version"
      end={`Started at ${formatTime(run.started_at)}`}
    >
      <ol className="ch-steps">
        {steps.map(([step, words]) => {
          const place = STEPS.findIndex(([other]) => other === step);
          return (
            <li
              key={step}
              className={place < at ? "done" : place === at ? "now" : ""}
              aria-current={place === at ? "step" : undefined}
            >
              {words}
            </li>
          );
        })}
      </ol>
      <div className="brew">
        <Reel src={film("stir", streetLight())} />
        <div role="status">
          <div className="ch-lead">
            {STEPS[Math.max(at, 0)][1]}. This can take a few minutes
          </div>
          <p>
            You can leave this page. Chai carries on, and the new CV waits here
            when it is done.
          </p>
        </div>
      </div>
      {stop.error && <Refused error={stop.error} what="Not stopped." />}
      <div className="ch-acts">
        <a className="ch-btn" href={href("street")}>
          Back to Street
        </a>
        <TextButton
          busy={stop.isPending && "Stopping"}
          onClick={() => stop.mutate(run.id)}
        >
          Stop it
        </TextButton>
      </div>
    </Sheet>
  );
}

/** There is no new CV: the reason, and the ways on. One from before is decided on first. */
function DidNotWork({
  app,
  run,
  onWaiting,
}: {
  app: Application;
  run: Run;
  onWaiting?: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const again = useReprint(app.id);
  const cut = cutOff(run);
  const stopped = run.state === "stopped";
  const { what, help } = cut
    ? interrupted(run.can_make_pdf)
    : stopped
      ? { what: "You stopped it.", help: "Your papers are as they were." }
      : failure(run, run.provider);
  return (
    <Sheet
      title={
        cut
          ? "This was interrupted"
          : stopped
            ? "This was stopped"
            : "This did not work"
      }
    >
      <Trouble short={what}>{run.waiting ? STILL_WAITS : help}</Trouble>
      {again.error && <Refused error={again.error} what="Not made." />}
      <div className="ch-acts">
        {run.waiting && (
          <Button main disabled={!onWaiting} onClick={onWaiting}>
            Look at the CV that waits
          </Button>
        )}
        {run.can_make_pdf && (
          <Button
            atComputer
            main={!run.waiting}
            busy={again.isPending && "Starting"}
            onClick={() => again.mutate({ run_id: run.id })}
          >
            Make the PDF again
          </Button>
        )}
        {!run.waiting && (
          <Button main={!run.can_make_pdf} onClick={() => setAsking(true)}>
            Start again
          </Button>
        )}
        <a
          className="ch-link"
          href={lookAt(app.id, app.ready ? "cv" : "papers")}
        >
          Add my own PDF
        </a>
      </div>
      {asking && <MakeCv app={app} onClose={() => setAsking(false)} />}
    </Sheet>
  );
}

/** Progress and ways to recover while no new version is ready. */
export default function Writing({
  app,
  run,
  read,
  onWaiting,
}: {
  app: Application;
  run: Run | null | undefined;
  read: ReturnType<typeof useRun>;
  onWaiting?: () => void;
}) {
  // It is not said to run still when chai itself may have been closed.
  if (read.error && (!run || run.state === "running"))
    return (
      <Sheet title="CV, a new version">
        <Trouble
          title="Chai could not see how far it is"
          onRetry={() => void read.refetch()}
          trying={read.isFetching}
        >
          {read.error instanceof ApiError
            ? refusal(read.error)
            : `Chai does not answer. ${TRY_AGAIN} This page then says what became of the CV. Your papers are as they were.`}
        </Trouble>
      </Sheet>
    );
  if (run?.state === "running") return <OnItsWay app={app} run={run} />;
  if (run?.state === "failed" || run?.state === "stopped")
    return <DidNotWork app={app} run={run} onWaiting={onWaiting} />;
  return (
    <Sheet title="CV, a new version">
      <p>There is no new version here. It was used or thrown away.</p>
    </Sheet>
  );
}
