// Which AI gets a text this one time, for the pages that ask before they send one.
import { useRef, useState, type ReactNode } from "react";
import { ApiError, onDevice, type Schema } from "../../api/client";
import {
  afterRefusal,
  useAi,
  useCheckAi,
  usePreparation,
} from "../../query/ai";
import { useMatching } from "../../query/shell";
import { onceGone } from "../../shell/Main";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Choice } from "../../ui/Choice";
import { AT_COMPUTER, thisComputer } from "../../ui/computer";
import { firstAi } from "./firstAi";
import { Get } from "./Get";
import { Startup } from "./Startup";
import {
  chooseAi,
  DETAILS,
  HINT,
  notReady,
  planWords,
  PROGRAMS,
  PROVIDERS,
  readyOf,
  reported,
  usesOf,
  usesWords,
  type Provider,
  type Uses,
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

/**
 * The AI picked here, else the one of the first steps, else the one that may
 * check jobs, else the only one that is ready. What a person allows is what they
 * read: while a page is open, no other program, account, model or effort and no
 * new instructions of theirs take the place of what was shown first unasked.
 */
export function useWhichAi() {
  const ai = useAi(true);
  const checks = useMatching();
  const chosenFor = usePreparation();
  const look = useCheckAi();
  const [checking, setChecking] = useState(false);
  const fetching =
    checking || ai.isFetching || checks.isFetching || chosenFor.isFetching;
  // What is remembered from before may be old, so the first look has to end.
  const [looked, setLooked] = useState(false);
  if (!looked && !fetching) setLooked(true);
  const [shown, setShown] = useState<{
    provider: Provider;
    picked: boolean;
    /** As it stood on the page, if it could be asked. */
    as: (Schema<"AIProgram"> & Uses) | null;
  } | null>(null);
  // Who may check jobs has to be known first: else the wrong one is shown. An
  // answer that could not be read again may name an old account.
  const known =
    !checking && looked && checks.data && chosenFor.data && !ai.error;
  const programs = known ? ai.data : undefined;
  // A device asks none of them (`Missing` says so).
  const usable = programs && !onDevice ? readyOf(programs) : [];
  const harness = checks.data?.harness ?? null;
  const answer = firstAi();
  const first = PROVIDERS.find((id) => id === answer?.provider);
  const { chosen } = chooseAi(programs, shown?.provider ?? first ?? harness);
  const ready = usable.find((one) => one === chosen);
  /** One that can be asked, with the model and the effort it takes for this. */
  const standing = (one: Provider) => ({
    ...programs![one],
    ...usesOf(chosenFor.data!, one),
  });
  const now = ready && standing(ready);
  const picked = !!shown?.picked;
  /** It was picked in the first steps, with another account than now. */
  const another =
    !shown && now && ready === first && now.account !== answer!.account;
  /** From now on the page asks about this one, as it stands now. */
  const show = (provider: Provider, picked: boolean) =>
    setShown({
      provider,
      picked,
      as: usable.includes(provider) ? standing(provider) : null,
    });
  if (ready && !shown?.as && !another) show(ready, picked);
  const moved = another
    ? "account"
    : now && shown?.as
      ? now.account !== shown.as.account ||
        now.login_version !== shown.as.login_version
        ? "account"
        : now.adds_global_instructions !== shown.as.adds_global_instructions
          ? "instructions"
          : now.model !== shown.as.model || now.effort !== shown.as.effort
            ? "choice"
            : null
      : null;
  const provider = moved ? undefined : ready;
  return {
    pending: checking || !looked || ai.isPending || checks.isPending,
    error:
      ai.error ??
      (checks.data ? null : checks.error) ??
      (chosenFor.data ? null : chosenFor.error),
    fetching,
    refetch(error?: unknown) {
      const fresh = afterRefusal(error instanceof ApiError ? error.code : null);
      if (fresh) {
        setChecking(true);
        void fresh.finally(() => setChecking(false));
      } else void ai.refetch();
      void checks.refetch();
      void chosenFor.refetch();
    },
    programs,
    usable,
    /** The one to ask, and what is known of it. */
    provider,
    program: provider && now,
    /** The same also while it has changed and cannot be asked. */
    now,
    /** The one marked in the list. Another account has to be picked anew. */
    marked: moved === "account" ? null : chosen,
    /** The one that was chosen and cannot be asked now, or all of them. */
    missing: !usable.length ? PROVIDERS : chosen && !provider ? [chosen] : [],
    /** What of the missing one is not as it was shown, though it can be asked. */
    moved,
    /** The one that checks jobs, and the account that was allowed for it. */
    harness,
    allowed: checks.data?.account ?? null,
    picked,
    /** It was picked in the first steps, so nobody is asked again. */
    settled: !!provider && provider === first && !picked,
    pick: (one: Provider) => show(one, true),
    looking: look.isPending || ai.isFetching,
    /** Look for them again, or at what is known already to have changed. */
    look() {
      if (moved && ready) return show(ready, picked);
      if (!chosenFor.data) void chosenFor.refetch();
      look.mutate(false);
    },
  };
}
type Which = ReturnType<typeof useWhichAi>;

/** Why each of them cannot be asked, and what helps. */
export function Missing({
  ai: { missing, moved, now, programs, usable },
}: {
  ai: Which;
}) {
  if (onDevice) return <p>{AT_COMPUTER}</p>;
  if (!programs)
    return (
      <p>
        <strong>Chai could not look for them.</strong> Look again in a moment.
      </p>
    );
  const absent = missing.filter((id) => programs[id].state === "not_installed");
  const problems = missing.map((one) => {
    if (!usable.length && programs[one].state === "not_installed") return null;
    const { name } = PROGRAMS[one];
    const { what, help } =
      notReady(programs[one], one) ??
      (moved === "account"
        ? {
            what:
              one === "antigravity"
                ? DETAILS.antigravity.changed.what
                : `${name} does not show the same account any more.`,
            help:
              one === "antigravity"
                ? "Pick it again to review what starts with each run."
                : "Pick it again if chai may ask this account.",
          }
        : moved === "choice"
          ? {
              what: `Your choice for ${name} has changed.`,
              help: `It uses ${usesWords(one, now!, now)} now. Look again before you allow it.`,
            }
          : {
              what: `Your instructions for ${name} have changed.`,
              help: "Look again before you allow it.",
            });
    return (
      <p key={one}>
        <strong>{what}</strong> {help}
      </p>
    );
  });
  return (
    <>
      {problems}
      {!usable.length && absent.length > 0 && (
        <div className="ch-acts">
          {absent.map((id) => (
            <Get key={id} id={id} />
          ))}
        </div>
      )}
    </>
  );
}

/** What the page says while there is no AI to be asked. */
export function NoAi({ ai }: { ai: Which }) {
  const { usable, missing, moved, harness } = ai;
  if (!usable.length)
    return (
      <>
        <h2 className="ch-sign">Chai needs AI for this</h2>
        <p>
          Chai has none of its own. It asks a harness on {thisComputer()}, with
          the plan you already have.
        </p>
        <Missing ai={ai} />
      </>
    );
  return (
    <>
      <h2 className="ch-sign">Which AI may chai ask?</h2>
      <Missing ai={ai} />
      {!missing.length ? (
        <p>When you pick one, you see what it gets before anything is sent.</p>
      ) : (
        !moved && (
          <p>
            {missing[0] === harness &&
              `You chose ${PROGRAMS[harness].name} for the job checks. `}
            Chai asks another AI only if you pick it here.
          </p>
        )
      )}
    </>
  );
}

/**
 * The choice between the AIs, where there is one. It stays once one is picked.
 * After the first steps it opens only when the person asks for it.
 * Below it stands which model runs, and when the job checks are allowed for
 * another account.
 */
export function PickAi({ ai, label }: { ai: Which; label: string }) {
  const { provider, program, allowed } = ai;
  const [open, setOpen] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  return (
    <>
      {ai.usable.length > (provider && !ai.picked ? 1 : 0) && (
        <div ref={list}>
          {ai.settled && !open ? (
            <TextButton
              onClick={({ currentTarget }) => {
                onceGone(currentTarget, () =>
                  list.current
                    ?.querySelector<HTMLElement>("input:checked")
                    ?.focus(),
                );
                setOpen(true);
              }}
            >
              Ask another AI
            </TextButton>
          ) : (
            <AiList
              label={label}
              programs={ai.programs}
              value={ai.marked}
              onPick={(one) => one !== "none" && ai.pick(one)}
            />
          )}
        </div>
      )}
      {provider && program && (
        <p className="ch-soft">
          It uses {usesWords(provider, program, program)}.{" "}
          <a
            className="ch-link"
            href={href("settings", {}, { section: "preparation" })}
          >
            Change it in Settings
          </a>
          .
        </p>
      )}
      {provider && <Startup id={provider} program={program} />}
      {provider === ai.harness &&
        program?.account &&
        allowed &&
        allowed !== program.account && (
          <p className="ch-soft">
            Your job checks use another account:{" "}
            <strong>
              <bdi>{reported(allowed)}</bdi>
            </strong>
            .
          </p>
        )}
    </>
  );
}

/** Look for the programs again, where one of them is missing. */
export const LookAgain = ({ ai }: { ai: Which }) =>
  ai.missing.length > 0 &&
  ai.moved !== "account" && (
    <Button
      atComputer
      busy={ai.looking && "Looking"}
      onClick={({ currentTarget }) => {
        // The button goes with what was missing: reading goes on at the question.
        const around = currentTarget.closest("dialog, main");
        onceGone(currentTarget, () => {
          const question = around?.querySelector<HTMLElement>(".in .ch-sign");
          if (question) question.tabIndex = -1;
          question?.focus();
        });
        ai.look();
      }}
    >
      Look again
    </Button>
  );

/**
 * The yes to what stands above it. Of several quick clicks only the first one
 * counts: it may have been on "Look again", and have put this button there.
 */
export const AllowOnce = ({
  onClick,
  ...rest
}: {
  busy?: string | false;
  onClick: () => void;
  children: ReactNode;
}) => (
  <Button main onClick={({ detail }) => detail < 2 && onClick()} {...rest} />
);
