import { useState } from "react";
import type { Schema } from "../../api/client";
import { onceGone } from "../../shell/Main";
import { TextButton } from "../../ui/Button";
import { formatDay } from "../../ui/format";
import { useSlip } from "../../ui/Slip";
import { AllowHarness, useAllowHarness } from "../ai/AllowHarness";
import { PROGRAMS, PROVIDERS, reported, type Provider } from "../ai/programs";
import { refusal } from "../applications/words";
import { Row } from "./Row";

/** Each harness chai may use and its account, with the way to take that back. */
export default function Allowed({
  programs,
  asked,
  onGone,
}: {
  programs: Schema<"AIPrograms">;
  /** Another account of this harness is asked about beside the job checks. */
  asked: Provider | null;
  onGone: () => void;
}) {
  const { say } = useSlip();
  const change = useAllowHarness();
  const [later, leave] = useState<string>();
  const shown = PROVIDERS.filter((id) => programs[id].permission);
  if (!shown.length) return null;
  return (
    <section className="stack" aria-labelledby="allowed">
      <h2 className="ch-sign" id="allowed">
        What chai may use
      </h2>
      <div className="ch-rows">
        {shown.map((id) => {
          const program = programs[id];
          const { account, at, current } = program.permission!;
          const other = `${id} ${program.login_version}`;
          return (
            <div className="stack s" key={id}>
              <Row
                wrap
                control={
                  <TextButton
                    busy={
                      change.isPending &&
                      change.variables.provider === id &&
                      "Taking back"
                    }
                    onClick={(event) => {
                      const { currentTarget } = event;
                      change.mutate(
                        { provider: id, allowed: false },
                        {
                          onSuccess: () => {
                            onceGone(currentTarget, onGone);
                            say({
                              text: `Chai does not use ${PROGRAMS[id].name} any more. Job checks and company searches with it are off.`,
                            });
                          },
                          onError: (error) =>
                            say({ text: refusal(error), stays: "refused" }),
                        },
                      );
                    }}
                  >
                    Take back
                  </TextButton>
                }
              >
                <strong>{PROGRAMS[id].name}</strong>
                {account && (
                  <>
                    , as <bdi>{reported(account)}</bdi>
                  </>
                )}
                . Allowed on {formatDay(at)}.
              </Row>
              {!current &&
                program.state === "signed_in" &&
                id !== asked &&
                later !== other && (
                  <AllowHarness
                    id={id}
                    program={program}
                    onNotNow={() => leave(other)}
                  />
                )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
