import {
  usePreferences,
  useSectionWrite,
  type Statement,
} from "../../query/preferences";
import { TextButton } from "../../ui/Button";
import { Fold } from "../../ui/Fold";
import { refusedBy } from "../preferences/useStatements";
import type { Question } from "./Answers";

/** Keep short answers with their question, so even “No” still has a meaning. */
export function AnswerFacts({
  question,
  text,
  onUse,
  choices,
}: {
  question: Question;
  text: string;
  onUse: (text: string) => void;
  choices: string[];
}) {
  const read = usePreferences();
  const write = useSectionWrite();
  const facts = read.data?.sections.find((s) => s.section === "facts");
  if (read.error)
    return (
      <p role="alert">
        Could not read Facts about me.{" "}
        <TextButton onClick={() => void read.refetch()}>Try again</TextButton>
      </p>
    );
  if (!facts) return <p role="status">Reading Facts about me</p>;
  const items = facts.items as Statement[];
  const lines = items.map(({ text }) => text);
  const label = question.label.trim();
  const separator = "\nAnswer: ";
  const fact = label + separator + text;
  const error = write.error && refusedBy(write.error);
  return (
    <div className="stack s">
      {lines.length > 0 && (
        <Fold
          title="Facts about me"
          open={!text && lines.join("\n").split("\n").length <= 6}
        >
          {lines.map((line, index) => {
            const prefix = line.indexOf(separator);
            const words =
              prefix < 0 ? line : line.slice(prefix + separator.length);
            const fits = choices.length
              ? choices.includes(words)
              : question.type !== "number" || Number.isFinite(Number(words));
            return (
              <p className="desk-words any" key={index}>
                {line}{" "}
                {fits && words !== text && (
                  <TextButton onClick={() => onUse(words)}>
                    {text ? "Replace my answer" : "Use this"}
                  </TextButton>
                )}
              </p>
            );
          })}
        </Fold>
      )}
      {text && !lines.includes(fact) && !lines.includes(text) && (
        <>
          <p className="desk-words any">{fact}</p>
          <p>
            Chai saves this fact on the computer it runs on. Connected agents
            and scripts with access can read it.
          </p>
          <TextButton
            busy={write.isPending && "Keeping it"}
            onClick={() =>
              write.mutate({
                section: "facts",
                version: facts.version,
                items: [...items, { text: fact }],
              })
            }
          >
            Keep it for next time
          </TextButton>
        </>
      )}
      {error && (
        <p role="alert">
          {error.what} {error.help}
        </p>
      )}
      {write.isSuccess && write.variables.items.at(-1)?.text === fact && (
        <p role="status">Kept in Facts about me.</p>
      )}
    </div>
  );
}
