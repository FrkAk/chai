import { useContext, useLayoutEffect, useRef, useState } from "react";
import { api, call, type Schema } from "../../api/client";
import { useApiMutation, isConflict } from "../../query/mutation";
import { Button, TextButton } from "../../ui/Button";
import { useDraft } from "../../ui/drafts";
import { Field, Input, Select } from "../../ui/Field";
import { Over } from "../../ui/Over";
import { CopyButton } from "../../ui/Paper";
import { Sheet } from "../../ui/Sheet";
import { TOUCHES, type Application } from "../applications/data";
import { undoOf } from "../applications/list";
import { refusal } from "../applications/words";
import { Checks } from "../jobs/Checks";
import { PROGRAMS } from "../ai/programNames";
import { SavedVersion, useChange } from "./data";
import { MarkedText, Warnings, type Check } from "./MarkedText";
import { chat, textQuestions, unanswered } from "../ai/talk";

/** Choose the destination first. A replacement applies only to the version shown. */
function Keep({
  app,
  message,
  part,
  asked,
  done,
  close,
}: {
  app: Application;
  message: Schema<"ChatMessage">;
  part: number;
  asked?: string | null;
  done: (changed: Application) => void;
  close: () => void;
}) {
  const questions = textQuestions(app);
  const [id, choose] = useState(() => {
    const open = unanswered(app);
    const last = questions.find((q) => q.id === asked);
    return (last ?? (open.length === 1 ? open[0] : undefined))?.id ?? "";
  });
  const [label, setLabel] = useState("");
  const question = questions.find((q) => q.id === id);
  const limit = question?.max_length;
  const over = limit ? message.parts[part].text.length - limit : 0;
  const keep = useApiMutation({
    touches: TOUCHES,
    mutationFn: (replace: boolean) =>
      call(
        api.POST(`${chat}/keep`, {
          params: { path: { application_id: app.id } },
          body: {
            expected_version: app.version,
            message_id: message.id,
            part,
            replace,
            ...(id ? { question_id: id } : { label }),
          },
        }),
      ),
    onSuccess: done,
  });
  const replace = isConflict(keep.error) && keep.error.code === "has_answer";
  const earlier = useRef<HTMLParagraphElement>(null);
  useLayoutEffect(() => {
    if (replace) earlier.current?.focus();
  }, [replace]);
  return (
    <Over title="Keep this answer" onClose={close}>
      <Field label="Which question?">
        <Select
          data-focus
          value={id}
          disabled={keep.isPending}
          onChange={(e) => {
            choose(e.target.value);
            keep.reset();
          }}
        >
          <option value="">A new question</option>
          {questions.map((q) => (
            <option key={q.id} value={q.id}>
              {q.label}
            </option>
          ))}
        </Select>
      </Field>
      {!id && (
        <Field label="Their question">
          <Input
            value={label}
            disabled={keep.isPending}
            maxLength={2000}
            onChange={(e) => setLabel(e.target.value)}
          />
        </Field>
      )}
      {question && <strong className="any">{question.label}</strong>}
      <MarkedText text={message.parts[part].text} draft={message.parts[part]} />
      {over > 0 && <p role="alert">This is {over} characters too long.</p>}
      {keep.error && <p role="alert">{refusal(keep.error)}</p>}
      {replace && (
        <p className="desk-words" ref={earlier} tabIndex={-1}>
          <strong>Earlier answer</strong>
          <br />
          {String(app.answers[id])}
        </p>
      )}
      <div className="foot">
        <TextButton onClick={close}>Cancel</TextButton>
        <Button
          main
          busy={keep.isPending && "Keeping"}
          disabled={
            over > 0 ||
            (id ? !question : !label.trim() || [...label].length > 2000)
          }
          onClick={(e) => {
            if (e.detail < 2) keep.mutate(replace);
          }}
        >
          {replace ? "Replace it" : "Keep it"}
        </Button>
      </div>
    </Over>
  );
}

/** Remind the person what to check, without adding the warning to the form text. */
function CopyAnswer({ text, draft }: { text: string; draft: Check }) {
  const [open, setOpen] = useState(false);
  if (!draft.marks?.length && draft.looked !== false)
    return <CopyButton text={text}>Copy</CopyButton>;
  return (
    <>
      <Button onClick={() => setOpen(true)}>Copy</Button>
      {open && (
        <Over title="Check before copying" onClose={() => setOpen(false)}>
          <Warnings {...draft} />
          <div className="foot">
            <CopyButton text={text}>Copy anyway</CopyButton>
          </div>
        </Over>
      )}
    </>
  );
}

/** One draft stays in the talk until the person puts it with their answers. */
export default function Draft({
  app,
  message,
  part,
  asked,
  kept,
  sent,
  check,
  checkingDisabled,
  onKept,
}: {
  app: Application;
  message: Schema<"ChatMessage">;
  part: number;
  /** The last question of the talk up to this draft. */
  asked?: string | null;
  kept: boolean;
  sent: boolean;
  check: () => void;
  checkingDisabled: boolean;
  onKept: () => void;
}) {
  const draft = message.parts[part];
  const [before, open] = useState<Application>();
  const [undo, setUndo] = useState<() => Promise<unknown>>();
  // A doubt that Look again finds after Keep stays in sight, also on the next visit.
  const lookedAgain = useDraft(`chat-looked-${message.id}-${part}`, false);
  const { send, refuse, busy } = useChange(app);
  const saved = useContext(SavedVersion);
  const limit = app.questions.find(
    (q) => q.id === message.question_id,
  )?.max_length;
  const length = draft.length ?? draft.text.length;
  const writing = message.state === "writing" || draft.checking;
  const reason = draft.look_reason;
  const again = !draft.looked &&
    !sent &&
    [...draft.text].length <= 2000 &&
    message.state === "complete" &&
    draft.complete &&
    !draft.checking && (
      <TextButton
        atComputer
        disabled={checkingDisabled}
        onClick={() => {
          lookedAgain.change(true);
          check();
        }}
      >
        Look again
      </TextButton>
    );
  if (kept && !sent)
    return (
      <>
        <div className="ch-sheet ch-row chat-kept">
          <strong>
            Kept with your answers
            {draft.checking
              ? ". Being checked."
              : !draft.looked
                ? ". Not checked."
                : ""}
          </strong>
          {again}
          {undo && (
            <TextButton
              autoFocus
              disabled={busy}
              onClick={() => void undo().catch(refuse)}
            >
              Undo
            </TextButton>
          )}
        </div>
        {lookedAgain.value && draft.looked && (
          <Warnings marks={draft.marks?.filter((m) => m.reason === "unsaid")} />
        )}
      </>
    );
  return (
    <Sheet
      className="chat-draft"
      title="Draft"
      end={`${length}${limit ? " of " + limit : ""} characters`}
    >
      <MarkedText
        text={draft.text}
        draft={kept ? {} : writing ? { marks: draft.marks } : draft}
      />
      {message.state === "complete" &&
        draft.complete &&
        !draft.checking &&
        draft.looked &&
        draft.checked_by && (
          <Checks by={PROGRAMS[draft.checked_by].name} mixed={false} />
        )}
      {reason && !kept && !draft.looked && !writing && <p>{reason}</p>}
      {limit && length > limit && <p>{length - limit} characters too long.</p>}
      {writing ? (
        <p className="ch-soft">
          {draft.checking
            ? "Being checked"
            : "You can keep it once it’s finished."}
        </p>
      ) : (
        message.state === "complete" &&
        draft.complete &&
        !sent && (
          <div className="ch-acts">
            <Button onClick={() => open(app)}>Keep it</Button>
            <CopyAnswer text={draft.text} draft={draft} />
            {again}
          </div>
        )
      )}
      {before && (
        <Keep
          app={before}
          message={message}
          part={part}
          asked={asked}
          close={() => open(undefined)}
          done={(changed) => {
            saved?.(changed.version);
            onKept();
            // Its doubt stood in this draft. One found later is still to be read.
            if (draft.looked) lookedAgain.drop();
            setUndo(() => () => send(undoOf(before, changed), changed.version));
            open(undefined);
          }}
        />
      )}
    </Sheet>
  );
}
