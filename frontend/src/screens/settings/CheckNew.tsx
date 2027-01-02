import { lazy, Suspense, useState } from "react";
import { onDevice } from "../../api/client";
import { loaded } from "../../shell/Broken";
import { Button, TextButton } from "../../ui/Button";
import { Switch } from "../../ui/Choice";
import { AllowHarness } from "../ai/AllowHarness";
import { PROGRAMS, type Provider } from "../ai/programs";
import { usePress } from "../ai/useHarness";
import { Held, LookAgain, Problem } from "./AiParts";
import { Row } from "./Row";
import type { Checks, Chosen, Saving } from "./useYourAi";

/** All that goes with a check: loaded when the person asks to see it. */
export const WhatGoes = lazy(() => loaded(() => import("./WhatGoes")));

/** The switch of the job checks with this harness, and the one question if it has no yes yet. */
export function CheckNew({
  id,
  ai,
  data,
  saving,
  // A device goes on with the harness that was chosen at the computer.
  onTurnOn = () => saving.turnOn(onDevice ? {} : { provider: id }),
}: {
  id: Provider;
  ai: Chosen;
  data: Checks;
  saving: Saving;
  /** What else goes along when the person turns it on. */
  onTurnOn?: () => Promise<unknown>;
}) {
  const { name } = PROGRAMS[id];
  const program = ai.programs.data?.[id];
  const [look, open] = useState(false);
  const [later, leave] = useState<string>();
  const login = program?.login_version ?? "";
  const press = usePress(
    { provider: id, program, check: ai.check },
    onTurnOn,
    () => leave(login),
  );
  const on = data.enabled && data.harness === id;
  /** Another account is signed in than the one that has the yes. */
  const moved =
    program?.state === "signed_in" &&
    program.permission &&
    !program.permission.current &&
    later !== login;
  const silent = program?.account_unanswered;
  return (
    <div className="stack">
      {(on || ai.account) && (
        <Held>
          <Row
            title={<span id="check-new">Check new jobs</span>}
            control={
              data.enabled && data.harness && !on ? (
                <Button
                  busy={!!saving.saving?.enabled && "Changing"}
                  onClick={press.press}
                >
                  Use {name}
                </Button>
              ) : (
                <Switch
                  key={data.version}
                  labelledBy="check-new"
                  on={on}
                  disabled={!on && !ai.ready}
                  busy={saving.saving?.enabled !== undefined}
                  onChange={(turnOn) =>
                    turnOn ? press.press() : saving.save({ enabled: false })
                  }
                />
              )
            }
          >
            {name} reads each new ad and says if the job fits you, and why.{" "}
            <TextButton onClick={() => open(true)}>See what goes</TextButton>
          </Row>
        </Held>
      )}
      {!ai.account ? (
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
        </Problem>
      ) : (
        press.question ||
        (moved && (
          <AllowHarness
            id={id}
            program={program}
            onNotNow={() => leave(login)}
          />
        ))
      )}
      {look && (
        <Suspense fallback={null}>
          <WhatGoes
            id={id}
            account={ai.account}
            program={program}
            data={data}
            onClose={() => open(false)}
          />
        </Suspense>
      )}
    </div>
  );
}
