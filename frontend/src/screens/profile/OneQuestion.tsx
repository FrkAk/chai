// One question about Profile: the answer in the person's own words, then the
// line at its place. Also what was typed for a question that is not asked now.
import { useLayoutEffect, useRef, type FormEvent, type ReactNode } from "react";
import { href, navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Field, Textarea } from "../../ui/Field";
import { Sheet } from "../../ui/Sheet";
import { isModKey } from "../../ui/keys";
import type { Entry } from "./data";
import type { Dates } from "./model";
import { periodOf } from "./display";
import { usePress } from "./press";
import type { Answer, Question } from "./questions";
import type { CvRecord } from "./records";

/** What the person typed for a question. It stays until it is kept or dropped. */
export interface Typed {
  /** As it was asked then. chai may not ask it any more. */
  question: Question;
  said: string;
  /** The entry where the line is to stand, as chosen or read. */
  at: string;
  line: string;
  /** The line as it came from the answer. Another one is the person's own. */
  made: string;
  /** Whether the line is being read, and not the question. */
  reading: boolean;
}

/** An answer on its way, with what stood on the screen. */
export interface Sent {
  question: Question;
  typed: Typed;
  records: CvRecord[];
  answer: Omit<Answer, "question">;
  text?: string;
}

export const unanswered = (question: Question): Typed => ({
  question,
  said: "",
  at: "",
  line: "",
  made: "",
  reading: false,
});

const nameOf = ({ title, organization }: Entry) =>
  [title, organization].filter(Boolean).join(", ");
const lineOf = (records: CvRecord[], id: string | null) =>
  records.flatMap(({ lines }) => lines).find((line) => line.id === id);

/** What every view of a question gets. */
interface Page {
  question: Question;
  typed: Typed;
  records: CvRecord[];
  count: string;
  /** Leave it for another time, with what is typed. */
  onLater: () => void;
}

/** Reading goes on at this heading, also without a pointer. */
function useHeading(shown?: boolean) {
  const heading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    if (document.activeElement === document.body)
      heading.current?.focus({ preventScroll: true });
  }, [shown]);
  return heading;
}

/** Words that were typed for a question which chai does not ask any more. */
export function Gone({
  question,
  typed: { said, line },
  records,
  count,
  onLater,
  onDrop,
}: Page & { onDrop: () => void }) {
  const heading = useHeading();
  const press = usePress(question.id);
  const now = lineOf(records, question.highlight_id);
  return (
    <Sheet className="cv-ask" title={count} end={<Stop />}>
      <h2 ref={heading} tabIndex={-1} className="cv-fact any">
        Chai is not asking this now
      </h2>
      <p>
        Your profile has changed since you typed this, or the question is
        answered. If it still belongs in your profile, copy it there with Edit.
      </p>
      {now && <p className="any">The line says now: “{now.text}”</p>}
      {said && (
        <Field label="Your answer">
          <Textarea rows={4} readOnly value={said} />
        </Field>
      )}
      {line && line !== said && (
        <Field label="Your line">
          <Textarea rows={4} readOnly value={line} />
        </Field>
      )}
      <div className="ch-acts">
        <Button main onClick={press(onLater)}>
          Keep it here and go on
        </Button>
        <Button onClick={press(onDrop)}>Throw it away</Button>
      </div>
    </Sheet>
  );
}

/** What the person says no to. */
const noWords = ({ highlight_id }: Question) =>
  highlight_id ? "No, leave the line as it is" : "No, there is nothing more";

/** One question: first the answer, then the line that it becomes. */
export function One({
  question,
  typed,
  records,
  count,
  busy,
  trouble,
  onType,
  onSend,
  onLater,
}: Page & {
  busy: boolean;
  /** Why the last answer was not kept. */
  trouble: ReactNode;
  onType: (now: Partial<Typed>) => void;
  onSend: (sent: Sent) => void;
}) {
  const { career_id, career_version, highlight_id, highlight_version } =
    question;
  const { said, line } = typed;
  const record = records.find(({ entry }) => entry.id === career_id);
  const old = lineOf(records, highlight_id);
  // A line is read again when its place is another one, or its old words are gone.
  const reading =
    typed.reading &&
    record?.entry.id === typed.at &&
    old?.career_id === (highlight_id ? typed.at : undefined);
  const words = said.trim().split(/\s+/).join(" ");
  const made = old?.text
    ? `${old.text.replace(/[.\s]+$/, "")}. ${words}`
    : words;
  const heading = useHeading(reading);
  const press = usePress(
    [question.id, reading, career_version, highlight_version]
      .concat(record?.entry.version ?? 0, old?.version ?? 0)
      .join(),
  );
  const send = (answer: Sent["answer"], text?: string) =>
    onSend({ question, typed, records, answer, text });
  /** Say that there is no line. It is meant for the question as it stands here. */
  const without = (said: "no" | "dont_know") =>
    press(() =>
      send({
        said,
        career_id,
        career_version,
        highlight_id,
        highlight_version,
      }),
    );

  /** Read the line. One that the person wrote stays, whatever the answer is now. */
  function goOn() {
    if (!words || !record) return;
    const own = line.trim() && line !== typed.made;
    onType({
      at: record.entry.id,
      reading: true,
      ...(!own && { line: made, made }),
    });
  }

  /** Send a form once, by its button or with Ctrl and Enter. */
  const form = (run: () => void) => ({
    className: "stack",
    onSubmit: (event: FormEvent) => {
      event.preventDefault();
      if (!busy) press(run)();
    },
    onKeyDown: (event: React.KeyboardEvent<HTMLFormElement>) => {
      if (event.key !== "Enter" || !isModKey(event.nativeEvent)) return;
      event.preventDefault();
      event.currentTarget.requestSubmit();
    },
  });

  if (reading && record) {
    const { entry } = record;
    return (
      <Sheet className="cv-ask" title={count} end={<Stop />}>
        <p>This line goes here in your profile:</p>
        <div>
          <h2 ref={heading} tabIndex={-1} className="ch-sign any">
            {nameOf(entry)}
          </h2>
          {periodOf(entry.dates as Partial<Dates> | null)}
        </div>
        {old && <p className="any">In place of: “{old.text}”</p>}
        <form
          key="line"
          {...form(() =>
            send(
              {
                said: "line",
                career_id: entry.id,
                career_version: entry.version,
                highlight_id,
                highlight_version: old?.version,
              },
              line.trim(),
            ),
          )}
        >
          <Field
            label="The line"
            hint="Change it until you would say it like this in an interview."
          >
            <Textarea
              autoFocus
              rows={4}
              maxLength={5000}
              readOnly={busy}
              value={line}
              onChange={(event) => onType({ line: event.target.value })}
            />
          </Field>
          {made !== typed.made && (
            <p>
              {old ? "Your answer or the old line" : "Your answer"} has changed
              since you wrote this line.{" "}
              <TextButton onClick={() => onType({ line: made, made })}>
                Make the line again
              </TextButton>
            </p>
          )}

          <div className="ch-acts">
            <Button
              main
              type="submit"
              disabled={!line.trim()}
              busy={busy && "Keeping it"}
            >
              It is true, keep it
            </Button>
            <TextButton onClick={() => onType({ reading: false })}>
              Back to the question
            </TextButton>
          </div>
          {trouble}
        </form>
      </Sheet>
    );
  }

  return (
    <Sheet className="cv-ask" title={count} end={<Stop />}>
      <p className="any">{old?.text ?? (record && nameOf(record.entry))}</p>
      <p className="any ch-soft">{question.because}</p>
      <h2 ref={heading} tabIndex={-1} className="cv-fact any">
        {question.question}
      </h2>
      <form {...form(goOn)}>
        <Field
          label="In your own words"
          hint="You see the line before it is kept."
        >
          <Textarea
            rows={4}
            maxLength={2000}
            readOnly={busy}
            value={said}
            onChange={(event) => onType({ said: event.target.value })}
          />
        </Field>
        <div className="ch-acts">
          <Button main type="submit" disabled={!said.trim() || !record}>
            Go on
          </Button>
          <Button aria-disabled={busy} onClick={without("dont_know")}>
            I don’t know
          </Button>
          <Button aria-disabled={busy} onClick={without("no")}>
            {noWords(question)}
          </Button>
        </div>
        {trouble}
        <div>
          <TextButton onClick={press(onLater)}>Ask me later</TextButton>
        </div>
      </form>
    </Sheet>
  );
}

/** Leave the questions. What was typed stays a draft. */
function Stop() {
  return (
    <TextButton onClick={() => navigate(href("profile"))}>
      Stop for now
    </TextButton>
  );
}
