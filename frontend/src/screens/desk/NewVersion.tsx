import { useLayoutEffect, useState } from "react";
import { isConflict } from "../../query/mutation";
import { onceGone } from "../../shell/Main";
import { navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Fields } from "../../ui/Fields";
import { showsPdf } from "../../ui/files";
import { inert } from "../../ui/format";
import { Over } from "../../ui/Over";
import { Sheet } from "../../ui/Sheet";
import { useSlip } from "../../ui/Slip";
import { Trouble, Waiting } from "../../ui/Trouble";
import {
  useDeleteRevision,
  type useRevision,
  type Application,
  type Patch,
} from "../applications/data";
import { PROGRAMS } from "../ai/programNames";
import { Refused } from "../applications/Refused";
import { languageOf, refusal } from "../applications/words";
import { nowWriting, runKey, STILL_WAITS, type Run } from "./cv";
import { useChange, useUseVersion } from "./data";
import { Download } from "./Download";
import { SmallPage } from "./Paper";
import { pdfOf, type Current } from "./papers";
import { MakeCv } from "./sheets";
import Fresh from "./Fresh";
import { deskOf, lookAt } from "./where";

/** Why a press failed stands below all lines, on a phone far from the button. */
const bringUp = (part: HTMLElement | null) =>
  part?.scrollIntoView({ block: "center" });

interface Version {
  run: Run;
  read: ReturnType<typeof useRevision>;
}

interface Work extends Version {
  app: Application;
  current: Current;
  onChanged: (changed: boolean) => void;
  /** To the CV that still waits, when this one has no PDF. */
  onWaiting?: () => void;
}

/** Both places open the same script and revision. Only the work owns the draft. */
export default function NewVersion(
  props: Work | (Version & { changed: boolean; onChanges?: () => void }),
) {
  if ("app" in props) return <Changes {...props} />;
  const { read, run, changed, onChanges } = props;
  const paper = read.data;
  const pdf = pdfOf(paper);
  const pdfMade = run.document_id !== null;
  return (
    <Sheet
      title={
        changed && pdfMade ? "Still without your changes" : "As it will look"
      }
      end={pdf && showsPdf() && <Download link file={pdf} of="the new CV" />}
    >
      {!pdfMade ? (
        <p>
          There is no PDF of this one.{" "}
          {run.code === "too_long"
            ? "It was longer than two pages."
            : "“Changes” says why."}
        </p>
      ) : pdf ? (
        <SmallPage
          key={pdf.id}
          file={pdf}
          name={`CV, version ${paper!.revision_number}`}
        />
      ) : read.error ? (
        <Trouble
          title="Chai could not open it"
          onRetry={() => void read.refetch()}
          trying={read.isFetching}
        >
          {refusal(read.error)}
        </Trouble>
      ) : (
        <Waiting>Opening it</Waiting>
      )}
      {onChanges && (
        <div className="ch-acts">
          <TextButton onClick={onChanges}>Go to Changes</TextButton>
        </div>
      )}
    </Sheet>
  );
}

/** What the ad wants sent besides the CV. Only the person puts it on a list. */
function ToSend({
  app,
  run,
  saving: [taking, setTaking],
}: {
  app: Application;
  run: Run;
  saving: [string | null, (id: string | null) => void];
}) {
  const { send, put } = useChange(app);
  const [failed, setFailed] = useState<{ id: string; error: unknown }>();
  const items = run.to_send.map(({ quote, kind }, index) => {
    const text = inert(quote).trim();
    return {
      // With the same id a second try finds what the first one has put there.
      id: `${run.id}-${index}`,
      text,
      kind,
      listed:
        kind === "letter"
          ? app.required_documents.includes(kind)
          : app.requirements.some((item) => item.text === text),
    };
  });
  /** Put it on the list, or a letter among the papers they want. */
  async function take({ id, text, kind }: (typeof items)[number]) {
    setTaking(id);
    setFailed(undefined);
    try {
      if (kind === "letter")
        await send({
          required_documents: [
            ...app.required_documents,
            kind,
          ] as Patch["required_documents"],
        });
      else
        await put(
          {
            id,
            text,
            kind,
            blocking: false,
            note: "",
            resolved: false,
          },
          { suggested: true },
        );
    } catch (error) {
      setFailed({ id, error });
    }
    setTaking(null);
  }
  return (
    <section className="stack s">
      <h2 className="ch-lead">They also want you to send or do</h2>
      <p className="ch-soft">
        {PROGRAMS[run.provider].name} read this in the ad. Put on your list what
        you want to remember.
      </p>
      <ul className="desk-lines">
        {items.map((item) => {
          const letter = item.kind === "letter";
          const does = letter ? "Ask me for a letter" : "Put on my list";
          return (
            <li key={item.id} tabIndex={-1} className="ch-row">
              <div className="grow">
                {letter && (
                  <>
                    They want a letter.
                    <br />
                  </>
                )}
                <strong lang={languageOf(app)}>“{item.text}”</strong>
              </div>
              {item.listed ? (
                <span className="ch-soft">On your list</span>
              ) : (
                <TextButton
                  aria-label={`${does}: ${item.text}`}
                  busy={taking === item.id && "Saving"}
                  disabled={taking !== null && taking !== item.id}
                  onClick={({ currentTarget }) => {
                    const row = currentTarget.closest("li")!;
                    onceGone(currentTarget, () => row.focus());
                    void take(item);
                  }}
                >
                  {does}
                </TextButton>
              )}
            </li>
          );
        })}
      </ul>
      {failed &&
        items.some(({ id, listed }) => id === failed.id && !listed) && (
          <Refused error={failed.error} what="Not kept." />
        )}
    </section>
  );
}

/** One that could not be printed has no PDF yet, and is changed in the same way. */
function Changes({ app, run, read, current, onChanged, onWaiting }: Work) {
  const paper = read.data;
  const { cv } = current;
  const { say } = useSlip();
  // The address changes first: read again, this page has nothing left to show.
  const use = useUseVersion({
    mutationKey: runKey(app.id),
    onSuccess: () => {
      navigate(deskOf(app.id));
      say({
        text: `Version ${paper!.revision_number} is your CV for this job now.`,
      });
    },
  });
  const saving = useState<string | null>(null);
  // Wait for the page to find any edits kept by this browser.
  const [dirty, setDirty] = useState(true);
  const taking = saving[0] !== null || dirty;
  const remove = useDeleteRevision({
    proposedOnly: true,
    onSuccess: () => nowWriting(app.id, null),
  });
  const stale =
    paper?.proposed === false ||
    (isConflict(remove.error) && remove.error.code === "not_proposed");
  const pdfMade = run.document_id !== null;
  useLayoutEffect(() => onChanged(dirty), [dirty, onChanged]);
  const [throwing, setThrowing] = useState(false);
  const [asking, setAsking] = useState(false);
  const error = use.error;
  const refused =
    isConflict(error) && error.code === "facts_changed" ? error : null;

  /** Throw it away and go back to the papers. */
  async function away() {
    let notice;
    try {
      notice = await remove.mutateAsync({
        id: paper!.id,
        version: paper!.version,
      });
    } catch {
      return; // The sheet shows why.
    }
    // The desk stays as long as a dialog is open.
    setThrowing(false);
    navigate(lookAt(app.id, "papers"));
    say({ text: "Threw the new version away." + notice });
  }

  const actions = (
    <>
      {pdfMade ? (
        <TextButton
          atComputer
          disabled={!paper || taking}
          onClick={() => setThrowing(true)}
        >
          Throw it away
        </TextButton>
      ) : run.waiting ? (
        <TextButton disabled={taking || !onWaiting} onClick={onWaiting}>
          Look at the CV that waits
        </TextButton>
      ) : (
        <TextButton disabled={taking} onClick={() => setAsking(true)}>
          Start again
        </TextButton>
      )}
      {pdfMade && (
        <Button
          main
          disabled={!paper || taking}
          busy={use.isPending && "Saving"}
          onClick={() => use.mutate({ id: paper!.id, version: paper!.version })}
        >
          Use this CV
        </Button>
      )}
    </>
  );
  return (
    <>
      <Sheet
        title={
          paper
            ? `CV, version ${paper.revision_number}, new`
            : "CV, a new version"
        }
        end={
          cv && cv.id !== paper?.id && `Version ${cv.revision_number} is kept`
        }
      >
        {!pdfMade && (
          <p className="ch-note" role="alert">
            <strong>The CV is longer than two pages.</strong> Take out some
            lines. Chai prints the PDF as soon as it fits.
            {run.waiting && ` ${STILL_WAITS}`}
          </p>
        )}
        {run.ad_changed && (
          <Trouble short="The ad has changed since you started.">
            Look at the new text before you use this one.
          </Trouble>
        )}
        <Fields busy={use.isPending}>
          <Fresh run={run} refusal={refused} onChanged={setDirty} />
          {run.to_send.length > 0 && (
            <ToSend app={app} run={run} saving={saving} />
          )}
        </Fields>
        {error && !refused && (
          <div ref={bringUp}>
            <Refused error={error} what="Not kept." />
          </div>
        )}
        {read.error && !paper && (
          <Trouble
            title="Chai could not open the new CV"
            onRetry={() => void read.refetch()}
            trying={read.isFetching}
          >
            Your draft is still here.
          </Trouble>
        )}
        <div className="foot desk-foot no-phone">{actions}</div>
      </Sheet>
      <div className="thumb only-phone">{actions}</div>
      {throwing && (
        <Over
          title="Throw it away"
          size="slim"
          onClose={() => setThrowing(false)}
        >
          {stale ? (
            <Trouble short="This CV is no longer waiting for review.">
              Check your papers.
            </Trouble>
          ) : (
            <>
              <h2 className="ch-sign">Throw this version away?</h2>
              <p>
                The new PDF goes, and its text.{" "}
                {cv
                  ? `Version ${cv.revision_number} stays your CV for this job.`
                  : "Your profile stays as it is."}{" "}
                This cannot be undone.
              </p>
              {remove.error && (
                <Refused error={remove.error} what="Not removed." />
              )}
            </>
          )}
          <div className="foot">
            <TextButton
              key={stale ? "back" : "keep"}
              autoFocus={stale}
              onClick={() => setThrowing(false)}
            >
              {stale ? "Back" : "Keep it"}
            </TextButton>
            <Button
              disabled={stale || !paper}
              busy={remove.isPending && "Removing"}
              onClick={() => void away()}
            >
              Throw it away
            </Button>
          </div>
        </Over>
      )}
      {asking && <MakeCv app={app} onClose={() => setAsking(false)} />}
    </>
  );
}
