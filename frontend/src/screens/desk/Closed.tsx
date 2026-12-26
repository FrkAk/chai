import { useState } from "react";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { today } from "../../ui/days";
import { dayName, inert, plural } from "../../ui/format";
import { Sheet } from "../../ui/Sheet";
import {
  jobOf,
  type Application,
  type ApplicationRow,
  type Patch,
} from "../applications/data";
import { reopened } from "../applications/list";
import { interviewWords, nameOf, newest } from "../applications/words";
import type { DeskSlip } from "./Slips";
import { useChange, useOthers } from "./data";
import { useNotes } from "./Notes";
import { pdfOf, type StoredFile, useCurrentDocuments } from "./papers";
import { BuildingCard, Sill, Slip, Stands } from "./parts";
import { MoreOf } from "./MoreOf";
import { sheet } from "./sheets";
import { SentPage } from "./SentPapers";
import { deskOf } from "./where";
import { met, standing } from "./words";

const CloseOthers = sheet("Close the others", () => import("./CloseOthers"));
const OtherJob = sheet(
  "Use this CV for another job",
  () => import("./OtherJob"),
);

/** Open it again where it was before. */
function OpenAgain({ app }: { app: Application }) {
  const { change, busy } = useChange(app);
  return (
    <TextButton
      disabled={busy}
      onClick={() =>
        change(
          reopened(app),
          <>
            <strong>{nameOf(app)}</strong> is open again.
          </>,
        )
      }
    >
      Open it again
    </TextButton>
  );
}

/** Another application that still goes on, and the way to it. */
function Alive({ other }: { other: ApplicationRow }) {
  const { brief } = useNotes(other.id);
  const offer = other.stage === "offer";
  return (
    <div className="ch-row">
      <div className="grow">
        <strong>
          {nameOf(other)} {offer ? "made an offer" : "wants to talk"}
        </strong>
        <br />
        {other.next_interview
          ? interviewWords(other.next_interview, undefined, true)
          : offer && other.answer_by
            ? `Answer by ${dayName(other.answer_by)}`
            : jobOf(other).title}
      </div>
      <a className="ch-btn" href={deskOf(other.id)}>
        {brief && !offer ? "Read the brief" : "Open it"}
        <span className="unseen"> for {nameOf(other)}</span>
      </a>
    </div>
  );
}

/** It ended without a job: what they said, and what goes on elsewhere. */
function Ended({ app, cv }: { app: Application; cv: StoredFile | null }) {
  const others = useOthers(app) ?? [];
  const [carrying, setCarrying] = useState<StoredFile | null>(null);
  const waiting = others.filter(({ stage }) => stage === "shortlisted");
  const alive = others.filter(
    ({ stage }) => stage === "interview" || stage === "offer",
  );
  const note = app.closing_note || newest(app, "rejection")?.note;
  const said = app.outcome === "rejected";
  return (
    <>
      <Sheet title={said ? "What they wrote" : "How it ended"}>
        {note ? (
          <p className="desk-said">{inert(note)}</p>
        ) : (
          <p>{said ? "You kept no words of theirs." : standing(app).line}</p>
        )}
        <p>
          {!said && met(app) && "You got as far as the interview. "}
          Everything you made is kept, and you can use it again.
        </p>
        <div className="ch-acts">
          {cv && waiting.length > 0 && (
            <Button onClick={() => setCarrying(cv)}>
              Use this CV for another job
            </Button>
          )}
          <OpenAgain app={app} />
        </div>
      </Sheet>
      {alive.length > 0 && (
        <Sheet title="Still open">
          <div className="ch-rows">
            {alive.map((other) => (
              <div key={other.id}>
                <Alive other={other} />
              </div>
            ))}
          </div>
        </Sheet>
      )}
      {carrying && (
        <OtherJob
          cv={carrying}
          others={waiting}
          onClose={() => setCarrying(null)}
        />
      )}
    </>
  );
}

/** One application that somebody still waits for, and closing it. */
function Waits({ other }: { other: ApplicationRow }) {
  const { change, busy } = useChange(other as Application);
  return (
    <div className="ch-row">
      <div className="grow">
        <a className="desk-to" href={deskOf(other.id)}>
          {nameOf(other)}
        </a>
        <br />
        {other.next_interview
          ? `Interview on ${interviewWords(other.next_interview, undefined, true)}`
          : standing(other).line.replace(/\.$/, "")}
        . Tell them soon
      </div>
      <Button
        disabled={busy}
        onClick={() =>
          change(
            {
              stage: "closed",
              outcome: "not_pursued",
              closed_on: today(),
            },
            <>
              Closed <strong>{nameOf(other)}</strong>.
            </>,
            { stage: other.stage as Patch["stage"] },
            () => {},
          )
        }
      >
        Close<span className="unseen"> {nameOf(other)}</span>
      </Button>
    </div>
  );
}

/** They took this job: the flag stays up, and the others want a word. */
function Taken({ app }: { app: Application }) {
  const others = useOthers(app) ?? [];
  const [closing, setClosing] = useState<true | ApplicationRow[] | null>(null);
  const of = (...stages: string[]) =>
    others.filter(({ stage }) => stages.includes(stage));
  const talking = of("interview", "offer");
  /** Several of one kind in a row, with the way to them. */
  const group = (rows: ApplicationRow[], words: string, stage: string) =>
    rows.length > 0 && (
      <div>
        <div className="ch-row">
          <strong className="grow">
            {plural(rows.length, "application")} {words}
          </strong>
          <a className="ch-btn" href={href("applications", {}, { stage })}>
            Go through them
          </a>
        </div>
      </div>
    );
  return (
    <>
      <Sheet title="You took this job">
        <p className="desk-said">
          Offer accepted{app.closed_on && ` on ${dayName(app.closed_on)}`}. The
          flag stays up.
        </p>
        <div className="ch-acts">
          {others.length > 0 && (
            <Button onClick={() => setClosing(true)}>Close the others</Button>
          )}
          <OpenAgain app={app} />
        </div>
      </Sheet>
      {others.length > 0 && (
        <Sheet title="Still open">
          <div className="ch-rows">
            {talking.map((other) => (
              <div key={other.id}>
                <Waits other={other} />
              </div>
            ))}
            {group(of("applied"), "without an answer", "applied")}
            {group(of("shortlisted"), "not sent yet", "shortlisted")}
          </div>
        </Sheet>
      )}
      {closing && (
        <CloseOthers
          others={others}
          again={closing === true ? undefined : closing}
          onRetry={setClosing}
          onClose={() => setClosing(null)}
        />
      )}
    </>
  );
}

/** Closed, however it ended. What was made and written stays readable. */
export default function Closed({ app }: { app: Application }) {
  const { change, busy } = useChange(app);
  const [slip, setSlip] = useState<DeskSlip | null>(null);
  const current = useCurrentDocuments(app.id, app.applied_at ?? null);
  const taken = app.outcome === "accepted";
  // An answer can still come after a silence.
  const silent = app.outcome === "no_response";
  return (
    <>
      <Sill
        app={app}
        more={
          <MoreOf
            app={app}
            items={[
              { label: "Change how it ended", run: () => setSlip("end") },
              ...(silent && !app.last_reply
                ? [
                    {
                      label: "They answered after all",
                      run: () => setSlip("answer"),
                    },
                  ]
                : app.applied_at
                  ? [{ label: "Another answer", run: () => setSlip("other") }]
                  : []),
            ]}
            onOpen={setSlip}
          />
        }
      />
      <SentPage
        app={app}
        current={current}
        card={(phone) => (
          <BuildingCard
            app={app}
            state={taken ? "accepted" : "closed"}
            details={phone ? "fold" : undefined}
            on={taken ? "offer" : "closed"}
            off={[
              "applied",
              ...(silent ? [] : (["interview", "offer"] as const)),
            ]}
            busy={busy}
            onStamp={(name) => {
              if (name === "interview") setSlip("invited");
              else if (name === "offer") setSlip("offered");
              else if (taken) setSlip("end");
              else
                change(
                  reopened(app),
                  <>
                    <strong>{nameOf(app)}</strong> is open again.
                  </>,
                );
            }}
          >
            <Stands app={app} />
          </BuildingCard>
        )}
      >
        {taken ? (
          <Taken app={app} />
        ) : (
          <Ended app={app} cv={pdfOf(current.cv)} />
        )}
      </SentPage>
      <Slip open={slip} app={app} onOpen={setSlip} />
    </>
  );
}
