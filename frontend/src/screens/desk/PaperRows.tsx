// The papers of an application that is not finished: what is here, what is
// missing, and the ways a paper gets onto the desk.
import { useState, type DragEvent } from "react";
import { Button, TextButton } from "../../ui/Button";
import { dayName, isoDay, plural } from "../../ui/format";
import { Menu, type MenuItem } from "../../ui/Menu";
import { useSlip } from "../../ui/Slip";
import { Trouble } from "../../ui/Trouble";
import type { Application } from "../applications/data";
import { nameOf } from "../applications/words";
import { ByChai } from "./ByChai";
import { cutOff, useRun } from "./cv";
import { useAdding, useChange } from "./data";
import { fileSize } from "../../ui/files";
import { PDF_RULE } from "./files";
import { openHints } from "./hints";
import {
  KIND_LABEL,
  downloadFile,
  pdfOf,
  wordOf,
  type Current,
  type Kind,
} from "./papers";
import { Versions } from "./sheets";
import { lookAt } from "./where";
import { versionsOf } from "./queue";
import type { VersionsView } from "./Versions";
import { LetterHelp } from "./LetterHelp";
import { WithoutPdf } from "./WithoutPdf";
import { useChooser } from "../../ui/Field";

/** One paper: its state in a line, and what can be done with it. */
export function PaperRow({
  app,
  kind,
  current,
  onWrite,
}: {
  app: Application;
  kind: Kind;
  current: Current;
  /** Let chai put a CV together. */
  onWrite?: () => void;
}) {
  const name = KIND_LABEL[kind];
  const word = wordOf(kind);
  const paper = current[kind];
  const all = versionsOf(current.revisions, kind);
  const wanted = (app.required_documents as Kind[]).includes(kind);
  const { adding, refused, add, stop } = useAdding(app, kind, all[0] ?? null);
  const { change, busy } = useChange(app);
  const { say } = useSlip();
  const chooser = useChooser(add, {
    label: `Your ${word} as a PDF`,
    accept: ".pdf,.tex,.ltx",
    several: true,
  });
  const [over, setOver] = useState(false);
  const [versions, setVersions] = useState<VersionsView | null>(null);
  const pdf = pdfOf(paper);
  const { data: run } = useRun(app.id, kind === "cv");
  /** What chai did about it last. A paper that came later has settled a cut. */
  function byChai() {
    if (kind !== "cv") return null;
    if (!run || !cutOff(run) || run.waiting) return app.cv_writing;
    return paper && paper.created_at > run.started_at ? null : "interrupted";
  }
  const writing = byChai();

  /** The browser opens a file that nobody takes: always say no to that. */
  function onDrag(event: DragEvent) {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    setOver(event.type === "dragover");
  }
  /** Want this paper, or do without it. */
  const want = (wants: boolean) =>
    change(
      {
        required_documents: wants
          ? [...(app.required_documents as Kind[]), kind]
          : (app.required_documents as Kind[]).filter((one) => one !== kind),
      },
      <>
        <strong>{nameOf(app)}</strong>{" "}
        {wants ? `wants a ${word}.` : `does not want a ${word}.`}
      </>,
    );
  const decide = (
    <TextButton
      aria-label={`They ${wanted ? "do not want" : "do want"} one: a ${word}`}
      disabled={busy}
      onClick={() => want(!wanted)}
    >
      They {wanted ? "do not want" : "do want"} one
    </TextButton>
  );

  /** What stands under its name. */
  function said() {
    if (adding) return `${adding.name}, ${fileSize(adding.size)}`;
    if (!current.known[kind])
      return current.loading ? "Opening it" : "Chai could not open it just now";
    if (!paper && !wanted)
      return kind === "letter"
        ? "Optional, unless they ask for one"
        : "They do not want one";
    if (!paper) return "Not here yet";
    const version = `Version ${paper.revision_number}, ${dayName(isoDay(new Date(paper.created_at)))}.`;
    if (!paper.complete) return `${version} Its PDF is not here yet`;
    if (current.failed || !paper.checks) return version;
    const count = openHints(paper).length;
    if (count) return `${version} ${plural(count, "thing")} to look at`;
    return `${version} Checked, ${paper.checks.length ? "nothing left to look at" : "nothing to fix"}`;
  }

  /** The rest of what can be done with a paper that is here. */
  function rest(): MenuItem[] {
    return [
      ...(onWrite
        ? [{ label: "Let chai put a new one together", run: onWrite }]
        : []),
      { label: "Add another PDF", hint: PDF_RULE, run: chooser.open },
      ...(pdf
        ? [
            {
              label: "Download",
              run: () =>
                void downloadFile(pdf).catch(() =>
                  say({
                    text: `The ${word} could not be saved. It is still in chai. Try again.`,
                    stays: "refused",
                  }),
                ),
            },
          ]
        : []),
      ...(all.length > 1
        ? [
            {
              label: "Older versions",
              hint: `${all.length - 1} before this one`,
              run: () => setVersions({ is: "list" }),
            },
          ]
        : []),
      ...(wanted
        ? [{ label: "They do not want one", run: () => want(false) }]
        : []),
      {
        label: `Remove version ${all[0]?.revision_number}`,
        last: true,
        atComputer: true,
        run: () => setVersions({ is: "remove", version: all[0] }),
      },
    ];
  }

  /** The buttons beside it. */
  function acts() {
    if (adding) return <TextButton onClick={stop}>Stop</TextButton>;
    if (!current.known[kind])
      return (
        !current.loading && <Button onClick={current.retry}>Try again</Button>
      );
    if (!paper && !wanted && kind === "cv") return decide;
    // What is optional has no button like the one of a paper that is missing.
    const Press = paper || wanted ? Button : TextButton;
    const addPdf = (
      <Press onClick={chooser.open}>
        Add a PDF<span className="unseen"> as your {word}</span>
      </Press>
    );
    if (!paper)
      return (
        <>
          {onWrite && !writing && (
            <Button main onClick={onWrite}>
              Let chai put it together
            </Button>
          )}
          {addPdf}
          {decide}
        </>
      );
    return (
      <>
        {pdf || paper.text ? (
          <a className="ch-btn" href={lookAt(app.id, kind)}>
            Look<span className="unseen"> at your {word}</span>
          </a>
        ) : (
          addPdf
        )}
        <Menu name={`More for your ${word}`} items={rest()}>
          <span className="no-phone">More</span>
          <span className="only-phone">More for your {word}</span>
        </Menu>
      </>
    );
  }

  return (
    <div
      className="desk-row"
      role="group"
      aria-label={name}
      onDragOver={onDrag}
      onDragLeave={onDrag}
      onDrop={(event) => {
        onDrag(event);
        add([...event.dataTransfer.files]);
      }}
    >
      {over ? (
        <div className="ch-drop over">
          <strong>{name}: let go to add this file</strong>
          <span>{PDF_RULE}</span>
        </div>
      ) : (
        <div className="ch-row wrap">
          <div className="grow">
            <strong className="desk-paper">{name}</strong>
            <br />
            {said()}
          </div>
          <div className="ch-acts">{acts()}</div>
        </div>
      )}
      {kind === "letter" && current.known.letter && !paper && !adding && (
        <LetterHelp />
      )}
      {adding && <p role="status">Adding the file.</p>}
      <ByChai app={app} writing={writing} />
      {refused && <Trouble short={refused.what}>{refused.help}</Trouble>}
      {!adding && <WithoutPdf all={all} />}
      {chooser.field}
      {versions && (
        <Versions
          app={app}
          kind={kind}
          all={all}
          start={versions}
          onClose={() => setVersions(null)}
        />
      )}
    </div>
  );
}
