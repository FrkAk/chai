// "Check it now": one job goes to the AI next, because the person wants it.
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { api, ApiError, call } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { invalidate } from "../../query/query";
import { useMatching } from "../../query/shell";
import { onceGone } from "../../shell/Main";
import type { Checks } from "../../shell/needs";
import { Button, TextButton } from "../../ui/Button";
import { useOffline } from "../../ui/Frame";
import { NotDone } from "../../ui/Trouble";
import { PROGRAMS } from "../ai/programs";
import { once } from "./JobCard";
import { askedLine, refusedLine } from "./check";
import { fetchJob } from "./data";
import type { Job } from "./model";

/** What became of the check the person asked for, if they did. */
const askedOf = (checks: Checks | undefined, job: Job) =>
  checks?.asked.find(({ job_id }) => job_id === job.id)?.state;

/** Whether the person asked for the check of this job, and it is still to come. */
export const isAsked = (checks: Checks | undefined, job: Job) =>
  ["waiting", "running"].includes(askedOf(checks, job) ?? "");

/** A press can bypass the off switch, but it cannot grant permission. */
export const needsPermission = (checks: Checks) =>
  checks.state === "not_allowed" || checks.state === "recovery_required";

/** The button, and what becomes of it until the opinion is here. */
export function CheckNow({ job }: { job: Job }) {
  const offline = useOffline();
  const { data } = useMatching();
  const box = useRef<HTMLDivElement>(null);
  const line = useRef<HTMLParagraphElement>(null);
  // The opinion before the check, from its beginning until the job is read again after it.
  const [since, setSince] = useState<{ judged_at?: string }>();
  const ask = useApiMutation({
    touches: ["matching"],
    mutationFn: (take_back: boolean) =>
      call(
        api.POST("/api/v1/matching/retry", {
          body: { job_id: job.id, take_back },
        }),
      ),
    onSuccess: (now) => {
      if (!isAsked(now, job)) setSince(undefined);
    },
  });
  const state = askedOf(data, job);
  const open = isAsked(data, job);
  const judged_at = job.verdict?.judged_at;
  const isHere = since && !state && judged_at !== since.judged_at;
  // The check ends before its opinion is on the page: until then the line stays.
  const busy = open || (since && !state && !isHere);
  /** The line goes. If it has the focus, the opinion takes that. */
  function leaveLine() {
    if (document.activeElement === line.current)
      box.current
        ?.closest("section")
        ?.querySelector<HTMLElement>(".ch-lead")
        ?.focus();
  }
  const began = useEffectEvent(() => setSince({ judged_at }));
  const ended = useEffectEvent(async () => {
    if (!since) return;
    void invalidate(["jobs", "stats"]);
    if (state) return setSince(undefined);
    const now = await fetchJob(job.id, 0).catch(() => job);
    if (now.verdict?.judged_at !== since.judged_at) return;
    leaveLine();
    setSince(undefined);
  });
  useEffect(() => void (open ? began() : ended()), [open]);
  const arrived = useEffectEvent(leaveLine);
  useEffect(() => {
    if (isHere) arrived();
  }, [isHere]);
  if (
    !data?.harness ||
    needsPermission(data) ||
    job.triage !== "new" ||
    job.verdict?.kept_at ||
    !job.posting.trim()
  )
    return null;

  /** Ask for the check or take that back. The pressed button goes, so the focus stays here. */
  function press(button: HTMLElement, take_back = false) {
    onceGone(button, () =>
      box.current
        ?.querySelector<HTMLElement>(take_back ? "button" : "[tabindex]")
        ?.focus(),
    );
    ask.mutate(take_back);
  }
  const shown = state ?? (busy ? "running" : undefined);
  const said =
    shown && !(job.group?.refusal && shown === "failed")
      ? askedLine(data, { job_id: job.id, state: shown })
      : null;
  const why =
    ask.error instanceof ApiError ? refusedLine(data, ask.error) : null;
  return (
    <div ref={box} className="stack s">
      <p
        ref={line}
        role="status"
        tabIndex={-1}
        className={isHere ? "unseen" : undefined}
        hidden={!said && !isHere}
      >
        {isHere && "The opinion is here."}
        {said?.text}{" "}
        {said?.hold && (
          <a className="ch-link" href={said.hold.to}>
            {said.hold.act}
          </a>
        )}
      </p>
      {ask.error && !busy && (
        <NotDone
          error={ask.error}
          what="It is not checked."
          unsure="The check may still come. If it does not, press again."
        >
          {why?.text}{" "}
          {why?.hold && (
            <a className="ch-link" href={why.hold.to}>
              {why.hold.act}
            </a>
          )}
        </NotDone>
      )}
      {state === "waiting" && (
        <span>
          <TextButton
            disabled={offline}
            busy={ask.isPending && "Taking it back"}
            onClick={({ currentTarget }) => press(currentTarget, true)}
          >
            Take it back
          </TextButton>
        </span>
      )}
      {!busy && (
        <>
          <span>
            <Button
              disabled={offline}
              busy={ask.isPending && "Asking"}
              onClick={(event) => once(() => press(event.currentTarget))(event)}
            >
              {state === "failed" && !job.group?.refusal
                ? "Try again"
                : job.verdict
                  ? "Check it again"
                  : "Check it now"}
            </Button>
          </span>
          {!data.enabled && (
            <p className="ch-soft">
              Only this ad goes to {PROGRAMS[data.harness].company}, with what
              you look for and rule out, your languages and some earlier
              decisions, as you allowed.
            </p>
          )}
        </>
      )}
    </div>
  );
}
