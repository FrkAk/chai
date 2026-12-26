import { ApiError, type Schema } from "../../api/client";
import { Field, Textarea } from "../../ui/Field";
import { useSlip } from "../../ui/Slip";
import { readTimeline, type Application } from "../applications/data";
import { useNote } from "./data";
import { noteOf } from "./history";
import type { Note } from "./Notes";
import { Typing } from "./Typing";

/** The most a note may say. */
const NOTE_MAX = 30_000;

/** Write a note, or change `note`, as it was when this opened. */
export default function WriteNote({
  app,
  note,
  onOpen,
  onClose,
}: {
  app: Application;
  note?: Pick<Note, "id" | "version" | "body">;
  onOpen: () => void;
  onClose: () => void;
}) {
  const draft = `note-${note?.id ?? `new-${app.id}`}`;
  const save = useNote(app, draft);
  const { say } = useSlip();
  /** The note as it is now, unless it is a new one. */
  async function read() {
    if (!note) return { words: "", stored: undefined };
    const items = (await readTimeline(app.id))
      .items as Schema<"TimelineItem">[];
    const stored = items
      .flatMap((item) => noteOf(item) ?? [])
      .find(({ id }) => id === note.id);
    if (!stored)
      throw new ApiError(
        {
          message:
            "This note was deleted somewhere else. Copy your words into a new one to keep them.",
        },
        404,
      );
    return { words: stored.body, stored };
  }
  return (
    <Typing
      title={note ? "Change the note" : "Add a note"}
      what="This note"
      draftKey={draft}
      start={note?.body ?? ""}
      refuses={(words) => !words.trim()}
      read={read}
      write={(body, stored) =>
        save
          .mutateAsync({ note: stored, body })
          .then(() => say({ text: "Kept the note." }))
      }
      onOpen={onOpen}
      onClose={onClose}
    >
      {(words, type) => (
        <Field
          label="Your note"
          hint="Connected agents and scripts with access can read this note. A harness may send it to its AI provider."
        >
          <Textarea
            rows={8}
            maxLength={NOTE_MAX}
            value={words}
            onChange={(event) => type(event.target.value)}
          />
        </Field>
      )}
    </Typing>
  );
}
