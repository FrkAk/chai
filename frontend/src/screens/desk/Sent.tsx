import { useState } from "react";
import { focusPage, onceGone } from "../../shell/Main";
import { navigate, href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { today } from "../../ui/days";
import { dayName, inert, isoDay, plural, weekday } from "../../ui/format";
import { plainKey } from "../../ui/keys";
import { Lamp, Mark } from "../../ui/Marks";
import type { MenuItem } from "../../ui/Menu";
import { Sheet } from "../../ui/Sheet";
import { useSlip } from "../../ui/Slip";
import { useTimeline, type Application } from "../applications/data";
import {
  elsewhere,
  interviewWords,
  meetingOf,
  nameOf,
  newest,
  standOf,
  talkDay,
} from "../applications/words";
import type { DeskSlip } from "./Slips";
import { useChange, useOthers } from "./data";
import { by, isBrief } from "./history";
import { BriefPage, type Note, WriteNote, useNotes } from "./Notes";
import { BuildingCard, Sill, Slip, Stands, useDeskKey } from "./parts";
import { MoreOf } from "./MoreOf";
import { withoutStamp } from "./patches";
import { useCurrentDocuments } from "./papers";
import { SentPage } from "./SentPapers";
import { deskOf } from "./where";
import { standing } from "./words";

const STAMP = {
  applied: "Applied",
  interview: "Interview",
  offer: "Offer",
} as const;
type Stage = keyof typeof STAMP;

/** How long "Wait 14 more days" keeps an application quiet. */
const WAIT_DAYS = 14;

/** A day so many days from today. */
function inDays(days: number) {
  const day = new Date();
  day.setDate(day.getDate() + days);
  return isoDay(day);
}

/** No word for a while: ask once more, let it go, or wait. */
function Quiet({ app }: { app: Application }) {
  const { change, busy } = useChange(app);
  return (
    <section className="ch-note">
      <div className="stack">
        <h2 className="ch-sign">
          No word for {plural(app.quiet_days ?? 0, "day")}
        </h2>
        <p>
          You can ask once more, or let this one go. Nothing closes by itself.
        </p>
        <div className="ch-acts">
          <Button main disabled={busy} onClick={() => askedAgain(change, app)}>
            I asked again today
          </Button>
          <Button
            disabled={busy}
            onClick={() =>
              change(
                {
                  stage: "closed",
                  outcome: "no_response",
                  closed_on: today(),
                },
                <>
                  Closed <strong>{nameOf(app)}</strong>. No answer came.
                </>,
              )
            }
          >
            Close as no reply
          </Button>
          <TextButton
            disabled={busy}
            onClick={() => {
              const until = inDays(WAIT_DAYS);
              change(
                { snoozed_until: until },
                <>
                  <strong>{nameOf(app)}</strong> can wait until {dayName(until)}
                  .
                </>,
              );
            }}
          >
            Wait {WAIT_DAYS} more days
          </TextButton>
        </div>
      </div>
    </section>
  );
}

/** Record that the person asked again today. */
const askedAgain = (
  change: ReturnType<typeof useChange>["change"],
  app: Application,
) =>
  change(
    { asked_again_on: today() },
    <>
      Written down: you asked <strong>{nameOf(app)}</strong> again today.
    </>,
  );

/** The interview that comes, or how to go on after the last one. */
function Meeting({
  app,
  onOpen,
  onNote,
}: {
  app: Application;
  onNote: (note?: Note) => void;
  onOpen: (slip: DeskSlip) => void;
}) {
  const next = app.next_interview;
  const meeting = meetingOf(app);
  const last = meeting?.interview;
  // One kept on top for this application, or else the newest.
  const { own } = useNotes(app.id);
  const read = !!useTimeline(app.id).data;
  const pinned = app.pinned_note;
  const note =
    pinned && !isBrief(pinned.body)
      ? {
          ...pinned,
          by: by(pinned.author),
          day: isoDay(new Date(pinned.created_at)),
        }
      : own;
  const near = next && talkDay(next);
  const place = next && elsewhere(next);
  return (
    <section className="ch-note">
      <div className="stack">
        <h2 className="ch-sign">
          {near === "today" || near === "tomorrow"
            ? `It is ${near}${place}`
            : next
              ? `Before ${weekday(next.day)}${place}`
              : last
                ? "How did it go?"
                : "No time yet"}
        </h2>
        {next && (
          <div className="ch-lead">
            {dayName(next.day)}
            {next.time && `, ${next.time}${place}`}
          </div>
        )}
        {!next && (
          <p>
            {last
              ? `The interview was on ${interviewWords(last, undefined, true)}. Stamp their answer when it comes.`
              : "Put the day in when you have agreed on one."}
          </p>
        )}
        {note && (
          <>
            <p className="desk-words">{inert(note.body)}</p>
            <p>
              Note by {note.by}, {dayName(note.day)}
            </p>
          </>
        )}
        {!next && last && (
          <div className="ch-acts">
            <Button onClick={() => onOpen("invited")}>
              They want to talk again
            </Button>
            <Button onClick={() => onOpen("end")}>They said no</Button>
          </div>
        )}
        {!next && !last && (
          <Button main onClick={() => onOpen(meeting ? "time" : "invited")}>
            Put the time in
          </Button>
        )}
        {(note || read) && (
          <Button onClick={() => onNote(note)}>
            {note ? "Change the note" : "Add a note"}
          </Button>
        )}
      </div>
    </section>
  );
}

/** The offer in their words, and what the person says to it. */
function TheirOffer({
  app,
  onOpen,
}: {
  app: Application;
  onOpen: (slip: DeskSlip) => void;
}) {
  const { change, busy } = useChange(app);
  const { say } = useSlip();
  const offer = newest(app, "offer");
  return (
    <section className="ch-note">
      <div className="stack">
        <h2 className="ch-sign">
          {app.answer_by
            ? `Answer by ${dayName(app.answer_by)}`
            : "They made an offer"}
        </h2>
        {offer?.note && <p className="desk-said">{inert(offer.note)}</p>}
        <div className="ch-acts">
          <Button
            main
            disabled={busy}
            onClick={(event) => {
              // A double click can arrive before the save disables the button.
              if (event.detail > 1) return;
              change(
                {
                  stage: "closed",
                  outcome: "accepted",
                  closed_on: today(),
                },
                <>
                  You took the job at <strong>{nameOf(app)}</strong>.
                </>,
              );
            }}
          >
            I accept it
          </Button>
          <Button onClick={() => onOpen("declined")}>I say no</Button>
          <TextButton
            onClick={() => {
              say({
                text: app.answer_by ? (
                  <>
                    <strong>{nameOf(app)}</strong> waits for your answer until{" "}
                    {dayName(app.answer_by)}.
                  </>
                ) : (
                  <>
                    <strong>{nameOf(app)}</strong> waits for your answer.
                  </>
                ),
              });
              navigate(href("street"));
            }}
          >
            Not decided yet
          </TextButton>
        </div>
        <p>Chai only records your answer. You tell them yourself.</p>
      </div>
    </section>
  );
}

/** What is at stake elsewhere while an offer waits. */
function StillOpen({ app }: { app: Application }) {
  const others = useOthers(app) ?? [];
  // First those who wait for an answer or a talk.
  const sent = [
    ...others.filter(({ stage }) => stage === "offer" || stage === "interview"),
    ...others.filter(({ stage }) => stage === "applied"),
  ];
  const ready = others.filter((other) => standOf(other) === "ready");
  if (!sent.length && !ready.length) return null;
  return (
    <Sheet title="What else is still open">
      <div className="ch-rows">
        {sent.map((other) => (
          <div key={other.id}>
            <div className="ch-row">
              <div className="grow">
                <a className="desk-to" href={deskOf(other.id)}>
                  {nameOf(other)}
                </a>
                <br />
                {other.next_interview
                  ? `Interview on ${interviewWords(other.next_interview, undefined, true)}`
                  : standing(other).lead}
              </div>
              <Mark is={other.stage as Stage} />
            </div>
          </div>
        ))}
        {ready.length > 0 && (
          <div>
            <div className="ch-row">
              <div className="grow">
                <a className="desk-to" href={deskOf(ready[0].id)}>
                  {ready.length > 1
                    ? `${ready.length} applications`
                    : nameOf(ready[0])}
                </a>
                <br />
                Finished, not sent yet
              </div>
              <Lamp>Ready</Lamp>
            </div>
          </div>
        )}
      </div>
    </Sheet>
  );
}

/** Sent: waiting, an interview or an offer, each with its next step on top. */
export default function Sent({ app }: { app: Application }) {
  const { change, busy } = useChange(app);
  const [slip, setSlip] = useState<DeskSlip | null>(null);
  const { brief } = useNotes(app.id);
  const stage = app.stage as Stage;
  const talks = stage === "interview";
  useDeskKey((event) => {
    if (plainKey(event) !== "r") return;
    event.preventDefault();
    setSlip("answer");
  });
  /** Stamp what came, or take the stamp it has off again. */
  function stamp(name: Stage | "closed") {
    if (name === "closed") return setSlip("end");
    if (name === stage)
      return change(
        withoutStamp(app),
        <>
          Took the stamp “{STAMP[stage]}” off <strong>{nameOf(app)}</strong>.
        </>,
      );
    if (name === "applied") return setSlip("status");
    setSlip(name === "offer" ? "offered" : "invited");
  }
  const more: MenuItem[] = [
    app.last_reply
      ? { label: "Another answer", run: () => setSlip("other") }
      : { label: "They answered", run: () => setSlip("answer") },
    ...(talks
      ? [{ label: "Another interview", run: () => setSlip("invited") }]
      : []),
    ...(newest(app, "offer")
      ? [{ label: "Change the offer", run: () => setSlip("terms") }]
      : []),
    ...(stage === "applied" &&
    !app.reminder &&
    app.applied_at &&
    isoDay(new Date(app.applied_at)) < today()
      ? [{ label: "I asked again today", run: () => askedAgain(change, app) }]
      : []),
  ];
  const current = useCurrentDocuments(app.id, app.applied_at ?? null);
  // An offer can arrive while a note from the meeting is still being written.
  const [writing, setWriting] = useState<{ note?: Note } | null>(null);
  return (
    <>
      <Sill
        app={app}
        more={<MoreOf app={app} items={more} onOpen={setSlip} />}
      />
      <SentPage
        app={app}
        current={current}
        card={(phone, readNotes) => (
          <BuildingCard
            app={app}
            state={stage}
            details={phone ? "fold" : undefined}
            on={stage}
            off={[]}
            busy={busy}
            onPlan={() => setSlip("plan")}
            onStamp={stamp}
            more={
              talks &&
              newest(app, "interview") && (
                <TextButton onClick={() => setSlip("time")}>
                  Change the time
                </TextButton>
              )
            }
          >
            <Stands app={app} onNext={readNotes} />
          </BuildingCard>
        )}
      >
        {stage === "applied" && app.reminder && <Quiet app={app} />}
        {talks && (
          <Meeting
            app={app}
            onOpen={setSlip}
            onNote={(note) => setWriting({ note })}
          />
        )}
        {stage === "offer" && (
          <>
            <TheirOffer app={app} onOpen={setSlip} />
            <StillOpen app={app} />
          </>
        )}
        {talks && brief && (
          <Sheet
            className="desk-prints"
            title="Interview brief"
            end={
              <TextButton onClick={() => window.print()}>Print it</TextButton>
            }
          >
            <BriefPage app={app} note={brief} />
          </Sheet>
        )}
        {writing && (
          <WriteNote
            app={app}
            note={writing.note}
            onOpen={() => setWriting(writing)}
            onClose={() => {
              // An offer may have removed the button that opened the note.
              onceGone(document.querySelector("dialog[open]"), focusPage);
              setWriting(null);
            }}
          />
        )}
      </SentPage>
      <Slip open={slip} app={app} onOpen={setSlip} />
    </>
  );
}
