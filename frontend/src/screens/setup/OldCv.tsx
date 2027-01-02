import { useState, type FormEvent } from "react";
import { onDevice } from "../../api/client";
import { useAi } from "../../query/ai";
import { readyOf } from "../ai/programs";
import { href, navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Field, Textarea } from "../../ui/Field";
import { AT_COMPUTER } from "../../ui/computer";
import { formatNumber } from "../../ui/format";
import { addWorkFromSetup } from "../profile/Editing";
import { bring, MOST, openDraft, useBringing } from "../profile/reading";
import { firstAi } from "../ai/firstAi";

/** An old CV: its text goes to the page that reads and checks it. */
export default function OldCv({
  has,
  next,
}: {
  /** There is a career entry or a template already. */ has: boolean;
  /** The step after this one: nobody is led through finished ones again. */
  next: "about" | "done";
}) {
  /** The page that reads it. It says for itself how it goes on. */
  const reader = href("import", {}, { from: "setup", step: next });
  useState(openDraft);
  const { text, step } = useBringing();
  const [tried, setTried] = useState(false);
  const ai = useAi(true);
  const alone =
    onDevice ||
    firstAi()?.provider === "none" ||
    !ai.data ||
    !readyOf(ai.data).length;
  // It is being read, or what was found waits to be checked.
  const begun = step === "read" || step === "check";
  const wrong =
    text.length > MOST
      ? `This is too long. Chai reads up to ${formatNumber(MOST)} letters.`
      : tried && !text.trim() && "There is no text yet.";

  /** Go on with the text on the page that reads it. */
  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    if (!begun) {
      if (!text.trim() || text.length > MOST) return;
      bring({ step: "allow", failure: null });
    }
    navigate(reader);
  }
  if (alone && !begun)
    return (
      <>
        <h1 className="ch-sign" tabIndex={-1}>
          Your CV
        </h1>
        <p>A connected harness can read your CV. {onDevice && AT_COMPUTER}</p>
        {has && (
          <p className="more">
            You already have profile entries or templates in chai.
          </p>
        )}
        <div className="foot">
          <Button onClick={() => navigate(href("setup", {}, { step: "ai" }))}>
            Back
          </Button>
          <span className="ch-acts">
            <TextButton
              onClick={() => navigate(href("setup", {}, { step: next }))}
            >
              {next === "about" ? "Later" : "Go on"}
            </TextButton>
            <Button main onClick={() => addWorkFromSetup(next)}>
              Add work
            </Button>
          </span>
        </div>
      </>
    );
  return (
    <form className="contents" noValidate onSubmit={submit}>
      <div className="stack s">
        <h1 className="ch-sign" tabIndex={-1}>
          Do you have an old CV?
        </h1>
        {next === "about" && (
          <p>Then you type less: the next step offers what stands in it.</p>
        )}
      </div>
      {begun ? (
        <p role="status">
          <strong>You brought one already.</strong> Nothing of it is kept before
          you have checked it.
        </p>
      ) : (
        <Field label="Paste its text here" error={wrong}>
          <Textarea
            data-focus=""
            rows={7}
            placeholder="Any layout is fine"
            value={text}
            onChange={(event) => bring({ text: event.target.value })}
          />
        </Field>
      )}
      {!begun && (
        <p>
          Before you allow a harness to read it, chai shows what would go
          without the name and contact details it finds. You can leave out more.
        </p>
      )}
      {!begun && (
        <p className="more">
          Is it a PDF or a Word file?{" "}
          <a className="ch-link" href={reader}>
            Bring the file
          </a>
        </p>
      )}
      {has && (
        <p className="more">
          You already have profile entries or templates in chai.
        </p>
      )}
      <div className="foot">
        <Button onClick={() => navigate(href("setup", {}, { step: "ai" }))}>
          Back
        </Button>
        <span className="ch-acts">
          <TextButton
            onClick={() => navigate(href("setup", {}, { step: next }))}
          >
            {has ? "Go on" : "Later"}
          </TextButton>
          <Button main type="submit">
            {begun ? "Look at it" : "Read it"}
          </Button>
        </span>
      </div>
    </form>
  );
}
