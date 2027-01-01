import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../../api/client";
import { newKey } from "../../api/key";
import { isConflict, useApiMutation } from "../../query/mutation";
import { href, navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { inert, plural } from "../../ui/format";
import { Sheet } from "../../ui/Sheet";
import { Trouble } from "../../ui/Trouble";
import {
  TOUCHES,
  type Application,
  type RevisionDetail,
} from "../applications/data";
import { sentOn, undoOf } from "../applications/list";
import { refusal, standOf } from "../applications/words";
import type { DeskSlip } from "./Slips";
import { useAdding, useChange } from "./data";
import { PDF_RULE } from "./files";
import { leave, openHints } from "./hints";
import { Shown, type View } from "./Paper";
import {
  KIND_LABEL,
  allHere,
  papersOf,
  useCurrentDocuments,
  wordOf,
  type Kind,
} from "./papers";
import { AppliedTo, BuildingCard, Sill, Slip, Stands } from "./parts";
import { forgetSite, openedSite } from "./opened";
import { versionsOf } from "./queue";
import type { VersionsView } from "./Versions";
import { useByChai, Versions } from "./sheets";
import { runKey, useRun, waitingIn } from "./cv";
import { DeskPage, usePlaces } from "./DeskPage";
import { WithoutPdf } from "./WithoutPdf";
import { deskOf, lookAt } from "./where";
import { useChooser } from "../../ui/Field";
import { LookWindow } from "./Looks";

/** Keep the saved version and a retry key for each look and photo choice. */
function ChangeLook({
  paper,
  onClose,
}: {
  paper: RevisionDetail;
  onClose: (printed: boolean) => void;
}) {
  const [key] = useState(newKey);
  const portrait = useQuery({
    queryKey: ["career", "has-photo"],
    enabled: !paper.with_photo,
    gcTime: 0,
    queryFn: async ({ signal }) =>
      !!(await call(api.GET("/api/v1/career/photo", { signal }))).png,
  });
  const print = useApiMutation({
    mutationKey: runKey(paper.application_id),
    touches: TOUCHES,
    mutationFn: (body: Schema<"CVLook">) =>
      call(
        api.POST("/api/v1/documents/{document_id}/look", {
          params: { path: { document_id: paper.id } },
          body,
        }),
      ),
  });
  const error = print.error ?? portrait.error;
  return (
    <LookWindow
      chosen={paper.look!}
      photo={!!paper.with_photo}
      print={{
        hasPhoto: !!paper.with_photo || !!portrait.data,
        busy: print.isPending,
        error:
          isConflict(error) && error.currentVersion
            ? "This CV changed. Close this window and open the CV again."
            : error
              ? refusal(error)
              : undefined,
      }}
      onClose={() => onClose(false)}
      onUse={(look, with_photo) =>
        print.mutate(
          {
            expected_version: paper.version,
            look,
            with_photo,
            idempotency_key: `${key}-${look}-${with_photo}`,
          },
          { onSuccess: () => onClose(true) },
        )
      }
    />
  );
}

/** One paper beside what the check of its text found in it. */
export default function CheckDesk({
  app,
  kind,
}: {
  app: Application;
  kind: Kind;
}) {
  const current = useCurrentDocuments(app.id);
  const { send, told, busy } = useChange(app);
  const paper = current[kind];
  const places = usePlaces("look");
  const run = useRun(app.id, !!paper?.editable_cv).data;
  const reopen = useApiMutation({
    mutationKey: runKey(app.id),
    touches: TOUCHES,
    mutationFn: (body: Schema<"CVReopen">) =>
      call(
        api.POST("/api/v1/applications/{application_id}/cv/reopen", {
          params: { path: { application_id: app.id } },
          body,
        }),
      ),
  });
  const all = versionsOf(current.revisions, kind);
  const { adding, refused, add, stop } = useAdding(app, kind, all[0] ?? null);
  const [slip, setSlip] = useState<DeskSlip | null>(null);
  const [versions, setVersions] = useState<VersionsView | null>(null);
  const [view, setView] = useState<View | undefined>();
  const [changing, changeLook] = useState<RevisionDetail>();
  const [, setLeft] = useState(0);
  const { ask, asked } = useByChai(app);
  const word = wordOf(kind);
  const chooser = useChooser(add, {
    label: `Your ${word} as a PDF`,
    accept: ".pdf,.tex,.ltx",
    several: true,
  });
  const checks = current.failed ? null : paper?.checks;
  const hints = paper && checks ? openHints(paper) : [];
  const next = kind === "cv" && !!current.letter?.complete;
  const ready = standOf(app) === "ready";
  // Another paper starts with its page again.
  const [seen, setSeen] = useState(paper?.id);
  if (paper && paper.id !== seen) {
    setSeen(paper.id);
    setView(undefined);
  }

  /** Record that it was sent, and leave the check. */
  async function stamp(patch = sentOn(), version?: number, before = app) {
    const sent = await send(patch, version);
    forgetSite();
    told(<AppliedTo app={sent} />, sent, undoOf(before, sent));
    navigate(deskOf(app.id));
  }

  const another = (
    <>
      {paper?.written_by && (
        <Button onClick={ask}>Let chai put a new one together</Button>
      )}
      <Button busy={!!adding && "Adding"} onClick={chooser.open}>
        Add another PDF
      </Button>
    </>
  );
  const findings = (
    <Sheet title="Things to look at" className="desk-look">
      {hints.length > 0 ? (
        <>
          <p>
            These are hints. You decide, and none of them stops you from
            sending.
          </p>
          <ul className="desk-hints">
            {hints.map((hint) => (
              <li key={hint.code} className="stack s">
                <strong className="any">{inert(hint.message)}</strong>
                <div className="ch-acts">
                  {hint.code === "no_text" && another}
                  <TextButton
                    onClick={() => {
                      leave(paper!.id, hint);
                      setLeft((count) => count + 1);
                    }}
                  >
                    Leave it
                  </TextButton>
                </div>
              </li>
            ))}
          </ul>
          <p>
            {paper?.written_by ? (
              <>
                To change your contact details, update{" "}
                <a href={href("profile")}>Profile</a>, then let chai put a new
                CV together.
              </>
            ) : (
              `Something is wrong? Correct it in your file, then add it again. ${PDF_RULE}.`
            )}
          </p>
          {!hints.some(({ code }) => code === "no_text") && (
            <div className="ch-acts">{another}</div>
          )}
        </>
      ) : checks ? (
        <>
          <div className="ch-lead" role="status">
            Nothing left to look at
          </div>
          <p>
            Read it once more yourself. A check cannot know if it sounds like
            you.
          </p>
          {next ? (
            <a className="ch-btn main" href={lookAt(app.id, "letter")}>
              On to the letter
            </a>
          ) : (
            <a className="ch-btn main" href={lookAt(app.id, "papers")}>
              Back to your papers
            </a>
          )}
          <div className="ch-acts">
            {another}
            {checks.length > 0 && (
              <TextButton
                onClick={() => {
                  leave(paper!.id, null);
                  setLeft((count) => count + 1);
                }}
              >
                Show what I left
              </TextButton>
            )}
          </div>
        </>
      ) : (
        <>
          <p>
            {current.loading
              ? "Reading it"
              : current.failed
                ? "Chai could not read it just now, so it says nothing about it."
                : "Chai has nothing to check yet: there is no PDF."}
          </p>
          {!current.loading && !current.failed && another}
        </>
      )}
      {adding && (
        <div className="ch-row" role="status">
          <span className="any">Adding {adding.name}</span>
          <TextButton onClick={stop}>Stop</TextButton>
        </div>
      )}
      {refused && <Trouble short={refused.what}>{refused.help}</Trouble>}
      {!adding && <WithoutPdf all={all} />}
      {chooser.field}
    </Sheet>
  );
  return (
    <>
      <Sill app={app}>
        <a className="ch-btn" href={lookAt(app.id, "papers")}>
          Back to your papers
        </a>
      </Sill>
      <DeskPage
        app={app}
        current={current}
        step={KIND_LABEL[kind]}
        places={places}
        omit={kind}
        found
        card={
          <BuildingCard
            app={app}
            state={ready ? "ready" : "draft"}
            off={["interview", "offer"]}
            busy={busy}
            details={places.phone ? "hide" : undefined}
            onAd={() => app.ready && openedSite(app.id)}
            onPlan={() => setSlip("plan")}
            onStamp={(name) => setSlip(name === "applied" ? "sent" : "end")}
            more={ready && <p>{allHere(papersOf(app, current))}</p>}
          >
            <Stands app={app} />
          </BuildingCard>
        }
        extra={{
          id: "look",
          label: hints.length ? `To look at, ${hints.length}` : "To look at",
          sheet: findings,
        }}
      >
        <Sheet
          title={
            paper
              ? `${KIND_LABEL[kind]}, version ${paper.revision_number}`
              : KIND_LABEL[kind]
          }
          end={
            paper && (
              <TextButton
                onClick={() =>
                  setVersions(
                    all.length > 1
                      ? { is: "list" }
                      : { is: "remove", version: paper },
                  )
                }
              >
                {all.length > 1 ? "Older versions" : "Remove it"}
              </TextButton>
            )
          }
        >
          <div className="stack">
            {kind === "cv" && paper?.complete && paper.editable_cv && (
              <div className="stack s">
                <div className="ch-acts">
                  <Button
                    disabled={app.cv_writing === "running"}
                    busy={reopen.isPending && "Opening"}
                    onClick={() =>
                      reopen.mutate(
                        {
                          document_id: paper.id,
                          expected_version: paper.version,
                        },
                        {
                          onSuccess: () => navigate(lookAt(app.id, "writing")),
                        },
                      )
                    }
                  >
                    {app.cv_writing === "review" ||
                    (app.cv_writing === "failed" &&
                      run?.code === "too_long" &&
                      run.page &&
                      run.sections)
                      ? "Open the draft"
                      : "Edit this CV"}
                  </Button>
                  {paper.can_change_look && paper.look && (
                    <TextButton onClick={() => changeLook(paper)}>
                      Change the look
                    </TextButton>
                  )}
                  <span>This version stays as it is.</span>
                </div>
                {paper.look_blocked && <p>{paper.look_blocked}</p>}
                {reopen.error && (
                  <Trouble short="Could not open a draft.">
                    {reopen.error.message}
                  </Trouble>
                )}
              </div>
            )}
            {paper ? (
              <Shown
                key={paper.id}
                paper={paper}
                kind={kind}
                view={view}
                onView={setView}
              />
            ) : current.loading ? (
              <p role="status">Opening the {word}</p>
            ) : current.known[kind] ? (
              <p>There is no {word} on this desk yet.</p>
            ) : (
              <p>
                Chai could not open the {word}. It is still where it was.{" "}
                <TextButton onClick={current.retry}>Try again</TextButton>
              </p>
            )}
          </div>
        </Sheet>
      </DeskPage>
      {places.phone && places.onStep && hints.length > 0 && (
        <div className="thumb only-phone">
          <Button main onClick={() => places.jump("look")}>
            {plural(hints.length, "thing")} to look at
          </Button>
        </div>
      )}
      <Slip
        open={slip}
        app={app}
        busy={busy}
        onStamp={stamp}
        onOpen={setSlip}
      />
      {asked}
      {changing && (
        <ChangeLook
          paper={changing}
          onClose={(printed) => {
            changeLook(undefined);
            // A lost answer can still leave a new CV waiting for review.
            if (printed || app.cv_writing === "review" || waitingIn(run))
              navigate(lookAt(app.id, "writing"));
          }}
        />
      )}
      {versions && (
        <Versions
          app={app}
          kind={kind}
          all={all}
          start={versions}
          onClose={() => setVersions(null)}
        />
      )}
    </>
  );
}
