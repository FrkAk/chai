import type { Schema } from "../../api/client";
import { inert } from "../../ui/format";

export type Check = { marks?: Schema<"ChatMark">[] | null; looked?: boolean };

/** Ask about each doubtful sentence in a note of its own, apart from the draft. */
export function Warnings({ marks, looked }: Check) {
  const doubts = marks?.filter((m) => m.reason === "unsaid") ?? [];
  return (
    <>
      {looked === false && (
        <p>
          <strong>Not checked.</strong> Read it before using it.
        </p>
      )}
      {!!marks?.length && (
        <div className="ch-note stack s">
          {doubts.length > 0 && (
            <strong>
              {doubts.length > 1
                ? "Are these sentences true?"
                : "Is this sentence true?"}
            </strong>
          )}
          {doubts.map(({ text, why, start }) => (
            <p key={start}>
              “{inert(text)}”
              <br />
              {why ? inert(why) : "Your facts and messages do not say this."}
            </p>
          ))}
          {marks
            .filter((m) => m.reason === "nowhere")
            .map(({ text, why, start }) => (
              <p key={start}>
                <strong>Check “{inert(text)}”.</strong> {inert(why)}
              </p>
            ))}
        </div>
      )}
    </>
  );
}

/** The server counts characters, while JavaScript indexes UTF-16 code units. */
export function MarkedText({ text, draft }: { text: string; draft: Check }) {
  const letters = [...inert(text)];
  let at = 0;
  return (
    <>
      <p className="desk-words">
        <span>
          {draft.marks?.map(({ start, end }) => {
            const plain = letters.slice(at, start);
            at = end;
            return (
              <span key={start}>
                {plain.join("")}
                <span className="q no">
                  {letters.slice(start, end).join("")}
                </span>
              </span>
            );
          })}
          {letters.slice(at).join("")}
        </span>
      </p>
      <Warnings {...draft} />
    </>
  );
}
