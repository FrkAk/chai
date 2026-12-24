import { useState, type FormEvent } from "react";
import { isRefusal } from "../../api/refusal";
import { isConflict } from "../../query/mutation";
import { Button, TextButton } from "../../ui/Button";
import { dropSent, peekDraft, useDraft } from "../../ui/drafts";
import { Check, Field, Textarea } from "../../ui/Field";
import { formatFull, formatNumber } from "../../ui/format";
import { useOffline } from "../../ui/Frame";
import { Trouble } from "../../ui/Trouble";
import { NOTE, noteDraft } from "./data";
import { eventLine } from "./history";
import type { Job } from "./model";
import { useAddNote, useTimeline } from "./opened";
import { actorPhrase, dayText } from "./summary";

/**
 * A note to write down, for the person's own memory. What is typed stays in
 * this browser until it is kept, also when a decision opens the next job.
 */
function NewNote({ job }: { job: Job }) {
  const offline = useOffline();
  const add = useAddNote(job.id);
  const draft = noteDraft(job.id);
  const { value: note, change, reset } = useDraft(draft, NOTE);
  const { body, pinned } = note;
  /** Keep the note. What was typed stays if it was not kept, or came since. */
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!body.trim()) return;
    try {
      await add.mutateAsync({ body: body.trim(), pinned });
      const since = dropSent(draft, note);
      if (!since) return reset();
      const { body: now } = since;
      change({
        body: now.startsWith(body) ? now.slice(body.length).trimStart() : now,
        pinned: since.pinned && !pinned,
      });
    } catch {
      // The field says it, below.
    }
  }
  return (
    <form className="stack s" onSubmit={submit}>
      <Field
        label="A new note"
        error={
          add.isError &&
          (isRefusal(add.error)
            ? "The note was not kept."
            : "Chai did not answer.")
        }
        hint={
          add.isError &&
          (isConflict(add.error)
            ? add.error.message
            : `Your words are still here. Try again${isRefusal(add.error) ? "" : ", the note is kept only once"}.`)
        }
      >
        <Textarea
          rows={2}
          maxLength={30_000}
          value={body}
          onChange={(event) => change({ ...note, body: event.target.value })}
        />
      </Field>
      <div className="ch-row wrap">
        <Check
          checked={pinned}
          onChange={(event) =>
            change({ ...note, pinned: event.target.checked })
          }
        >
          Pin it at the top
        </Check>
        <Button
          type="submit"
          disabled={offline || !body.trim()}
          busy={add.isPending && "Keeping it"}
        >
          Keep the note
        </Button>
      </div>
    </form>
  );
}

/** What was written down about a job and what happened to it. */
export function Past({ job }: { job: Job }) {
  const { data, isError, refetch } = useTimeline(job);
  // A note that was begun is in sight again.
  const [begun] = useState(() => !!peekDraft(noteDraft(job.id), NOTE));
  const items = data?.items ?? [];
  const notes = items.filter((item) => item.note);
  const pinned = notes.filter((item) => item.note?.pinned).length;
  const failed = isError && (
    <Trouble short="This could not be read.">
      <TextButton onClick={() => void refetch()}>Try again</TextButton>
    </Trouble>
  );
  /** One entry: its day, what happened in bold, then the words to it. */
  const entry = (
    { id, created_at }: (typeof items)[number],
    what: string,
    words: unknown,
  ) => (
    <li key={id}>
      <time dateTime={created_at} title={formatFull(created_at)}>
        {dayText(created_at)}
      </time>
      <div>
        <strong>
          <bdi>{what}</bdi>
        </strong>
        {!!words && (
          <>
            <br />
            <bdi className="note">{String(words)}</bdi>
          </>
        )}
      </div>
    </li>
  );
  return (
    <div className="stack s">
      <details open={begun}>
        <summary className="fold">
          {`Notes${
            pinned
              ? `, ${pinned} pinned`
              : notes.length
                ? `, ${formatNumber(notes.length)}`
                : ""
          }`}
        </summary>
        <div className="stack inside">
          {failed}
          {notes.length > 0 && (
            <ol className="ch-past" aria-label="Notes">
              {notes.map((item) =>
                entry(
                  item,
                  `${item.note!.pinned ? "Pinned note" : "Note"} ${actorPhrase(item.actor)}`,
                  item.note!.body,
                ),
              )}
            </ol>
          )}
          <NewNote job={job} />
        </div>
      </details>
      <details>
        <summary className="fold">History</summary>
        <div className="stack inside">
          {failed}
          <ol className="ch-past" aria-label="History">
            {items
              .filter((item) => !item.note)
              .map((item) =>
                entry(
                  item,
                  eventLine(item.event ?? {}, item.actor),
                  (item.event?.payload as { reason?: unknown } | undefined)
                    ?.reason,
                ),
              )}
          </ol>
        </div>
      </details>
    </div>
  );
}
