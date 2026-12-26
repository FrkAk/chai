import { TextButton } from "../../ui/Button";
import { Choice } from "../../ui/Choice";
import { Field, Input, Textarea } from "../../ui/Field";
import { Asking, useTyped } from "../applications/Asking";
import { ChangedApplication, type Application } from "../applications/data";
import { undoOf } from "../applications/list";
import { nameOf } from "../applications/words";
import { AnswerFacts } from "./AnswerFacts";
import { answerText, kept, kinds, type Question } from "./Answers";
import { readOpen, useChange } from "./data";

/** What a question was answered with, as the server takes its type. */
function valueOf(question: Question, text: string) {
  if (!text.trim()) return null;
  if (question.type === "boolean") return text === "Yes";
  return question.type === "number" ? Number(text) : text.trim();
}

/** Write the answer to one of their questions, or change it. */
export default function Answering({
  app,
  question,
  onOpen,
  onClose,
}: {
  app: Application;
  question: Question;
  onOpen: () => void;
  onClose: () => void;
}) {
  const { send, told } = useChange(app);
  const choices =
    question.type === "boolean" ? ["Yes", "No"] : (question.options ?? []);
  const prompt = `${question.label} (${kinds[(question.type ?? "text") as keyof typeof kinds]})`;
  const start = answerText(kept(app, question));
  const typing = useTyped(
    `answer-${app.id}-${question.id}`,
    { words: { prompt, text: start } },
    onOpen,
    { words: ["This answer", ({ text }) => text] },
  );
  const { words: draft } = typing.typed;
  const changed = draft.prompt !== prompt;
  const text = draft.text;
  /** Keep the question together with its draft across reloads. */
  const setText = (text: string) => typing.set({ words: { prompt, text } });

  /** A draft can predate a change to the kind or to the available choices. */
  const wrong =
    !!text &&
    (choices.length
      ? !choices.includes(text)
      : question.type === "number" && !Number.isFinite(Number(text)));
  /** Keep this answer among the others, or take it out. */
  async function write(text: string, stored: Application) {
    const value = valueOf(question, text);
    const answers = { ...stored.answers };
    if (value === null) delete answers[question.id];
    else answers[question.id] = value;
    const changed = await send({ answers }, stored.version);
    told(
      <>
        Kept your answer for <strong>{nameOf(app)}</strong>.
      </>,
      changed,
      undoOf(stored, changed),
    );
  }
  /** The field or the choices, with what is typed so far. */
  function field() {
    return choices.length ? (
      <>
        <h2 className="ch-lead">{question.label}</h2>
        {wrong && (
          <p role="alert">
            Your draft no longer fits these choices. It said “{text}”.
          </p>
        )}
        <Choice
          label={question.label}
          options={choices.map((choice) => ({
            value: choice,
            label: choice,
          }))}
          value={text || null}
          onChange={setText}
        />
      </>
    ) : (
      <Field
        label={question.label}
        error={wrong && "This is not a number."}
        hint={
          question.max_length
            ? `Their form takes ${question.max_length} characters.`
            : "You copy it into their form yourself."
        }
      >
        {question.type === "number" ? (
          <Input
            inputMode="decimal"
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
        ) : (
          <Textarea
            rows={6}
            maxLength={question.max_length ?? undefined}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
        )}
      </Field>
    );
  }
  return (
    <Asking
      title="Your answer"
      action="Keep it"
      typed={typing}
      disabled={changed || wrong}
      onSubmit={() =>
        typing.keep(
          async () => {
            const stored = await readOpen(app);
            const current = stored.questions.find((q) => q.id === question.id);
            if (JSON.stringify(current) !== JSON.stringify(question))
              throw new ChangedApplication();
            return {
              there: {
                words: { prompt, text: answerText(kept(stored, question)) },
              },
              stored,
            };
          },
          ({ words }, stored) => write(words.text.trim(), stored),
        )
      }
      onClose={onClose}
    >
      {changed ? (
        <>
          <h2 className="ch-lead">Your earlier draft</h2>
          <p className="desk-words">
            {draft.prompt}
            {"\n"}
            {text || "No answer"}
          </p>
          <strong>The question now</strong>
          <p className="desk-words">
            {prompt}
            {"\n"}
            {start || "No answer yet"}
          </p>
          <div className="ch-acts">
            <TextButton onClick={() => typing.restart()}>
              Start again
            </TextButton>
            {!wrong && (
              <TextButton
                onClick={() => typing.restart({ words: { prompt, text } })}
              >
                Use this draft
              </TextButton>
            )}
          </div>
        </>
      ) : (
        <>
          {field()}
          {!wrong && (
            <AnswerFacts
              question={question}
              choices={choices}
              text={text.trim()}
              onUse={setText}
            />
          )}
        </>
      )}
    </Asking>
  );
}
