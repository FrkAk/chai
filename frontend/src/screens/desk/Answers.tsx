import { useContext, useRef, useState } from "react";
import type { Schema } from "../../api/client";
import { TextButton } from "../../ui/Button";
import { Menu } from "../../ui/Menu";
import { CopyButton } from "../../ui/Paper";
import type { Application } from "../applications/data";
import { AskChai } from "./talk";
import { useTalk } from "../ai/talk";
import { useChange } from "./data";
import { sheet } from "./sheets";

const Marked = sheet("Answer with chai", () => import("./Marked"));
const EditQuestion = sheet("Their question", () => import("./EditQuestion"));
const Answering = sheet("Your answer", () => import("./Answering"));

/** What they asked for, once it is sent: nothing changes any more. */
export function AskedThen({ app }: { app: Application }) {
  return (
    <ul className="desk-asked ch-rows">
      {app.requirements.map((item) => (
        <li key={item.id}>
          <strong>{item.text}</strong>
          <br />
          {[item.resolved ? "Done" : "Not done", item.note]
            .filter(Boolean)
            .join(". ")}
        </li>
      ))}
    </ul>
  );
}

export type Question = Application["questions"][number];

export const kinds = {
  text: "Text",
  boolean: "Yes or no",
  choice: "A choice",
  number: "A number",
};

/** The answer to a question as it is kept, or undefined. */
export const kept = (app: Application, { id }: Question) =>
  Object.hasOwn(app.answers, id) ? app.answers[id] : undefined;

/** An answer as it goes into their form. */
export const answerText = (value: unknown) =>
  value === true
    ? "Yes"
    : value === false
      ? "No"
      : value == null
        ? ""
        : String(value);

/** The questions of their form, each with its own answer to write and copy. */
export function Answers({
  app,
  sent = app.stage !== "shortlisted",
}: {
  app: Application;
  /** It is sent: the answers only stay to be read and copied. */
  sent?: boolean;
}) {
  const ask = useContext(AskChai);
  const talk = useTalk(app.id, !!Object.keys(app.answers).length);
  const [writing, setWriting] = useState<Question | null>(null);
  const [editing, edit] = useState<{ question?: Question; app: Application }>();
  const add = useRef<HTMLButtonElement>(null);
  const { send, busy, told, refuse } = useChange(app);
  /** Take out the question and its answer together, and put both back on undo. */
  async function remove(question: Question) {
    const questions = app.questions.filter(
      (q) => q.id !== question.id,
    ) as Schema<"Question">[];
    const answers = { ...app.answers };
    delete answers[question.id];
    const changed = await send({ questions, answers });
    add.current?.focus();
    told("Took out the question and any answer.", changed);
  }
  return (
    <>
      <ul className="ch-rows desk-answers">
        {app.questions.map((question) => {
          const answer = answerText(kept(app, question));
          const saved = talk.data?.kept;
          const draft =
            answer && saved && Object.hasOwn(saved, question.id)
              ? saved[question.id]
              : null;
          const canAsk = ask && (question.type ?? "text") === "text";
          const action = answer ? "Change" : "Write it";
          return (
            <li key={question.id} className="ch-row wrap">
              <div className="grow">
                <strong>{question.label}</strong>
                <br />
                {draft ? (
                  <Marked
                    text={answer}
                    draft={draft}
                    label={question.label}
                    checking={
                      talk.data?.messages.find((m) => m.id === draft.message_id)
                        ?.parts[draft.part]?.checking
                    }
                  />
                ) : (
                  <span className="desk-words">
                    {answer ||
                      (question.required && !sent
                        ? "No answer yet, and they need one"
                        : "No answer yet")}
                  </span>
                )}
              </div>
              {!sent && canAsk && (
                <button
                  className={answer ? "ch-link" : "ch-btn"}
                  type="button"
                  aria-label={`Ask chai: ${question.label}`}
                  onClick={() => ask(question.id)}
                >
                  Ask chai
                </button>
              )}
              {!sent && (
                <button
                  type="button"
                  className={answer || canAsk ? "ch-link" : "ch-btn"}
                  aria-label={`${action}: ${question.label}`}
                  onClick={() => setWriting(question)}
                >
                  {action}
                </button>
              )}
              {answer && !draft && saved && (
                <CopyButton text={answer}>
                  Copy
                  <span className="unseen">
                    {" "}
                    the answer to {question.label}
                  </span>
                </CopyButton>
              )}
              {!sent && (
                <Menu
                  link
                  name={`More for ${question.label}`}
                  items={[
                    {
                      label: "Edit question",
                      run: () => edit({ question, app }),
                    },
                    {
                      label: "Take out",
                      disabled: busy,
                      run: () => void remove(question).catch(refuse),
                    },
                  ]}
                />
              )}
            </li>
          );
        })}
      </ul>
      {talk.error && (
        <p>
          Could not read what to check.{" "}
          <TextButton onClick={() => void talk.refetch()}>Try again</TextButton>
        </p>
      )}
      {!sent && (
        <TextButton ref={add} onClick={() => edit({ app })}>
          Add a question
        </TextButton>
      )}
      {editing && (
        <EditQuestion
          {...editing}
          onOpen={() => edit(editing)}
          onClose={() => edit(undefined)}
        />
      )}
      {writing && (
        <Answering
          app={app}
          question={writing}
          onOpen={() => setWriting(writing)}
          onClose={() => setWriting(null)}
        />
      )}
    </>
  );
}
