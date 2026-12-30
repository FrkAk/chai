import { useRef } from "react";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Trouble, Waiting } from "../../ui/Trouble";
import { Get } from "../ai/Get";
import { isDemo, PROVIDERS, readyOf } from "../ai/programs";
import { AiList } from "../ai/WhichAi";
import { LookAgain, Problem, ProgramProblem } from "./AiParts";
import { AllowChecks } from "./Background";
import type { Checks, Chosen, Saving } from "./useYourAi";
import { thisComputer } from "../../ui/computer";

/** No harness is on the computer of chai. */
export const NoneHere = ({ ai }: { ai: Chosen }) => (
  <div className="ch-rows">
    <Problem
      title={`No AI found on ${thisComputer()}`}
      text="Chai works without one. If you want it, install a harness, then look again."
    >
      <LookAgain ai={ai} />
      {PROVIDERS.map((id) => (
        <Get key={id} id={id} />
      ))}
    </Problem>
  </div>
);

/** The programs that are here and cannot be used yet, with what helps. */
export function Problems({ ai }: { ai: Chosen }) {
  const found = ai.programs.data!;
  const shown = ai.chosen
    ? [ai.chosen]
    : ai.none || readyOf(found).length
      ? []
      : PROVIDERS.filter((id) => found[id].state !== "not_installed");
  const rows = shown.flatMap((id) => {
    const { state } = found[id];
    return state === "signed_in" ? [] : [{ id, state }];
  });
  if (!rows.length) return null;
  return (
    <div className="ch-rows">
      {rows.map(({ id, state }) => (
        <ProgramProblem key={id} ai={ai} id={id} state={state} />
      ))}
    </div>
  );
}

/** Whose account it may be. */
export const Employer = () => (
  <p>
    Is this an account from your employer? Then they may be able to see what is
    sent.
  </p>
);

/** The first page: which AI is here, what it would get, and the permission. */
export function Ask({
  ai,
  data,
  saving,
  onBack,
}: {
  ai: Chosen;
  data: Checks;
  saving: Saving;
  /** Back to the checks as they are, for a person who wanted another AI. */
  onBack?: () => void;
}) {
  const { programs, chosen } = ai;
  const heading = useRef<HTMLHeadingElement>(null);
  const known = !!programs.data;
  if (!known && !programs.isError)
    return <Waiting>{`Looking for the AI on ${thisComputer()}.`}</Waiting>;
  if (!known)
    return (
      <Trouble
        title="Could not see which AI is here"
        onRetry={ai.look}
        trying={ai.reading}
      >
        Chai did not answer. Nothing is sent.
      </Trouble>
    );
  if (isDemo(programs.data))
    return (
      <Problem
        title="This is a demo"
        text="Its jobs are checked already, and it asks no AI."
      />
    );
  const takeBack = data.harness && (
    <TextButton
      busy={saving.saving?.allowed === false && "Taking back"}
      onClick={() => saving.save({ allowed: false, enabled: false })}
    >
      Take back permission
    </TextButton>
  );
  return (
    <>
      {ai.elsewhere ? (
        <>
          <NoneHere ai={ai} />
          <p>
            If chai runs on a server, it cannot see the account of an AI on
            another computer, so it checks no jobs with one.{" "}
            <a
              className="ch-link"
              href={href("settings", {}, { section: "agents" })}
            >
              Connect your own harness
            </a>{" "}
            and ask its agent to go through your new jobs.
          </p>
        </>
      ) : (
        <section className="stack" aria-labelledby="which">
          <h2 className="ch-sign" id="which" ref={heading} tabIndex={-1}>
            Which AI may chai ask?
          </h2>
          <AiList
            label="AI"
            programs={programs.data}
            value={chosen ?? "none"}
            onPick={ai.pick}
            none
          />
          {ai.none && data.harness ? (
            <p>
              Taking back permission stops job checks. Company searches have
              their own permission.
            </p>
          ) : (
            <Employer />
          )}
          <Problems ai={ai} />
        </section>
      )}
      {chosen && ai.ready && !ai.elsewhere ? (
        <AllowChecks id={chosen} ai={ai} data={data} saving={saving}>
          {onBack ? (
            <TextButton onClick={onBack}>Not now</TextButton>
          ) : (
            takeBack || (
              <TextButton
                onClick={() => {
                  ai.pick("none");
                  heading.current?.focus();
                }}
              >
                Not now
              </TextButton>
            )
          )}
        </AllowChecks>
      ) : (
        (onBack || takeBack) && (
          <div className="ch-acts">
            {onBack && <Button onClick={onBack}>Leave it as it is</Button>}
            {takeBack}
          </div>
        )
      )}
    </>
  );
}
