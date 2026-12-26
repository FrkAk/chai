import type { Schema } from "../../api/client";
import { Fold } from "../../ui/Fold";
import { inert } from "../../ui/format";

export type Check = { marks?: Schema<"ChatMark">[] | null; looked?: boolean };

/** A mark names its words as well as underlining them. */
export function Warnings({ marks, looked, fold }: Check & { fold?: boolean }) {
  const reasons = marks?.map(({ text, why, start }) => (
    <p key={start}>
      <strong>Check “{inert(text).replace(/[.!?]$/, "")}”.</strong>{" "}
      {why ? inert(why) : "Your facts and messages do not say this."}
    </p>
  ));
  return (
    <>
      {looked === false && (
        <p>
          <strong>Not checked.</strong> Read it before using it.
        </p>
      )}
      {fold && reasons && reasons.length > 1 ? (
        <>
          <p>
            <strong>Check {reasons.length} places.</strong> They are underlined.
          </p>
          <Fold title="Show why">{reasons}</Fold>
        </>
      ) : (
        reasons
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
      <Warnings fold {...draft} />
    </>
  );
}
