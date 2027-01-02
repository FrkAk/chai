// The harnesses to choose from, each with its company and who is signed in.
import type { Schema } from "../../api/client";
import { Choice } from "../../ui/Choice";
import { Get } from "./Get";
import {
  HINT,
  planWords,
  PROGRAMS,
  PROVIDERS,
  reported,
  type Provider,
} from "./programs";

/** Whether a program can be asked, and with which account. */
function Hint({ id, program }: { id: Provider; program: Schema<"AIProgram"> }) {
  if (program.state !== "signed_in") return HINT[program.state];
  const account = reported(program.account);
  const plan = planWords(program.plan);
  return (
    <>
      {account ? (
        <>
          Signed in as{" "}
          <strong>
            <bdi>{account}</bdi>
          </strong>
        </>
      ) : (
        `Signed in. ${PROGRAMS[id].name} ${program.account_unanswered ? "did not say" : "does not show"} with which account`
      )}
      {plan && (
        <>
          , <bdi>{plan}</bdi>
        </>
      )}
    </>
  );
}

/** Which AI, each with its company and with how it stands, or none. */
export function AiList({
  label,
  programs,
  value,
  onPick,
  none,
  status = true,
}: {
  label: string;
  programs: Schema<"AIPrograms"> | undefined;
  /** Company searches show the account beside the permission. */
  status?: boolean;
  value: Provider | "none" | null;
  onPick: (one: Provider | "none") => void;
  /** Whether to offer none at all. */
  none?: boolean;
}) {
  const missing = PROVIDERS.filter(
    (id) => programs?.[id].state === "not_installed",
  );
  return (
    <>
      <Choice<Provider | "none">
        label={label}
        value={value}
        onChange={onPick}
        options={[
          ...PROVIDERS.filter((id) => !missing.includes(id)).map((id) => ({
            value: id,
            label: `${PROGRAMS[id].name}, by ${PROGRAMS[id].company}`,
            hint: status && programs && <Hint id={id} program={programs[id]} />,
          })),
          ...(none
            ? [
                {
                  value: "none" as const,
                  label: "No AI for now",
                  hint: "You sort new jobs yourself",
                },
              ]
            : []),
        ]}
      />
      {missing.length > 0 && (
        <div
          className="ch-acts ch-soft"
          role="group"
          aria-label={HINT.not_installed}
        >
          <span
            aria-hidden="true"
            className={missing.length > 1 ? "no-phone" : undefined}
          >
            {HINT.not_installed}
          </span>
          {missing.map((id) => (
            <Get key={id} id={id} />
          ))}
        </div>
      )}
    </>
  );
}
