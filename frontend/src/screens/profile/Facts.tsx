// "Is this true?": the facts that nobody checked yet, one at a time.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Schema } from "../../api/client";
import { newKey } from "../../api/key";
import { isRefusal } from "../../api/refusal";
import { Main, focusPage } from "../../shell/Main";
import { href, navigate, useRoute } from "../../shell/router";
import { isConflict, useApiMutation } from "../../query/mutation";
import { Button, TextButton } from "../../ui/Button";
import { TRY_AGAIN } from "../../ui/computer";
import { useDraft } from "../../ui/drafts";
import { Field, Textarea } from "../../ui/Field";
import { Over } from "../../ui/Over";
import { Sheet } from "../../ui/Sheet";
import { useSlip } from "../../ui/Slip";
import { Trouble, Waiting } from "../../ui/Trouble";
import { formatNumber, plural } from "../../ui/format";
import { isModKey } from "../../ui/keys";
import { cached, writes, type Highlight } from "./data";
import {
  isHighlight,
  reviewOf,
  safePosition,
  sendReview,
  undoReview,
  verifying,
  type FactChange,
  type ReviewItem,
} from "./model";
import type { Failure } from "../ai/programs";
import { EditEntry } from "./Editing";
import { questionsOf, type Question } from "./check";
import { draftOf } from "./entry";
import { usePress } from "./press";
import { useQuestions } from "./questions";
import { useCv, type CvRecord } from "./records";
import { failure } from "./failure";
import { keepEntry } from "./save";
import { DeleteEntry, Failed } from "./sheets";
import { staysOut } from "./StaysOut";
import { OldLines } from "./OldLines";
import "./profile.css";

/** Send answers, and say below the fact what did not work. */
function useAnswers() {
  const { say } = useSlip();
  const [trouble, setTrouble] = useState<Failure | null>(null);
  const mutation = useApiMutation({
    touches: ["career", "documents"],
    mutationFn: (write: () => Promise<unknown>) => write(),
  });
  /** Run one answer; true once it is kept and the profile was read again. */
  async function answer(write: () => Promise<unknown>) {
    if (mutation.isPending) return false;
    setTrouble(null);
    try {
      await mutation.mutateAsync(write);
      return true;
    } catch (error) {
      const cause = ((error as Error).cause ?? error) as { status?: number };
      setTrouble(
        cause.status === 409
          ? {
              what: "This was changed in another window.",
              help: "Here is how it reads now. Read it again before you answer.",
            }
          : (error as Error).cause
            ? {
                what: isRefusal(cause)
                  ? "This was not kept."
                  : "Chai could not confirm your answer.",
                help: (error as Error).message,
              }
            : failure(error as Error),
      );
      return false;
    }
  }
  const back = useApiMutation({
    touches: ["career", "documents"],
    mutationFn: (write: () => Promise<unknown>) => write(),
  });
  /** Say `text`, with a way back. The page may be left when that fails. */
  function told(text: string, write: () => Promise<unknown>) {
    const run = () =>
      void back.mutateAsync(write).catch((error) =>
        say({
          text: isConflict(error)
            ? "This was not taken back. It was changed in another window meanwhile."
            : isRefusal(error)
              ? `This was not taken back. ${(error as Error).message}`
              : "Chai could not confirm that this was taken back.",
          actions: [{ label: "Try again", run }],
          stays: "refused",
        }),
      );
    say({ text, actions: [{ label: "Undo", undo: true, run }] });
  }
  return {
    answer,
    told,
    /** Answer with one review of many facts. */
    review: (items: ReviewItem[]) =>
      answer(() => sendReview(items, writes.review)),
    busy: mutation.isPending,
    trouble,
  };
}

/** The page: what is left of the profile, or of the one entry in its address. */
export default function Facts() {
  const { cv, failed, trying, retry } = useCv();
  const again = { onRetry: retry, trying };
  return (
    <Main>
      <div className="ch-sheet window">
        <div className="in">
          <h1 className="ch-sign-page">Is this true?</h1>
          {cv ? (
            <Checking records={cv.records}>
              {failed && (
                <Trouble
                  title="Chai could not read your facts again"
                  {...again}
                >
                  This is how they were before. What you typed is still here.
                </Trouble>
              )}
            </Checking>
          ) : failed ? (
            <Trouble page title="Chai could not read your facts" {...again}>
              {TRY_AGAIN}
            </Trouble>
          ) : (
            <Waiting>Reading your facts</Waiting>
          )}
        </div>
      </div>
    </Main>
  );
}

function Checking({
  records,
  children,
}: {
  records: CvRecord[];
  /** What has to be said above the facts. */
  children: ReactNode;
}) {
  const wanted = useRoute().query.get("entry");
  const only = records.find(({ entry }) => entry.id === wanted);
  const [later, setLater] = useState<string[]>([]);
  const left = questionsOf(only ? [only] : records, later);
  // How many there were; another window may add some.
  const [most, setMost] = useState(left.length);
  const total = Math.max(most, left.length);
  if (total > most) setMost(total);
  const [all, setAll] = useState(false);
  const answers = useAnswers();
  const { say } = useSlip();
  const done = total - left.length;
  const [question] = left;
  // The first fact takes a press at once. Later presses may belong to older words.
  const press = usePress(
    question &&
      `${question.fact.id} ${question.fact.version} ${question.record.entry.version}`,
    false,
  );

  if (!question) return <Done total={total} only={only} records={records} />;
  return (
    <>
      <ol className="ch-steps">
        <li className="done">{formatNumber(done)} checked</li>
        <li className="now" aria-current="step">
          Now: {done + 1} of {total}
        </li>
        <li>{formatNumber(left.length - 1)} to go</li>
      </ol>
      {children}
      <One
        key={question.fact.id}
        question={question}
        next={done > 0 || later.length > 0}
        count={`Fact ${done + 1} of ${total}`}
        answers={answers}
        press={press}
        onLater={
          left.length > 1
            ? () =>
                setLater([
                  ...later.filter((id) => id !== question.fact.id),
                  question.fact.id,
                ])
            : undefined
        }
      />
      {left.length > 1 && (
        <div className="ch-row wrap cv-ask">
          <span className="grow">
            Have you just read all of them somewhere else?
          </span>
          <TextButton onClick={() => setAll(true)}>
            Say yes to all {left.length} at once
          </TextButton>
        </div>
      )}
      {all && (
        <All
          questions={left}
          onClose={() => setAll(false)}
          onYes={async (items) => {
            if (await answers.review(items))
              say({ text: `Checked ${plural(items.length, "fact")}.` });
            setAll(false);
          }}
        />
      )}
    </>
  );
}

/** Nothing is left to check, here or at all. */
function Done({
  total,
  only,
  records,
}: {
  total: number;
  only?: CvRecord;
  records: CvRecord[];
}) {
  const more = records.flatMap(({ checks }) => checks).length;
  const questions = useQuestions().data ?? [];
  const ask = !more && questions.length > 0;
  // The buttons went with the last fact.
  useLayoutEffect(() => {
    if (total) focusPage();
  }, [total]);
  return (
    <div className="stack">
      <p className="ch-lead">
        {only
          ? `You have checked everything about ${only.entry.title}.`
          : records.length
            ? "You have checked every fact."
            : "There are no facts to check yet."}
      </p>
      {records.length > 0 && (
        <p>Chai and your agents may now use them in CVs and letters.</p>
      )}
      {ask && <p>Chai asks for what may be missing in your profile.</p>}
      <div className="ch-acts">
        {more > 0 && (
          <a className="ch-btn main" href={href("facts")}>
            Check {plural(more, "more fact")}
          </a>
        )}
        {ask && (
          <a className="ch-btn main" href={href("questions")}>
            Go on to {plural(questions.length, "question")}
          </a>
        )}
        <a
          className={more || ask ? "ch-link" : "ch-btn main"}
          href={href("profile")}
        >
          Back to Profile
        </a>
      </div>
    </div>
  );
}

/** One fact and what can be said about it. */
function One({
  question,
  next,
  count,
  answers,
  press,
  onLater,
}: {
  question: Question;
  next: boolean;
  count: string;
  answers: ReturnType<typeof useAnswers>;
  press: ReturnType<typeof usePress>;
  onLater?: () => void;
}) {
  const { fact, record, where, text } = question;
  const { entry, lines } = record;
  const line = isHighlight(fact) ? (fact as Highlight) : null;
  const { say } = useSlip();
  const heading = useRef<HTMLHeadingElement>(null);
  // Other words for it stay a draft, also when the page is left.
  const words = useDraft(`cv-fact-${fact.id}`, { was: text, now: text });
  const typed = words.value.now;
  const [changing, setChanging] = useState(words.changed);
  // The record whose words are being changed, as it was read then. Without it
  // the words that are stored now stand above the typed ones.
  const [before, setBefore] = useState<CvRecord | null>(
    words.value.was === text ? record : null,
  );
  const [open, setOpen] = useState<{
    sheet: "edit" | "delete";
    time: number;
  }>();
  const { answer, review, told, busy, trouble } = answers;

  useLayoutEffect(() => {
    // Reading goes on at the next fact, also without a pointer.
    if (next && document.activeElement === document.body)
      heading.current?.focus({ preventScroll: true });
  }, [next]);

  /** Send what is said of this fact, with a way back. */
  async function send(text: string, change: FactChange) {
    if (!(await review([reviewOf(fact, change)]))) return;
    told(text, async () => {
      const now = [...cached.entries(), ...cached.highlights()].find(
        (one) => one.id === fact.id,
      );
      await writes.review([reviewOf(now ?? fact, undoReview(fact, change))]);
    });
  }

  /** Take the line out for good; Undo writes it again. */
  async function takeOut(line: Highlight) {
    let questions: Schema<"HighlightCreate">["cv_questions"];
    const kept = await answer(async () => {
      questions = (await writes.deleteHighlight(line.id, line.version))
        .cv_questions;
    });
    if (!kept) return;
    const again = newKey();
    told("Took it out.", async () => {
      await writes.createHighlight({
        career_id: entry.id,
        text: line.text ?? "",
        position: safePosition(line.position),
        always_include: line.always_include,
        metadata: line.metadata ?? {},
        cv_source: line.cv_source,
        cv_questions: questions,
        approved: false,
        idempotency_key: again,
      });
    });
  }

  /** Put the field for other words away. */
  function stop() {
    words.reset();
    setChanging(false);
  }

  /** Keep other words for the line. Written by the person, they are true. */
  async function reword(line: Highlight, text: string) {
    const { entry, lines } = before ?? record;
    const draft = draftOf(entry, lines);
    const now = draft.now.lines.map((one) =>
      one.key === line.id ? { ...one, text, checked: true } : one,
    );
    if (
      await answer(() =>
        keepEntry(
          { ...draft, now: { ...draft.now, lines: now } },
          { added: [], removed: [] },
          () => undefined,
        ),
      )
    ) {
      stop();
      say({ text: "Changed and checked." });
    } else setBefore(null);
  }

  return (
    <>
      <Sheet
        className="cv-ask"
        title={count}
        end={
          <TextButton onClick={() => navigate(href("profile"))}>
            Stop for now
          </TextButton>
        }
      >
        {where && <p>{where}</p>}
        <h2
          ref={heading}
          tabIndex={-1}
          className="cv-fact any"
          hidden={Boolean(changing && before)}
        >
          {text}
        </h2>
        <OldLines source={line?.cv_source} />
        {!line && <About record={record} />}
        {fact.needs_check && (
          <p>
            {staysOut(
              line ? { ...entry, needs_check: false } : entry,
              line ? 1 : 0,
            )}
          </p>
        )}
        {line && changing ? (
          <form
            className="stack"
            onSubmit={(event) => {
              event.preventDefault();
              if (typed.trim() && !busy) void reword(line, typed.trim());
            }}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || !isModKey(event.nativeEvent)) return;
              event.preventDefault();
              event.currentTarget.requestSubmit();
            }}
          >
            <Field label="The right words">
              <Textarea
                autoFocus
                rows={3}
                maxLength={5000}
                readOnly={busy}
                value={typed}
                onChange={(event) =>
                  words.change({ ...words.value, now: event.target.value })
                }
              />
            </Field>
            <div className="ch-acts">
              <Button
                main
                type="submit"
                disabled={!typed.trim()}
                busy={busy && "Keeping it"}
              >
                Keep it
              </Button>
              <TextButton
                onClick={() => {
                  stop();
                  requestAnimationFrame(() => heading.current?.focus());
                }}
              >
                Cancel
              </TextButton>
            </div>
          </form>
        ) : (
          <>
            <p>Would you say this in an interview, with a straight face?</p>
            <div className="ch-acts">
              <Button
                main
                aria-disabled={busy}
                onClick={press(() => void send("Checked.", { verified: true }))}
              >
                Yes, it is true
              </Button>
              <Button
                onClick={press(() => {
                  if (!line) return setOpen({ sheet: "edit", time: 0 });
                  words.change({ was: text, now: text });
                  setBefore(record);
                  setChanging(true);
                })}
              >
                Change it
              </Button>
              <Button
                atComputer={!line}
                aria-disabled={busy}
                onClick={press(() =>
                  line
                    ? void takeOut(line)
                    : setOpen({ sheet: "delete", time: 0 }),
                )}
              >
                No, take it out
              </Button>
            </div>
          </>
        )}
        <Failed failure={trouble} />
        <details>
          <summary>More choices</summary>
          <div className="stack s">
            {!line && (
              <TextButton
                onClick={press(
                  () =>
                    void send("Chai asks you before it is used.", {
                      verified: true,
                      visibility: "ask",
                    }),
                )}
              >
                Ask me before it is used
              </TextButton>
            )}
            <TextButton
              onClick={press(
                () =>
                  void send("Hidden. It is never used.", {
                    visibility: "hidden",
                  }),
              )}
            >
              Hide it. Never use it
            </TextButton>
            {onLater && (
              <TextButton onClick={press(onLater)}>Skip it for now</TextButton>
            )}
          </div>
        </details>
      </Sheet>
      {open?.sheet === "edit" && (
        <EditEntry
          key={open.time}
          {...record}
          onOpen={() => setOpen({ sheet: "edit", time: open.time + 1 })}
          onClose={() => setOpen(undefined)}
        />
      )}
      {open?.sheet === "delete" && (
        <DeleteEntry
          entry={entry}
          lines={lines.length}
          files={record.files.length}
          onClose={() => setOpen(undefined)}
          onDeleted={() => setOpen(undefined)}
        />
      )}
    </>
  );
}

/** What else an entry says, all of which a yes confirms. */
function About({ record: { entry } }: { record: CvRecord }) {
  return (
    <>
      {entry.narrative?.trim() && <p className="cv-about">{entry.narrative}</p>}
      {entry.skills.length > 0 && <p>Skills: {entry.skills.join(", ")}</p>}
    </>
  );
}

/** Say yes to everything that is left, as it was read when this opened. */
function All({
  questions: now,
  onYes,
  onClose,
}: {
  questions: Question[];
  onYes: (items: ReviewItem[]) => Promise<void>;
  onClose: () => void;
}) {
  const [questions] = useState(now);
  const [busy, setBusy] = useState(false);
  const count = questions.length;
  return (
    <Over
      title={`Check all ${count}`}
      onClose={busy ? () => undefined : onClose}
    >
      <h2 className="ch-sign">Are all {count} true?</h2>
      <p>
        Say yes only if you have read them. A CV with one wrong line can cost
        you the job.
      </p>
      <div className="foot">
        <TextButton onClick={onClose}>Go back</TextButton>
        <Button
          busy={busy && "Keeping"}
          onClick={() => {
            setBusy(true);
            void onYes(verifying(questions.map(({ fact }) => fact)));
          }}
        >
          Yes, all {count}
        </Button>
      </div>
    </Over>
  );
}
