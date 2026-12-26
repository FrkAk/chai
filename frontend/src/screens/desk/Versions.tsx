// The versions of one paper, in one sheet: all of them, one to look at, what
// changed since one, and taking one out.
import { useState, type ReactNode } from "react";
import { Button, TextButton } from "../../ui/Button";
import { dayName, inert, isoDay, named } from "../../ui/format";
import { Over } from "../../ui/Over";
import { useSlip } from "../../ui/Slip";
import { Trouble, Waiting } from "../../ui/Trouble";
import {
  useDeleteRevision,
  useRevision,
  type Application,
  type Revision,
} from "../applications/data";
import { Refused } from "../applications/Refused";
import { nameOf, refusal } from "../applications/words";
import { PROGRAMS } from "../ai/programs";
import { useUseVersion, useWhatChanged } from "./data";
import { Download } from "./Download";
import { CopyButton } from "../../ui/Paper";
import { Shown } from "./Paper";
import { KIND_LABEL, later, pdfOf, wordOf, type Kind } from "./papers";

export interface VersionsView {
  is: "list" | "look" | "changed" | "remove";
  /** The one it is about, if not all of them. */
  version?: Revision;
}

/**
 * The sheet itself says why something was refused. What is done is said by its
 * promise: the desk may give way to another one before a callback is run.
 */
const shown = () => {};
const dayOf = (version: Revision) =>
  dayName(isoDay(new Date(version.created_at)));

/** Every version, the one in use first, each with what can be done with it. */
function List({
  sent,
  all,
  onView,
}: {
  all: Revision[];
  sent?: string | null;
  onView: (view: VersionsView) => void;
}) {
  return (
    <div className="ch-rows">
      {all.map((version, index) => {
        const number = version.revision_number;
        const by = version.written_by;
        const said = [
          !sent && index === 0 && "In use",
          by && `Put together by ${PROGRAMS[by].name}`,
          !version.complete && "No PDF yet",
        ].filter(Boolean);
        return (
          <div key={version.id}>
            <div className="ch-row">
              <div className="grow">
                <strong>
                  Version {number}, {dayOf(version)}
                  {later(version, sent)}
                </strong>
                <br />
                {said.join(". ") || "Added"}
              </div>
              <Button onClick={() => onView({ is: "look", version })}>
                Look<span className="unseen"> at version {number}</span>
              </Button>
              {index > 0 && (
                <TextButton onClick={() => onView({ is: "changed", version })}>
                  What changed
                  <span className="unseen"> since version {number}</span>
                </TextButton>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** One version, to look at and to save. */
function One({
  sent,
  version,
  kind,
  children,
}: {
  version: Revision;
  sent?: string | null;
  kind: Kind;
  children: ReactNode;
}) {
  const read = useRevision(version.id);
  const paper = read.data;
  const pdf = pdfOf(paper);
  return (
    <>
      {paper ? (
        <Shown paper={paper} kind={kind} sent={sent} />
      ) : read.error ? (
        <Trouble
          title={`Chai could not open version ${version.revision_number}`}
          onRetry={() => void read.refetch()}
          trying={read.isFetching}
        >
          {refusal(read.error)}
        </Trouble>
      ) : (
        <Waiting>Opening it</Waiting>
      )}
      <div className="foot">
        {children}
        {paper?.copy_text && (
          <CopyButton text={paper.copy_text}>Copy as text</CopyButton>
        )}
        {pdf && (
          <Download file={pdf} of={`version ${version.revision_number}`} />
        )}
      </div>
    </>
  );
}

/** The lines that came and went from an older version to the one in use. */
function Changed({ from, to }: { from: Revision; to: Revision }) {
  const read = useWhatChanged(to.id, from.id);
  const data = read.data;
  if (read.error)
    return (
      <Trouble
        title="Chai could not compare them"
        onRetry={() => void read.refetch()}
        trying={read.isFetching}
      >
        {refusal(read.error)}
      </Trouble>
    );
  if (!data) return <Waiting>Comparing them</Waiting>;
  if (!data.text.document || !data.text.other)
    return (
      <p>
        There is no readable text in one of them, so chai cannot compare them.
        Look at both.
      </p>
    );
  /** The lines of one kind, if there are any. */
  const side = (change: string, title: string) => {
    const lines = data.lines.filter((line) => line.change === change);
    return (
      lines.length > 0 && (
        <>
          <strong>{title}</strong>
          <ul className={`desk-changed ${change}`}>
            {lines.map((line, index) => (
              <li key={index}>
                {change === "added" ? (
                  inert(String(line.text))
                ) : (
                  <s>{inert(String(line.text))}</s>
                )}
              </li>
            ))}
          </ul>
        </>
      )
    );
  };
  return (
    <div className="stack">
      {side("added", "Added")}
      {side("removed", "Taken out")}
      {!data.added && !data.removed && <p>Their words are the same.</p>}
    </div>
  );
}

/** The sheet of versions. It starts where the person asked to look. */
export default function Versions({
  app,
  kind,
  all,
  start,
  fixed,
  onClose,
}: {
  app: Application;
  kind: Kind;
  /** It was sent: nothing is taken out or put in use any more. */
  fixed?: boolean;
  /** The first one is in use (`versionsOf`). */
  all: Revision[];
  start: VersionsView;
  onClose: () => void;
}) {
  const [view, onView] = useState(start);
  const remove = useDeleteRevision();
  const use = useUseVersion();
  const { say } = useSlip();
  // One that was just removed is still told about until the sheet closes.
  const version = all.find(({ id }) => id === view.version?.id) ?? view.version;
  const number = version?.revision_number;
  const back = (view.is !== "look" || all.length > 1) && (
    <TextButton onClick={() => onView({ is: "list" })}>
      {start.is === "list" ? "Back to the versions" : "All versions"}
    </TextButton>
  );
  /** Put this one in use again, as a new version. */
  const again = !fixed &&
    version &&
    version.id !== all[0]?.id &&
    version.complete && (
      <Button
        busy={use.isPending && "Saving"}
        onClick={() =>
          void use
            .mutateAsync({ id: version.id, version: version.version })
            .then(() => {
              onClose();
              say({ text: `Version ${number} is in use again.` });
            }, shown)
        }
      >
        Use version {number} again
      </Button>
    );
  const refused = use.error && <Refused error={use.error} what="Not kept." />;
  let title = `${KIND_LABEL[kind]} for ${nameOf(app)}: versions`;
  let inside = <List all={all} onView={onView} sent={app.applied_at} />;
  if (version && view.is === "look") {
    title = `${KIND_LABEL[kind]}, version ${number}${later(version, app.applied_at)}`;
    inside = (
      <One version={version} kind={kind} sent={app.applied_at}>
        {back}
        {!fixed && (
          <TextButton onClick={() => onView({ is: "remove", version })}>
            Remove it
          </TextButton>
        )}
        {again}
      </One>
    );
  } else if (version && all[0] && view.is === "changed") {
    title = `What changed from ${number} to ${all[0].revision_number}${later(all[0], app.applied_at)}`;
    inside = (
      <>
        <Changed from={version} to={all[0]} />
        {refused}
        <div className="foot">
          {back}
          {again}
        </div>
      </>
    );
  } else if (version && view.is === "remove") {
    const others = all
      .filter(({ id }) => id !== version.id)
      .map((other) => String(other.revision_number))
      .reverse();
    title = `Remove version ${number}`;
    inside = (
      <>
        <h2 className="ch-sign">Remove version {number}?</h2>
        <p>
          {version.complete ? "The PDF" : "What was added"} from{" "}
          {dayOf(version)} goes.{" "}
          {others.length
            ? `Version${others.length > 1 ? "s" : ""} ${named(others)} stay${others.length > 1 ? "" : "s"}.`
            : `There is then no ${wordOf(kind)} on this desk.`}
        </p>
        {remove.error && <Refused error={remove.error} what="Not removed." />}
        <div className="foot">
          <TextButton onClick={onClose}>Cancel</TextButton>
          <Button
            busy={remove.isPending && "Removing"}
            onClick={() =>
              void remove
                .mutateAsync({ id: version.id, version: version.version })
                .then(() => {
                  onClose();
                  say({ text: `Removed version ${number}.` });
                }, shown)
            }
          >
            Remove version {number}
          </Button>
        </div>
      </>
    );
  }
  return (
    // Another view is another sheet: the focus starts anew in it.
    <Over
      key={view.is}
      title={title}
      size={
        view.is === "remove" ? "slim" : view.is === "look" ? "wide" : undefined
      }
      onClose={onClose}
    >
      {inside}
      {view.is === "look" && refused}
    </Over>
  );
}
