import { TextButton } from "../../ui/Button";
import { Sheet } from "../../ui/Sheet";
import { plural } from "../../ui/format";
import type { Application } from "../applications/data";
import { openHints } from "./hints";
import { CopyButton } from "../../ui/Paper";
import { Shown } from "./Paper";
import {
  KIND_LABEL,
  later,
  pdfOf,
  wordOf,
  type Current,
  type Kind,
} from "./papers";
import { focusBeforeRetry } from "./sheets";
import { hintsOf } from "./where";

/** One paper on the desk, with the way to what the check of its text found. */
export default function PaperSheet({
  app,
  kind,
  current,
}: {
  app: Application;
  kind: Kind;
  current: Current;
}) {
  const name = KIND_LABEL[kind];
  const word = wordOf(kind);
  const paper = current[kind];
  // What was read before may be out of date: then nothing is said about it.
  const checks =
    app.stage === "shortlisted" && !current.failed ? paper?.checks : null;
  const count = paper && openHints(paper).length;
  let inside;
  if (paper && (pdfOf(paper) || current.known[kind]))
    inside = (
      <>
        {paper.copy_text && (
          <div className="ch-acts">
            <CopyButton key={paper.id} text={paper.copy_text}>
              Copy as text
            </CopyButton>
          </div>
        )}
        <Shown key={paper.id} paper={paper} kind={kind} sent={app.applied_at} />
      </>
    );
  else if (current.loading) inside = <p role="status">Opening the {word}</p>;
  else if (current.known[kind])
    inside = <p>There is no {word} on this desk yet.</p>;
  else
    inside = (
      <p>
        Chai could not open the {word}. It is still where it was.{" "}
        <TextButton
          onClick={({ currentTarget }) => {
            focusBeforeRetry(currentTarget);
            current.retry();
          }}
        >
          Try again
        </TextButton>
      </p>
    );
  return (
    <Sheet
      title={
        paper
          ? `${name}, version ${paper.revision_number}${later(paper, app.applied_at)}`
          : name
      }
      end={
        checks &&
        (count ? (
          <a className="ch-link" href={hintsOf(app.id, kind)}>
            {plural(count, "thing")} to look at
          </a>
        ) : checks.length ? (
          "Nothing left"
        ) : (
          "Nothing to fix"
        ))
      }
    >
      {inside}
    </Sheet>
  );
}
