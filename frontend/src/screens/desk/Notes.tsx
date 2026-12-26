// What was written down about an application, and what happened to it.
import { useState } from "react";
import type { Schema } from "../../api/client";
import { OldData } from "../../shell/OldData";
import { Button, TextButton } from "../../ui/Button";
import { Over } from "../../ui/Over";
import { Past } from "../../ui/Paper";
import { Sheet } from "../../ui/Sheet";
import { Trouble, Waiting } from "../../ui/Trouble";
import { jobOf, useTimeline, type Application } from "../applications/data";
import { dayName, inert } from "../../ui/format";
import { refusal } from "../applications/words";
import { isBrief, noteOf, past, readBrief, type PastItem } from "./history";
import { sheet } from "./sheets";

/** A note longer than this lies folded in the history. */
const LONG = 280;

export type Note = NonNullable<PastItem["note"]>;

type TimelineItem = Schema<"TimelineItem">;

/** The sheet a note is written in. */
export const WriteNote = sheet("Your note", () => import("./WriteNote"));

/** What prepares an interview, as a page to read and to print. */
export function BriefPage({
  app,
  note,
}: {
  app: Application;
  note: { body: string; by: string; day: string };
}) {
  const { title, parts } = readBrief(inert(note.body), jobOf(app).company);
  return (
    <article className="stack l desk-brief">
      <h2 className="any">{title}</h2>
      <p className="ch-soft">
        Written by {note.by} on {dayName(note.day)}
        {note.by === "you"
          ? "."
          : " from the ad and your CV. Check it before you rely on it."}
      </p>
      {parts.map(({ heading, lines, items }, index) => (
        <div key={index}>
          {heading && <h3>{heading}</h3>}
          {lines.map((line, at) => (
            <p key={at}>{line}</p>
          ))}
          {items.length > 0 && (
            <ul>
              {items.map((item, at) => (
                <li key={at}>{item}</li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </article>
  );
}

/** The newest brief of an application, and the newest note of the person. */
export function useNotes(id: string) {
  const items = (useTimeline(id).data?.items ?? []) as TimelineItem[];
  const notes = items.flatMap((item) => noteOf(item) ?? []);
  return {
    brief: notes.find(({ body }) => isBrief(body)),
    own: notes.find(({ body, by }) => by === "you" && !isBrief(body)),
  };
}

/** The notes and the history, newest first. */
export function NotesSheet({
  app,
  onReturn,
}: {
  app: Application;
  /** Undo can be pressed while another tab is open. */
  onReturn: () => void;
}) {
  const read = useTimeline(app.id);
  const [every, setEvery] = useState(false);
  const [open, setOpen] = useState<{ note?: Note } | null>(null);
  const [brief, setBrief] = useState<Note | null>(null);
  const items = past((read.data?.items ?? []) as TimelineItem[], app);
  const shown = every ? items : items.filter(({ main }) => main);

  /** The words of a note, folded when there are many. */
  function noted(note: Note) {
    const words = inert(note.body);
    return (
      <>
        {isBrief(note.body) ? (
          <TextButton onClick={() => setBrief(note)}>Read the brief</TextButton>
        ) : words.length > LONG ? (
          <details className="desk-long">
            <summary>
              <span>{words.slice(0, LONG).trimEnd()}…</span> <u>Read it all</u>
            </summary>
            <span className="desk-words">{words}</span>
          </details>
        ) : (
          <span className="desk-words">{words}</span>
        )}
        <br />
        <TextButton onClick={() => setOpen({ note })}>
          Change<span className="unseen"> the note</span>
        </TextButton>
      </>
    );
  }

  return (
    <Sheet title="Notes and history">
      {app.stage === "shortlisted" && <OldData reads={[read]} />}
      <div>
        <Button onClick={() => setOpen({})}>Add a note</Button>
      </div>
      {open && (
        <WriteNote
          app={app}
          note={open.note}
          onOpen={() => {
            onReturn();
            setOpen(open);
          }}
          onClose={() => setOpen(null)}
        />
      )}
      {read.error && !read.data ? (
        <Trouble
          title="Chai could not read the history"
          onRetry={() => void read.refetch()}
          trying={read.isFetching}
        >
          {refusal(read.error)}
        </Trouble>
      ) : read.data ? (
        <Past
          items={shown.map((item) => ({
            id: item.id,
            when: dayName(item.day),
            what: item.what,
            more: item.note ? noted(item.note) : item.more && inert(item.more),
          }))}
        />
      ) : (
        <Waiting>Reading the history</Waiting>
      )}
      {items.some(({ main }) => !main) && (
        <TextButton onClick={() => setEvery(!every)}>
          {every ? "Show less" : "Show every change"}
        </TextButton>
      )}
      {brief && (
        <Over title="Interview brief" onClose={() => setBrief(null)}>
          <BriefPage app={app} note={brief} />
        </Over>
      )}
    </Sheet>
  );
}
