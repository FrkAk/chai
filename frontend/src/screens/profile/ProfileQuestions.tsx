// "Questions about my profile": chai asks one at a time. An answer becomes
// a line only once the person has read it where it will stand.
import { useLayoutEffect, useState } from "react";
import { isRefusal } from "../../api/refusal";
import { Main, focusPage } from "../../shell/Main";
import { href } from "../../shell/router";
import { isConflict, useApiMutation } from "../../query/mutation";
import { TRY_AGAIN } from "../../ui/computer";
import { peekDraft, useDraft } from "../../ui/drafts";
import { useSlip } from "../../ui/Slip";
import { Trouble, Waiting } from "../../ui/Trouble";
import { plural } from "../../ui/format";
import { failure } from "./failure";
import { Gone, One, unanswered, type Sent, type Typed } from "./OneQuestion";
import { sendAnswer, useQuestions, type Question } from "./questions";
import { useCv, type CvRecord } from "./records";
import { Failed } from "./sheets";
import "./profile.css";

/** Everything that is typed and not kept, one draft for all questions. */
const DRAFTS = "cv-questions";
const NONE: Typed[] = [];
/** Whether the person would lose something. */
const hasWords = ({ said, line }: Typed) => !!(said || line);

/** The page. */
export default function Questions() {
  const { cv, failed, trying, retry } = useCv();
  const questions = useQuestions();
  const ready = cv && questions.data;
  return (
    <Main>
      <div className="ch-sheet window">
        <div className="in">
          <h1 className="ch-sign-page">Questions about my profile</h1>
          {ready ? (
            <Asking questions={questions.data} records={cv.records} />
          ) : failed || questions.isError ? (
            <Trouble
              page
              title="Chai could not read your profile"
              onRetry={(event) => {
                retry(event);
                if (questions.isError) void questions.refetch();
              }}
              trying={trying || questions.isFetching}
            >
              {TRY_AGAIN}
            </Trouble>
          ) : (
            <Waiting>Reading your profile</Waiting>
          )}
        </div>
      </div>
    </Main>
  );
}

/** The questions there were when the page opened, after what was typed for
 * others. Later ones wait for next time. */
function Asking({
  questions,
  records,
}: {
  questions: Question[];
  records: CvRecord[];
}) {
  const { say } = useSlip();
  const drafts = useDraft(DRAFTS, NONE);
  const asked = (id: string) => questions.find((one) => one.id === id);
  const typedFor = (id: string) =>
    drafts.value.find(({ question }) => question.id === id);
  // Words for a question that is not asked now come first, and are not lost.
  const [round] = useState(() => [
    ...drafts.value
      .filter((one) => hasWords(one) && !asked(one.question.id))
      .map(({ question }) => question.id),
    ...questions.map(({ id }) => id),
  ]);
  const [done, setDone] = useState<string[]>([]);

  /** Keep what is typed for a question, or without `now` forget it. */
  function type(question: Question, now?: Partial<Typed>) {
    // What stands on this page counts, also when another window answered it.
    const typed = typedFor(question.id) ?? unanswered(question);
    // An answer may come back later than the next words are typed.
    const all = peekDraft(DRAFTS, NONE) ?? NONE;
    drafts.change([
      ...all.filter((one) => one.question.id !== question.id),
      ...(now ? [{ ...typed, ...now, question }] : []),
    ]);
  }

  const answer = useApiMutation({
    touches: ["career", "documents"],
    mutationFn: ({ question, answer, text }: Sent) =>
      sendAnswer({ ...answer, question: question.id }, text),
    // Also when the page was left meanwhile.
    onSuccess: (_, { question }) => type(question),
  });
  const back = useApiMutation({
    touches: ["career"],
    mutationFn: ({ id }: Question) =>
      sendAnswer({ question: id, said: "ask_again" }),
    onError: (error) => {
      const { what, help } = failure(error);
      say({ text: `${what} ${help}`, stays: "refused" });
    },
  });

  const { variables: sent, error } = answer;
  // On its way, or nobody knows whether it was kept: the page stays as it was
  // sent, so that a second try sends the same.
  const held = answer.isPending || (error && !isRefusal(error)) ? sent : null;
  // In the order of the round: an answer changes the order chai would ask in.
  const [next] = round
    .filter((id) => !done.includes(id))
    .flatMap((id) => {
      const typed = typedFor(id);
      return asked(id) ?? (typed && hasWords(typed) ? typed.question : []);
    });
  const question = held?.question ?? next;

  /** Go on to the next question. */
  function goOn({ id }: Question) {
    setDone((now) => [...now, id]);
    answer.reset();
  }

  /** Keep an answer, then go on. */
  function send(given: Sent) {
    if (answer.isPending) return;
    const { question, typed, text } = given;
    answer.mutate(given, {
      onSuccess: () => {
        goOn(question);
        if (text) return say({ text: "Kept the line in Profile." });
        const undo = () => {
          if (hasWords(typed)) type(question, typed);
          back.mutate(question, {
            onSuccess: () =>
              setDone((now) => now.filter((id) => id !== question.id)),
          });
        };
        say({
          text: "Chai does not ask this again.",
          actions: [{ label: "Undo", undo: true, run: undo }],
        });
      },
    });
  }

  if (!question)
    return <Done asked={round.length} waiting={questions.length} />;
  const typed = typedFor(question.id) ?? held?.typed ?? unanswered(question);
  const page = {
    question,
    typed,
    records: held?.records ?? records,
    count: `Question ${round.indexOf(question.id) + 1} of ${round.length}`,
    onLater: () => !answer.isPending && goOn(question),
  };
  if (!held && !asked(question.id))
    return (
      <Gone
        key={question.id}
        {...page}
        onDrop={() => {
          type(question);
          goOn(question);
        }}
      />
    );
  return (
    <One
      key={question.id}
      {...page}
      busy={answer.isPending}
      trouble={
        sent?.question.id === question.id && (
          <Failed
            failure={
              isConflict(error)
                ? {
                    what: "This was not kept. Your profile was changed in another window.",
                    help: "Here is how it reads now. What you typed is still here.",
                  }
                : error && failure(error)
            }
          />
        )
      }
      onType={(now) => type(question, now)}
      onSend={send}
    />
  );
}

/** Nothing is left to ask, now or at all. */
function Done({ asked, waiting }: { asked: number; waiting: number }) {
  // The buttons went with the last question.
  useLayoutEffect(() => {
    if (asked) focusPage();
  }, [asked]);
  return (
    <div className="stack">
      <p className="ch-lead">
        {asked
          ? "That is all for now."
          : "Chai has no questions about your profile."}
      </p>
      {waiting > 0 && (
        <p>{plural(waiting, "question")} can wait until you come back.</p>
      )}
      <div className="ch-acts">
        <a className="ch-btn main" href={href("profile")}>
          Back to Profile
        </a>
      </div>
    </div>
  );
}
