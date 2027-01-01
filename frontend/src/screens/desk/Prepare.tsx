import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useIsMutating } from "@tanstack/react-query";
import { TextButton } from "../../ui/Button";
import { Sheet } from "../../ui/Sheet";
import { Waiting } from "../../ui/Trouble";
import { useRevision, type Application } from "../applications/data";
import { sentOn, undoOf } from "../applications/list";
import { standOf } from "../applications/words";
import { useAsking } from "./AskedFor";
import { runKey, useRefreshDesk, useRun } from "./cv";
import { useChange } from "./data";
import { DeskPage, usePlaces } from "./DeskPage";
import { openedSite } from "./opened";
import { useCurrentDocuments } from "./papers";
import { AppliedTo, BuildingCard, Sill, Slip, Stands } from "./parts";
import { MoreOf } from "./MoreOf";
import type { DeskSlip } from "./Slips";
import { PaperSheet, sheet } from "./sheets";
import { lookAt } from "./where";

const Papers = sheet("Your papers", () => import("./Unfinished"));
const Writing = sheet("CV, a new version", () => import("./Writing"));
const NewVersion = sheet("Changes", () => import("./NewVersion"));

/** One application keeps its sheets while the work in the middle changes. */
export default function Prepare({
  app,
  writing,
  editing,
  edits: [changed, setChanged],
  visible,
}: {
  app: Application;
  writing: boolean;
  editing: boolean;
  edits: [boolean, (changed: boolean) => void];
  visible: boolean;
}) {
  const current = useCurrentDocuments(app.id);
  const read = useRun(app.id, writing);
  // The try without a PDF that they left, for the CV that still waits.
  const [left, leaveTry] = useState<string | null>(null);
  const latest =
    read.data?.waiting && read.data.id === left ? read.data.waiting : read.data;
  const [previous, remember] = useState(latest);
  const saving = useIsMutating({ mutationKey: runKey(app.id) });
  const replaced =
    changed &&
    (previous?.id !== latest?.id ||
      (previous?.state !== latest?.state &&
        !(previous?.code === "too_long" && latest?.state === "review")));
  // While a CV is put in use, its review stays until the desk that follows is known.
  const leaving = saving > 0 && !latest;
  if (!editing && !replaced && !leaving && latest !== previous)
    remember(latest);
  // The ad and CV refresh separately. Either read can still have the older answer.
  const reviewRun = writing ? previous : null;
  const run =
    reviewRun &&
    (replaced ||
      reviewRun.ad_changed ||
      latest?.ad_changed ||
      reviewRun.job_content_version == null ||
      reviewRun.job_content_version !== app.job.content_version)
      ? { ...reviewRun, to_send: [] }
      : reviewRun;
  const state = run?.state;
  useRefreshDesk(run);
  // What the middle shows next is here before it is needed.
  useEffect(() => {
    for (const next of [Papers, Writing, NewVersion, PaperSheet])
      void next.load();
  }, []);
  const { send, told, busy } = useChange(app);
  const [slip, setSlip] = useState<DeskSlip | null>(null);
  const [asking, setAsking] = useAsking(app);
  const places = usePlaces("posting", visible);
  const { phone, choose, setOnStep, setSide } = places;
  const review =
    run &&
    (state === "review" ||
      (run.code === "too_long" && run.page && run.sections && !run.waiting));
  const newer = replaced && latest?.state === "review";
  const live = newer || (review && !replaced);
  const stands = live ? { ...app, cv_writing: "review" as const } : app;
  const note = newer ? "A newer CV is ready." : "This review is out of date.";
  const toWaiting =
    run?.waiting && !replaced
      ? () => {
          leaveTry(run.id);
          setChanged(false);
        }
      : undefined;
  const revision = useRevision(review ? run.document_id : null);
  const step = !writing ? "Papers" : review ? "Changes" : "New CV";
  const result =
    run && (review || state === "failed" || state === "stopped")
      ? run.id
      : null;
  const [shown, show] = useState<string | null>(null);
  const arrival = result && shown !== result && !editing;
  if (arrival) {
    show(result);
    setSide(review ? "cv" : "posting");
    setOnStep(true);
  }
  const [wasWriting, setWasWriting] = useState(writing);
  if (wasWriting !== writing) {
    setWasWriting(writing);
    setOnStep(true);
  }
  const work = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const at = document.activeElement;
    if (!shown) return;
    const tabs = at?.closest(".desk-tabs");
    if (tabs) tabs.querySelector<HTMLElement>("[aria-selected=true]")?.focus();
    else if (at === document.body || !at?.checkVisibility())
      work.current?.focus();
  }, [shown]);
  /** Record an application that was sent with something missing. */
  async function stamp(patch = sentOn(), version?: number, before = app) {
    const sent = await send(patch, version);
    told(<AppliedTo app={sent} />, sent, undoOf(before, sent));
  }
  return (
    <>
      {visible && (
        <Sill
          app={app}
          more={
            !writing && (
              <MoreOf
                app={app}
                onRequirement={
                  asking || app.requirements.length
                    ? undefined
                    : () => {
                        choose("step");
                        setAsking(true);
                      }
                }
                onOpen={setSlip}
              />
            )
          }
        >
          {writing && (
            <a className="ch-btn" href={lookAt(app.id, "papers")}>
              Back to your papers
            </a>
          )}
        </Sill>
      )}
      <DeskPage
        app={app}
        current={current}
        step={step}
        places={places}
        work={work}
        found={!writing}
        omit={writing && !review ? "letter" : undefined}
        extra={
          review
            ? {
                id: "cv",
                label: "CV",
                sheet: (
                  <NewVersion
                    loadingTitle="CV"
                    read={revision}
                    run={run}
                    changed={changed}
                    onChanges={phone ? () => places.jump("step") : undefined}
                  />
                ),
              }
            : undefined
        }
        card={
          <BuildingCard
            app={app}
            state={standOf(stands) === "ready" ? "ready" : "draft"}
            off={
              writing
                ? ["applied", "interview", "offer"]
                : ["interview", "offer"]
            }
            busy={busy}
            details={phone ? (writing ? "hide" : "fold") : undefined}
            onAd={() => app.ready && openedSite(app.id)}
            onPlan={() => setSlip("plan")}
            onStamp={(name) => setSlip(name === "applied" ? "sent" : "end")}
          >
            <Stands
              app={stands}
              nextStep={
                live && run?.code === "too_long"
                  ? "take out some lines"
                  : undefined
              }
            />
          </BuildingCard>
        }
      >
        {replaced && !saving && run && (
          <div className="ch-note stack s" role="status">
            <p>{note} Your changes belong to this version.</p>
            <TextButton
              onClick={() => {
                setChanged(false);
                work.current?.focus();
              }}
            >
              Discard my changes and continue
            </TextButton>
          </div>
        )}
        {!writing ? (
          <Papers
            app={app}
            current={current}
            asking={asking}
            setAsking={setAsking}
          />
        ) : review ? (
          <NewVersion
            key={run.id}
            app={app}
            current={current}
            run={run}
            read={revision}
            onChanged={setChanged}
            onWaiting={toWaiting}
          />
        ) : read.isLoading ? (
          <Sheet title="CV, a new version">
            <Waiting>Opening it</Waiting>
          </Sheet>
        ) : (
          <Writing app={app} run={run} read={read} onWaiting={toWaiting} />
        )}
      </DeskPage>
      {visible && (
        <Slip
          open={slip}
          app={app}
          busy={busy}
          onStamp={writing ? undefined : stamp}
          onOpen={setSlip}
        />
      )}
    </>
  );
}
