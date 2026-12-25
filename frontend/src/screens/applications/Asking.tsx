// What every slip about an application is made of.
import { useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { invalidate } from "../../query/query";
import { Both } from "../../ui/Both";
import { Button, TextButton } from "../../ui/Button";
import { readDay, today } from "../../ui/days";
import {
  DRAFT_STAYS,
  differing,
  dropDraft,
  forgetDraft,
  keepDraft,
  readDraft,
} from "../../ui/drafts";
import { Day, Field, Textarea } from "../../ui/Field";
import { Fields } from "../../ui/Fields";
import { capital, nearDay } from "../../ui/format";
import { useLeaving } from "../../ui/Leaving";
import { Over } from "../../ui/Over";
import { useSlip } from "../../ui/Slip";
import {
  ChangedApplication,
  Moved,
  readApplication,
  TOUCHES,
  type Application,
  type ApplicationRow,
} from "./data";
import type { Patch } from "./list";
import { Refused } from "./Refused";
import "./slips.css";

export type SlipName =
  // The stamps, and what an answer said.
  | "sent"
  | "end"
  | "declined"
  | "refused"
  | "answer"
  | "invited"
  | "offered"
  | "other"
  // Putting such an answer right.
  | "time"
  | "terms"
  // What is rarely needed.
  | "plan"
  | "papers"
  | "status"
  | "delete";

export interface SlipProps {
  /** A row of the list has no answers in it. */
  app: ApplicationRow & Partial<Pick<Application, "replies" | "closing_note">>;
  /** Which slip this is. */
  name: SlipName;
  onClose: () => void;
  /**
   * Change it and say `text`. It fails when it is refused: also when it is no
   * longer at `version`, which is the one from when the slip opened unless it
   * is given.
   */
  change: (patch: Patch, text: ReactNode, version?: number) => Promise<unknown>;
  /** Ask something else in place of this, or this again. */
  onOpen: (slip: SlipName) => void;
}

/** What each field is called and how its value reads, to compare two of them. */
type Shown<T> = {
  [Key in keyof T]: [what: string, words: (value: T[Key]) => string];
};

/**
 * What is typed into a slip. It stays a draft in this browser until it is
 * kept or thrown away. `start` is what is stored when the slip opens; `shown`
 * is for what can be changed in two windows.
 */
export function useTyped<T extends object>(
  key: string,
  start: T,
  onOpen: () => void,
  shown?: Shown<T>,
) {
  const none = { was: start, typed: start };
  const [{ was, typed }, setValue] = useState(() => {
    const kept = readDraft(key, none);
    const value = { was: { ...start }, typed: { ...start } };
    // What was not typed is as it is stored now.
    if (kept)
      for (const field of differing(kept.typed, kept.was)) {
        value.was[field] = kept.was[field];
        value.typed[field] = kept.typed[field];
      }
    return value;
  });
  // What others stored, while the person decides, and once that is done. The
  // draft keeps what it started from: undecided, the next try asks again.
  const [clash, setClash] = useState<T | null>(null);
  const seen = useRef<T>(null);
  const mine = differing(typed, was);
  /** What was typed here and is not in `there`. */
  const missing = (there: T) =>
    differing(typed, there).filter((field) => mine.includes(field));
  /** Take what is typed and keep it, or forget a draft that says nothing. */
  function change(next: typeof none) {
    setValue(next);
    if (differing(next.typed, next.was).length) keepDraft(key, next);
    else dropDraft(key);
  }
  return {
    typed,
    set: (next: Partial<T>) => change({ was, typed: { ...typed, ...next } }),
    /** The person chose to start from the record shown now, with or without the old words. */
    restart: (typed = start) => change({ was: start, typed }),
    changed: mine.length > 0,
    /** Where it is kept. */
    draft: key,
    /** It is saved. */
    forget: () => forgetDraft(key),
    /** It is thrown away. */
    drop: () => dropDraft(key),
    /** Open it again with what was thrown away. */
    again: () => {
      keepDraft(key, { was, typed });
      onOpen();
    },
    /**
     * Put what was typed on top of what is stored by now. When others changed
     * the same meanwhile, the answer is false and the person decides first.
     */
    async keep<Stored>(
      read: () => Promise<{ there: T; stored: Stored }>,
      write: (
        next: T,
        stored: Stored,
        changed: (keyof T)[],
      ) => Promise<unknown>,
    ) {
      setClash(null);
      if (!mine.length) return;
      const { there, stored } = await read();
      // After an answer that was lost it is there already.
      const left = missing(there);
      const known = seen.current ?? was;
      if (differing(there, known).some((field) => left.includes(field))) {
        setClash(there);
        void invalidate(TOUCHES);
        return false;
      }
      const next = { ...there };
      for (const field of left) next[field] = typed[field];
      if (left.length) await write(next, stored, left);
    },
    /** The question which of the two to keep; `submit` keeps the own one. */
    both(submit: () => void) {
      if (!clash) return null;
      const left = missing(clash);
      return (
        <Both
          what={left.length === 1 ? shown![left[0]][0] : "This application"}
          clashes={left.map((field) => {
            const [what, words] = shown![field];
            return {
              what,
              mine: words(typed[field]) || "Nothing",
              theirs: words(clash[field]) || "Nothing",
            };
          })}
          onMine={() => {
            seen.current = clash;
            submit();
          }}
          onTheirs={() => {
            change({ was: clash, typed: clash });
            setClash(null);
          }}
          onClose={() => setClash(null)}
        />
      );
    },
  };
}

/** What is typed about something new: a stamp, or an answer. */
export const useNew = <T extends object>(
  { app, name, onOpen }: SlipProps,
  start: T,
) => useTyped(`${name}-${app.id}`, start, () => onOpen(name));

/** Put right what is written down about an application; `of` reads it there. */
export function useRecorded<T extends object>(
  { app, name, change, onOpen }: SlipProps,
  key: string,
  of: (app: SlipProps["app"]) => T,
  shown: Shown<T>,
) {
  const typing = useTyped(key, of(app), () => onOpen(name), shown);
  return {
    ...typing,
    keep: (
      patch: (next: T, changed: (keyof T)[]) => Patch,
      text: (changed: (keyof T)[]) => ReactNode,
    ) =>
      typing.keep(
        async () => {
          const stored = await readApplication(app.id);
          const there = of(stored);
          // A lost answer may have left exactly this outcome. Any other
          // change needs a fresh decision before setting the stage.
          if (name === "end" && stored.version !== app.version) {
            void invalidate(TOUCHES);
            if (differing(there, typing.typed).length)
              throw new ChangedApplication();
          }
          return { there, stored: name === "end" ? app : stored };
        },
        (next, { version }, changed) =>
          change(patch(next, changed), text(changed), version),
      ),
  };
}

/** What a form has typed so far, however it is kept in the end. */
export type Typed<T extends object = object> = Omit<
  ReturnType<typeof useTyped<T>>,
  "keep" | "restart"
>;

/**
 * The ways out of a form: `leave` keeps what was typed as a draft, `cancel`
 * throws it away, with one way back.
 */
export function useWaysOut(
  typed: Pick<Typed, "draft" | "changed" | "drop" | "again"> | undefined,
  onClose: () => void,
) {
  const { say } = useSlip();
  function cancel() {
    typed?.drop();
    onClose();
    if (typed?.changed)
      say({
        text: "Threw away what you typed.",
        actions: [{ label: "Undo", undo: true, run: typed.again }],
      });
  }
  const leaving = useLeaving(
    typed?.draft ?? "",
    () => {
      onClose();
      if (typed?.changed) say({ text: DRAFT_STAYS });
    },
    cancel,
  );
  return { ...leaving, cancel };
}

/** A slip that asks something. Enter does what its main button does. */
export function Asking({
  title,
  action,
  left,
  disabled,
  onSubmit,
  onClose,
  typed,
  children,
}: {
  title: string;
  /** What the main button does: "Stamp it". */
  action: string;
  /** Beside it, in place of Cancel. */
  left?: ReactNode;
  disabled?: boolean;
  /** Then the slip closes, unless the answer is false. A refusal stays in it. */
  onSubmit: () => Promise<unknown>;
  onClose: () => void;
  /** What is typed into it: a draft until it is kept, or thrown away. */
  typed?: Omit<Typed, "typed" | "set">;
  children: ReactNode;
}) {
  const { leave, cancel, noRoom } = useWaysOut(typed, onClose);
  const moved = useContext(Moved);
  const form = useRef<HTMLFormElement>(null);
  const back = useRef<HTMLButtonElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const stale = error instanceof ChangedApplication;
  /** Keep it, once: a second press on the way sends nothing. */
  function submit() {
    if (busy || disabled || stale) return;
    const at = document.activeElement as HTMLElement | null;
    setBusy(true);
    setError(null);
    onSubmit()
      .then((kept) => {
        if (kept === false) return;
        typed?.forget();
        onClose();
      }, setError)
      .finally(() => {
        flushSync(() => setBusy(false));
        (back.current ?? at)?.focus();
      });
  }
  useEffect(() => {
    form.current!.querySelector<HTMLElement>("input:checked, .ch-in")?.focus();
  }, []);
  return (
    <Over title={title} size="slim" onClose={() => busy || leave()}>
      <form
        ref={form}
        className="asks"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        {moved && !busy && !error && <p role="status">{moved}</p>}
        <Fields busy={busy}>{children}</Fields>
        {noRoom}
        {!!error && <Refused error={error} what="That did not work." />}
        <div className="foot">
          {stale ? (
            <TextButton ref={back} key="back" autoFocus onClick={leave}>
              Back
            </TextButton>
          ) : (
            (left ?? (
              <TextButton disabled={busy} onClick={cancel}>
                Cancel
              </TextButton>
            ))
          )}
          <Button
            main={!stale}
            type="submit"
            busy={busy && (action === "Keep it" ? "Keeping it" : "Saving")}
            disabled={disabled || stale}
          >
            {action}
          </Button>
        </div>
      </form>
      {typed?.both(submit)}
    </Over>
  );
}

/** A day by itself, what was typed for one, or that there is none. */
export const dayAlone = (day: string) =>
  readDay(day) ? capital(nearDay(day)) : day || "No day";

/** A past day. A day to come is refused where it stands. */
export function PastDay({
  label,
  day,
  onDay,
}: {
  label: string;
  day: string;
  onDay: (day: string) => void;
}) {
  const ahead = !!readDay(day) && day > today();
  return (
    <Field group label={label} error={ahead && "This day is still to come."}>
      <Day label={label} value={day} onChange={onDay} />
    </Field>
  );
}

/** Whether a day can be kept as one that has been. */
export const hasBeen = (day: string) => !!readDay(day) && day <= today();

/** A few lines of the person's own. */
export function Note({
  label,
  hint,
  placeholder,
  value,
  onChange,
}: {
  label: string;
  hint?: string;
  placeholder?: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <Field label={label} hint={hint}>
      <Textarea
        rows={2}
        maxLength={2000}
        placeholder={placeholder}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </Field>
  );
}
