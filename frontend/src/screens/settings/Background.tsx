import { lazy, Suspense, useState, type ReactNode } from "react";
import { loaded } from "../../shell/Broken";
import { Button } from "../../ui/Button";
import { PROGRAMS, type Provider } from "../ai/programs";
import { LookAgain, Problem } from "./AiParts";
import { useSave, type Checks, type Chosen, type Saving } from "./useYourAi";

/** All that goes with a check: loaded when the person asks to see it. */
export const WhatGoes = lazy(() => loaded(() => import("./WhatGoes")));

/** The button that opens the text, and the text while it is open. */
function Opens({
  children,
  ...of
}: {
  id: Provider;
  now: Checks;
  ai?: Chosen;
  children: ReactNode;
  saving: Saving;
}) {
  /** Round 0 is closed. */
  const [{ round, before, ticks, all }, read] = useState<{
    round: number;
    before?: string[];
    ticks?: Map<string, boolean>;
    /** Everything that waits for a check is shown. */
    all?: boolean;
  }>({ round: 0 });
  return (
    <>
      <Button onClick={() => read({ round: 1 })}>{children}</Button>
      {round > 0 && (
        <Suspense fallback={null}>
          <WhatGoes
            key={round}
            {...of}
            round={round}
            before={before}
            ticks={ticks}
            onTick={(key: string, checked: boolean) =>
              read((last) => ({
                ...last,
                ticks: new Map(last.ticks).set(key, checked),
              }))
            }
            all={all}
            onAll={() => read((last) => ({ ...last, all: true }))}
            onAgain={(before?: string[], keepTicks?: boolean) =>
              read((last) => ({
                round: round + 1,
                before,
                all: last.all,
                ticks: keepTicks ? last.ticks : undefined,
              }))
            }
            onClose={() => read({ round: 0 })}
          />
        </Suspense>
      )}
    </>
  );
}

/** The one question of the job checks: what goes, all of it, before the yes. */
export function AllowChecks({
  id,
  ai,
  data,
  saving,
  children,
}: {
  id: Provider;
  ai: Chosen;
  data: Checks;
  saving: Saving;
  /** The quieter choice beside it. */
  children?: ReactNode;
}) {
  const { name } = PROGRAMS[id];
  const silent = ai.programs.data?.[id].account_unanswered;
  if (!ai.account)
    return (
      <Problem
        title={
          silent
            ? `${name} did not say which account is signed in`
            : `Chai cannot see which account ${name} is signed in with`
        }
        text={
          silent
            ? "So chai checks no jobs with it yet. It may be busy. Look again in a moment."
            : `So it checks no jobs with it. Update ${name} or sign in again, then look again.`
        }
        signIn={silent ? undefined : id}
      >
        <LookAgain ai={ai} />
        {children}
      </Problem>
    );
  return (
    <section className="stack" aria-labelledby="allow">
      <h2 className="ch-sign" id="allow">
        Let it check new jobs
      </h2>
      <p>
        {name} reads each new ad and says if the job fits you, and why. For that
        it gets what you look for, as you wrote it, and what you have done,
        without your name, contacts, employers and schools. Read it first, then
        decide.
      </p>
      <div className="ch-acts">
        <Opens id={id} ai={ai} now={data} saving={saving}>
          See what goes
        </Opens>
        {children}
      </div>
    </section>
  );
}

/** What the AI knows of the person, once it is allowed. */
export default function Background({
  id,
  data,
}: {
  id: Provider;
  data: Checks;
}) {
  const saving = useSave(data, () => {});
  const { name } = PROGRAMS[id];
  return (
    <section className="stack" aria-labelledby="background">
      <h2 className="ch-sign" id="background">
        What you have done
      </h2>
      <p>
        <strong>{name} knows your background</strong> when it checks a job,
        without your name, contacts, employers and schools. To share your work
        permit or lowest pay, tick the lines in Facts about me.
      </p>
      <div className="ch-acts">
        <Opens id={id} now={data} saving={saving}>
          Look at the text
        </Opens>
      </div>
    </section>
  );
}
