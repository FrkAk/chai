import { useState, type ReactNode } from "react";
import { TextButton } from "../../ui/Button";
import { Fold } from "../../ui/Fold";
import { Sheet } from "../../ui/Sheet";
import type { Application } from "../applications/data";
import { DeskPage, usePlaces } from "./DeskPage";
import { AskedThen, Answers } from "./Answers";
import { Download } from "./Download";
import {
  KIND_LABEL,
  hereAtSending,
  later,
  pdfOf,
  type Current,
  wordOf,
  type Kind,
} from "./papers";
import { versionsOf } from "./queue";
import { Versions } from "./sheets";

/** The work after sending or closing an application, with the history beside it. */
export function SentPage({
  app,
  card,
  children,
  current,
}: {
  app: Application;
  card: (phone: boolean, readNotes: () => void) => ReactNode;
  children: ReactNode;
  current: Current;
}) {
  const places = usePlaces("notes");
  return (
    <DeskPage
      app={app}
      card={card(places.phone, () => places.jump("notes"))}
      current={current}
      step="Now"
      places={places}
    >
      <div className="stack l">
        {children}
        <SentPapers app={app} current={current} />
      </div>
    </DeskPage>
  );
}

/** The current papers have their own tabs. Older versions can still be read. */
function SentPapers({ app, current }: { app: Application; current: Current }) {
  const [look, setLook] = useState<Kind | null>(null);
  const papers = (["cv", "letter"] as const).flatMap((kind) => {
    const paper = current[kind];
    return paper ? [{ kind, paper }] : [];
  });
  const done = app.requirements.filter(({ resolved }) => resolved).length;
  return (
    <Sheet title={app.applied_at ? "What you sent" : "What you made"}>
      {papers.map(({ kind, paper }) => {
        const pdf = pdfOf(paper);
        const versions = versionsOf(current.revisions, kind);
        const got = hereAtSending(paper, app.applied_at);
        return (
          <div key={kind} className="ch-row wrap desk-row">
            <div className="grow">
              <strong className="desk-paper">{KIND_LABEL[kind]}</strong>
              <br />
              {pdf?.name ?? "Its PDF is not here"}
              {got === true && ", the one here when you marked it as sent"}
              {got === null &&
                ", chai cannot tell whether it was here when you sent it"}
              {later(paper, app.applied_at)}
            </div>
            <div className="ch-acts">
              {versions.length > 1 && (
                <TextButton onClick={() => setLook(kind)}>
                  {versions[0].id === paper.id
                    ? "Older versions"
                    : "Other versions"}
                  <span className="unseen"> of the {wordOf(kind)}</span>
                </TextButton>
              )}
              {pdf && <Download link file={pdf} of={`the ${wordOf(kind)}`} />}
            </div>
          </div>
        );
      })}
      {current.loading ? (
        <p role="status">Opening your papers</p>
      ) : current.failed ? (
        <p>
          Chai could not open your papers. They are still where they were.{" "}
          <TextButton onClick={current.retry}>Try again</TextButton>
        </p>
      ) : (
        !papers.length && <p>There are no papers in chai for this one.</p>
      )}
      {(app.requirements.length > 0 || app.questions.length > 0) && (
        <div>
          {app.requirements.length > 0 && (
            <Fold
              title={`What they asked for, ${done} of ${app.requirements.length} done`}
            >
              <AskedThen app={app} />
            </Fold>
          )}
          {app.questions.length > 0 && (
            <Fold title="Your answers on their form">
              <Answers app={app} sent />
            </Fold>
          )}
        </div>
      )}
      {look && (
        <Versions
          app={app}
          kind={look}
          fixed
          all={versionsOf(current.revisions, look)}
          start={{ is: "list" }}
          onClose={() => setLook(null)}
        />
      )}
    </Sheet>
  );
}
