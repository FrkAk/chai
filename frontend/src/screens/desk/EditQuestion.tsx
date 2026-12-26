import { useState } from "react";
import type { Schema } from "../../api/client";
import { keyOf } from "../../ui/drafts";
import { Check, Field, Input, Select, Textarea } from "../../ui/Field";
import { Asking, Note, useTyped } from "../applications/Asking";
import { ChangedApplication, type Application } from "../applications/data";
import { undoOf } from "../applications/list";
import { answerText, kept, kinds, type Question } from "./Answers";
import { readOpen, useChange } from "./data";

/** Compare the question as one draft. Its options and limit depend on its kind. */
function fields(q?: Question) {
  return {
    label: q?.label ?? "",
    type: q?.type ?? "text",
    choices: q?.options?.join("\n") ?? "",
    limit: String(q?.max_length ?? ""),
  };
}

/** Paste a new question, or correct one without losing its answer. */
export default function EditQuestion({
  app,
  question,
  onOpen,
  onClose,
}: {
  app: Application;
  question?: Question;
  onOpen: () => void;
  onClose: () => void;
}) {
  const { send, told } = useChange(app);
  const draft = question
    ? `question-${app.id}-${question.id}`
    : `add-question-${app.id}`;
  const typing = useTyped(draft, { form: fields(question) }, onOpen, {
    form: [
      "This question",
      (q) =>
        [
          q.label,
          kinds[q.type as keyof typeof kinds],
          q.type === "choice" && q.choices,
          q.type === "text" && q.limit && `${q.limit} characters`,
        ]
          .filter(Boolean)
          .join(" · "),
    ],
  });
  const { form } = typing.typed;
  /** A change to one control keeps the others in the same draft. */
  const update = (patch: Partial<typeof form>) =>
    typing.set({ form: { ...form, ...patch } });
  const [clear, setClear] = useState(false);
  const answer = question && answerText(kept(app, question));
  const { label, type, choices, limit } = form;
  const lines = type === "choice" ? choices.split("\n") : [];
  const options = lines.map((line) => line.trim()).filter(Boolean);
  const invalid =
    type === "choice" &&
    (!options.length ||
      new Set(options).size !== options.length ||
      options.length > 100);
  const over =
    type === "text" &&
    !!limit &&
    (!/^\d+$/.test(limit) || +limit < 1 || +limit > 50000);
  /** Read the latest list first. A retry of an addition keeps the same id. */
  async function save() {
    const id = question?.id ?? keyOf(draft);
    return typing.keep(
      async () => {
        const stored = await readOpen(app);
        const current = stored.questions.find((q) => q.id === id);
        if (
          question &&
          (!current || kept(stored, question) !== kept(app, question))
        )
          throw new ChangedApplication();
        return { there: { form: fields(current) }, stored };
      },
      async (_, stored) => {
        const questions = [...stored.questions] as Schema<"Question">[];
        const index = questions.findIndex((q) => q.id === id);
        questions[index < 0 ? questions.length : index] = {
          id,
          label: label.trim(),
          type: type as keyof typeof kinds,
          required: questions[index]?.required ?? false,
          options,
          max_length: type === "text" && limit ? Number(limit) : null,
        };
        const answers = { ...stored.answers };
        if (clear) delete answers[id];
        const changed = await send({ questions, answers }, stored.version);
        told(
          question ? "Changed their question." : "Added their question.",
          changed,
          undoOf(stored, changed),
        );
      },
    );
  }
  return (
    <Asking
      title={question ? "Edit question" : "Add a question"}
      action={question ? "Keep it" : "Add it"}
      disabled={!typing.changed || !label.trim() || over || invalid}
      typed={typing}
      onSubmit={save}
      onClose={onClose}
    >
      <Note
        label="Their question"
        value={label}
        onChange={(label) => update({ label })}
      />
      <Field label="Kind of answer">
        <Select
          value={type}
          onChange={(event) => update({ type: event.target.value })}
        >
          {Object.entries(kinds).map(([value, name]) => (
            <option key={value} value={value}>
              {name}
            </option>
          ))}
        </Select>
      </Field>
      {type === "choice" && (
        <Field
          label="Choices"
          hint="One per line."
          error={invalid && !!choices && "Give up to 100 different choices."}
        >
          <Textarea
            rows={3}
            value={choices}
            onChange={(event) => update({ choices: event.target.value })}
          />
        </Field>
      )}
      {type === "text" && (
        <Field
          label="Character limit"
          hint="Leave blank if there is none."
          error={over && "Enter a whole number from 1 to 50,000."}
        >
          <Input
            inputMode="numeric"
            value={limit}
            onChange={(event) => update({ limit: event.target.value })}
          />
        </Field>
      )}
      {answer && typing.changed && (
        <Check
          checked={clear}
          onChange={(event) => setClear(event.target.checked)}
        >
          Remove my answer “{answer}”
        </Check>
      )}
    </Asking>
  );
}
