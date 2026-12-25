// The slips of the four stamps, and of an answer that is none of them.
import { useState, type ComponentProps, type ReactNode } from "react";
import { Button } from "../../ui/Button";
import { Choice } from "../../ui/Choice";
import { readDay, today } from "../../ui/days";
import { keepDraft, peekDraft } from "../../ui/drafts";
import { Day, Field, Input } from "../../ui/Field";
import { Over } from "../../ui/Over";
import {
  Asking,
  dayAlone,
  hasBeen,
  Note,
  PastDay,
  useNew,
  useRecorded,
  useTyped,
  type SlipProps,
  type Typed,
} from "./Asking";
import type { Close } from "./changes";
import { canAnswer, canEnd, sentOn } from "./list";
import {
  elsewhere,
  ENDS,
  meetingOf,
  nameOf,
  newest,
  placeOf,
  readTime,
} from "./words";

/** "Stamp: Applied", for what was sent on a site or by post. */
export function Sent(props: SlipProps) {
  const { app, change, onClose } = props;
  const { typed, set, ...typing } = useNew(props, {
    day: today(),
  });
  const { day } = typed;
  return (
    <Asking
      title="Stamp: Applied"
      action="Stamp it"
      typed={typing}
      disabled={!hasBeen(day)}
      onSubmit={() =>
        change(
          sentOn(day!),
          <>
            Stamped “Applied” on <strong>{nameOf(app)}</strong>.
          </>,
        )
      }
      onClose={onClose}
    >
      <h2 className="ch-sign">When did you send it?</h2>
      <PastDay label="Sent on" day={day} onDay={(day) => set({ day })} />
    </Asking>
  );
}

/** Which answer came: each has a slip of its own. */
export function WhichAnswer({ app, onOpen, onClose }: SlipProps) {
  return (
    <Over title={nameOf(app)} size="slim" onClose={onClose}>
      <h2 className="ch-sign">What did they write?</h2>
      <div className="stack s">
        <Button onClick={() => onOpen("invited")}>They want to talk</Button>
        <Button onClick={() => onOpen("offered")}>They made an offer</Button>
        <Button onClick={() => onOpen("refused")}>They said no</Button>
        <Button onClick={() => onOpen("other")}>Something else</Button>
      </div>
    </Over>
  );
}

/** How applications ended, as it is typed. */
interface Ending {
  outcome: Close["outcome"];
  day: string;
  note: string;
}

/** What is asked when applications end: one of them, or several. */
function HowItEnded({
  apps,
  typed: { typed, set, ...typing },
  action,
  onSubmit,
  onClose,
}: {
  apps: SlipProps["app"][];
  typed: Typed<Ending>;
  action: string;
  onSubmit: (how: Close) => Promise<unknown>;
  onClose: () => void;
}) {
  const { outcome, day, note } = typed;
  const can = canEnd(apps);
  const sent = can.no_response;
  return (
    <Asking
      title="Stamp: Closed"
      action={action}
      typed={typing}
      disabled={!hasBeen(day)}
      onSubmit={() => onSubmit(endOf(typed))}
      onClose={onClose}
    >
      <h2 className="ch-sign">
        {apps.length > 1
          ? `How did these ${apps.length} end?`
          : "How did it end?"}
      </h2>
      <Choice
        label="How did it end?"
        options={[
          { value: "rejected", label: ENDS.rejected },
          {
            value: "no_response",
            label: ENDS.no_response,
            hint: sent ? "You waited long enough" : "Only after you sent it",
            disabled: !sent,
          },
          {
            value: "not_pursued",
            label: ENDS.not_pursued,
            hint: "You changed your mind, or never sent it",
          },
          {
            value: "accepted",
            label: ENDS.accepted,
            hint: "Only after an offer",
            disabled: !can.accepted,
          },
        ]}
        value={outcome!}
        onChange={(outcome) => set({ outcome })}
      />
      <PastDay label="When?" day={day} onDay={(day) => set({ day })} />
      <Note
        label={outcome === "rejected" ? "What they wrote" : "Your reason"}
        hint="You do not have to."
        value={note}
        onChange={(note) => set({ note })}
      />
    </Asking>
  );
}

/** How it ended, as it is sent. */
const endOf = ({ outcome, day, note }: Ending): Close => ({
  outcome,
  closed_on: day!,
  closing_note: note.trim() || null,
});

/** An end that is still to be written down. */
const noEnd = (apps: SlipProps["app"][], start?: Close["outcome"]): Ending => ({
  outcome: start ?? (canEnd(apps).no_response ? "rejected" : "not_pursued"),
  day: today(),
  note: "",
});

/** Several applications end with the same words. */
export function EndTogether({
  apps,
  close,
  onOpen,
  onClose,
}: {
  apps: SlipProps["app"][];
  close: (how: Close) => Promise<string[]>;
  onOpen: () => void;
  onClose: () => void;
}) {
  /** The rows left can change order, or be one with its own separate draft. */
  const pending = (ids: string[]) => `end-pending-${ids.sort().join()}`;
  const start = noEnd(apps);
  const [key] = useState(() => {
    const ids = apps.map(({ id }) => id);
    const original = `end-${ids.join()}`;
    const left = pending(ids);
    return peekDraft(left, { was: start, typed: start }) ? left : original;
  });
  const typed = useTyped(key, start, onOpen);
  return (
    <HowItEnded
      apps={apps}
      typed={typed}
      action={apps.length > 1 ? "Close them" : "Close it"}
      onSubmit={async (how) => {
        const left = await close(how);
        if (!left.length) return;
        const next = pending(left);
        if (next === key) {
          // Close the sheet for a fresh decision, keeping its draft.
          onClose();
          return false;
        }
        // Only the rows still picked need the words on the next sheet.
        const remaining = new Set(left);
        keepDraft(next, {
          was: noEnd(apps.filter(({ id }) => remaining.has(id))),
          typed: typed.typed,
        });
      }}
      onClose={onClose}
    />
  );
}

/** One application ends. A no from a company that has it is also an answer. */
export function End({
  start,
  ...props
}: SlipProps & { start?: Close["outcome"] }) {
  const { app, change, onClose } = props;
  const typed = useNew(props, noEnd([app], start));
  const who = <strong>{nameOf(app)}</strong>;
  return (
    <HowItEnded
      apps={[app]}
      typed={typed}
      action="Close it"
      onSubmit={({ closed_on, closing_note, outcome }) =>
        change(
          canAnswer(app) && outcome === "rejected"
            ? {
                reply: {
                  kind: "rejection",
                  date: closed_on,
                  note: closing_note,
                  remove: false,
                },
              }
            : { stage: "closed", outcome, closed_on, closing_note },
          outcome === "accepted" ? (
            <>You took the job at {who}.</>
          ) : (
            <>Closed {who}.</>
          ),
        )
      }
      onClose={onClose}
    />
  );
}

/** How a closed application ended is put right. */
export function OtherEnd(props: SlipProps) {
  const { app, onClose } = props;
  const typed = useRecorded<Ending>(
    props,
    `ended-${app.id}`,
    ({ outcome, closed_on, closing_note }) => ({
      outcome: outcome as Close["outcome"],
      day: closed_on ?? "",
      note: closing_note ?? "",
    }),
    {
      outcome: ["How it ended", (outcome) => ENDS[outcome!]],
      day: ["The day it ended", dayAlone],
      note: ["The reason", (note) => note],
    },
  );
  return (
    <HowItEnded
      apps={[app]}
      typed={typed}
      action="Keep it"
      onSubmit={() =>
        typed.keep(
          (next) => ({ stage: "closed", ...endOf(next) }),
          () => (
            <>
              Changed how <strong>{nameOf(app)}</strong> ended.
            </>
          ),
        )
      }
      onClose={onClose}
    />
  );
}

/** The day and the time of an interview, as they are typed, and where. */
interface Meeting {
  day: string;
  time: string;
  timezone: string;
}
const NO_MEETING: Meeting = {
  day: "",
  time: "",
  timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
};

/** What is typed about an interview: whether it can be kept, and its fields. */
function meeting(typed: Meeting, onChange: (typed: Meeting) => void) {
  const { timezone } = typed;
  const day = readDay(typed.day);
  const time = readTime(typed.time);
  const wrong =
    time === null
      ? "Chai cannot read this time. Write it like 14:30."
      : time && day === ""
        ? "This time has no day yet."
        : null;
  const place = elsewhere({ day: day ?? "", timezone });
  return {
    /** Whether it can be kept as it stands. */
    clear: !wrong && day !== null,
    interview: day
      ? {
          day,
          ...(time && { time, timezone }),
        }
      : null,
    fields: (
      <Field
        group
        label="When is the interview?"
        error={wrong}
        hint={
          place
            ? `The day and the time are those${place}.`
            : "Leave it empty if you do not know yet."
        }
      >
        <div className="when">
          <Day
            label="Day of the interview"
            value={typed.day}
            onChange={(day) => onChange({ ...typed, day })}
          />
          <Input
            className="time"
            aria-label="Time"
            placeholder="14:30"
            autoComplete="off"
            value={typed.time}
            onChange={(event) =>
              onChange({ ...typed, time: event.target.value })
            }
          />
        </div>
      </Field>
    ),
  };
}

/** "Stamp: Interview": they want to talk. */
export function Invited(props: SlipProps) {
  const { app, change, onClose } = props;
  const { typed, set, ...typing } = useNew(props, {
    day: today(),
    talk: NO_MEETING,
    note: "",
  });
  const { day, talk, note } = typed;
  const { interview, clear, fields } = meeting(talk, (talk) => set({ talk }));
  return (
    <Asking
      title="Stamp: Interview"
      action="Stamp it"
      typed={typing}
      disabled={!hasBeen(day) || !clear}
      onSubmit={() =>
        change(
          {
            reply: {
              kind: "interview",
              date: day!,
              note: note.trim() || null,
              interview,
              remove: false,
            },
          },
          <>
            <strong>{nameOf(app)}</strong> wants to talk.
          </>,
        )
      }
      onClose={onClose}
    >
      <h2 className="ch-sign">They want to talk</h2>
      <PastDay
        label="When did they write?"
        day={day}
        onDay={(day) => set({ day })}
      />
      {fields}
      <Note
        label="Note"
        placeholder="Who will you talk to?"
        value={note}
        onChange={(note) => set({ note })}
      />
    </Asking>
  );
}

/** Another day or time for the interview that is shown. */
export function OtherTime(props: SlipProps) {
  const { app, onClose } = props;
  // The one that was shown when this opened: another one may come meanwhile.
  const [{ id }] = useState(() => meetingOf(app)!);
  const { typed, set, keep, ...typing } = useRecorded(
    props,
    `time-${id}`,
    ({ replies = [] }) => {
      const talk = replies.find((reply) => reply.id === id)?.interview;
      return {
        talk: talk
          ? {
              day: talk.day,
              time: talk.time ?? "",
              timezone: talk.timezone ?? NO_MEETING.timezone,
            }
          : NO_MEETING,
      };
    },
    {
      talk: [
        "The interview",
        ({ day, time, timezone }) =>
          dayAlone(day) + (time && `, ${time} in ${placeOf(timezone)}`),
      ],
    },
  );
  const { interview, clear, fields } = meeting(typed.talk, (talk) =>
    set({ talk }),
  );
  return (
    <Asking
      title="Change the time"
      action="Keep it"
      typed={typing}
      disabled={!clear}
      onSubmit={() =>
        keep(
          () => ({ reply: { id, interview, remove: false } }),
          () => (
            <>
              Changed the interview time for <strong>{nameOf(app)}</strong>.
            </>
          ),
        )
      }
      onClose={onClose}
    >
      {fields}
    </Asking>
  );
}

/** What an offer says, as it is typed. */
interface Terms {
  day: string;
  until: string;
  note: string;
}
/** The terms as they are sent. */
const offerOf = ({ day, until, note }: Terms) => ({
  date: day!,
  answer_by: until || null,
  note: note.trim() || null,
  remove: false,
});

/** The slip of an offer: one that came, or other terms of it. */
function Offer({
  title,
  action,
  typed: { typed, set, ...typing },
  onSubmit,
  onClose,
  children,
}: Pick<ComponentProps<typeof Asking>, "title" | "action" | "onSubmit"> & {
  typed: Typed<Terms>;
  onClose: () => void;
  children?: ReactNode;
}) {
  const { day, until, note } = typed;
  return (
    <Asking
      title={title}
      action={action}
      typed={typing}
      disabled={!hasBeen(day) || readDay(until) === null}
      onSubmit={onSubmit}
      onClose={onClose}
    >
      {children}
      <PastDay
        label="When did it come?"
        day={day}
        onDay={(day) => set({ day })}
      />
      <Field group label="Answer by">
        <Day
          label="Answer by"
          value={until}
          onChange={(until) => set({ until })}
        />
      </Field>
      <Note
        label="What they offer"
        placeholder="Pay, start date, anything you want to remember"
        value={note}
        onChange={(note) => set({ note })}
      />
    </Asking>
  );
}

/** "Stamp: Offer". */
export function Offered(props: SlipProps) {
  const { app, change, onClose } = props;
  const typed = useNew<Terms>(props, { day: today(), until: "", note: "" });
  return (
    <Offer
      title="Stamp: Offer"
      action="Stamp it"
      typed={typed}
      onSubmit={() =>
        change(
          { reply: { kind: "offer", ...offerOf(typed.typed) } },
          <>
            <strong>{nameOf(app)}</strong> made an offer.
          </>,
        )
      }
      onClose={onClose}
    >
      <h2 className="ch-sign">They made an offer</h2>
    </Offer>
  );
}

/** Other terms of the offer that came. */
export function OtherTerms(props: SlipProps) {
  const { app, onClose } = props;
  // The one that was shown when this opened: another one may come meanwhile.
  const [{ id }] = useState(() => newest(app, "offer")!);
  const typed = useRecorded<Terms>(
    props,
    `terms-${id}`,
    ({ replies = [] }) => {
      const offer = replies.find((reply) => reply.id === id);
      return {
        day: offer?.date ?? "",
        until: offer?.answer_by ?? "",
        note: offer?.note ?? "",
      };
    },
    {
      day: ["The day it came", dayAlone],
      until: ["The day to answer by", dayAlone],
      note: ["What they offer", (note) => note],
    },
  );
  return (
    <Offer
      title="Change the offer"
      action="Keep it"
      typed={typed}
      onSubmit={() =>
        typed.keep(
          (next) => ({ reply: { id, ...offerOf(next) } }),
          () => (
            <>
              Changed the offer from <strong>{nameOf(app)}</strong>.
            </>
          ),
        )
      }
      onClose={onClose}
    />
  );
}

/** An answer that is no yes, no no and no invitation. */
export function OtherAnswer(props: SlipProps) {
  const { app, change, onClose } = props;
  const { typed, set, ...typing } = useNew(props, {
    day: today(),
    note: "",
  });
  const { day, note } = typed;
  return (
    <Asking
      title={app.last_reply ? "Another answer" : "Something else"}
      action="Keep it"
      typed={typing}
      disabled={!hasBeen(day) || !note.trim()}
      onSubmit={() =>
        change(
          {
            reply: {
              kind: "other",
              date: day!,
              note: note.trim(),
              remove: false,
            },
          },
          <>
            Kept what <strong>{nameOf(app)}</strong> wrote.
          </>,
        )
      }
      onClose={onClose}
    >
      <h2 className="ch-sign">What did they write?</h2>
      <p>
        For anything that is not a yes, a no or an invitation. The status stays
        as it is.
      </p>
      <PastDay label="When?" day={day} onDay={(day) => set({ day })} />
      <Note
        label="In a few words"
        value={note}
        onChange={(note) => set({ note })}
      />
    </Asking>
  );
}
