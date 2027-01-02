import {
  useRef,
  useState,
  type MouseEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { useCollection } from "../../query/collection";
import Answers from "../../shell/Answers";
import { DailyMore } from "../../shell/DailyMore";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { Input } from "../../ui/Field";
import { answersTo, OLDEST_CHECKED, openLimits } from "../../shell/limit";
import { formatDay } from "../../ui/format";
import { Over } from "../../ui/Over";
import { Code } from "../../ui/Paper";
import { GoesAndStays } from "../../ui/Sheet";
import { useSlip } from "../../ui/Slip";
import { Startup } from "../ai/Startup";
import { Get } from "../ai/Get";
import { planWords, PROGRAMS, reported, type Provider } from "../ai/programs";
import { atTime } from "../sources/waiting";
import { canStart, matchCommand, planHold, standing, usageLine } from "./ai";
import { NEW_ISSUE } from "./shared";
import { useCreateToken, useRetryMatching, useTokens } from "./queries";
import { Held, LookAgain, Problem, ProgramProblem, Sharing } from "./AiParts";
import Background from "./Background";
import type { Checks, Chosen, Saving } from "./useYourAi";

/** When chai looks for jobs again, and so when there is something to check. */
function NextJobs() {
  const next = useCollection().data?.next_run_at;
  return next
    ? `The next ones come ${atTime(next).replace(/\bat (?=\S+$)/, "at about ")}.`
    : "The next ones come when chai looks for jobs again.";
}

/** Where a problem with chai is reported. */
function Report() {
  return (
    <a className="ch-link" href={NEW_ISSUE} target="_blank" rel="noreferrer">
      Report a problem
    </a>
  );
}

/** How the checks stand, with Turn off or Turn on, and what helps. */
function Status({
  data,
  ai,
  stale,
  asks,
  saving: { save, saving },
  onHelp,
  onTurnOn,
}: {
  data: Checks;
  ai: Chosen;
  stale: boolean;
  asks: boolean;
  saving: Saving;
  onHelp: (event: MouseEvent) => void;
  onTurnOn: () => void;
}) {
  const { say } = useSlip();
  const again = useRetryMatching();
  const { lead, text, step } = standing(
    data,
    new Date(),
    data.harness ? ai.programs.data?.[data.harness] : undefined,
  );
  const daily = !stale && !data.checking && data.daily_more;
  const hold = planHold(data);
  const planMore =
    !stale &&
    !asks &&
    !data.checking &&
    hold &&
    openLimits(data).includes(hold) &&
    answersTo(data.plan![hold]!).some(([answer]) => answer === "go_on");
  const status = useRef<HTMLDivElement>(null);
  const Stop = daily || planMore ? TextButton : Button;
  const link = (id: "preferences" | "sources", name: string) => (
    <a className="ch-btn" href={href(id)}>
      {name}
    </a>
  );
  const help =
    step === "retry" ? (
      <>
        <Button
          busy={again.isPending && "Trying again"}
          onClick={(event) => {
            onHelp(event);
            again.mutate(undefined, {
              onError: (error) =>
                say({ text: `${error.message} Try again.`, stays: "refused" }),
            });
          }}
        >
          Try again
        </Button>
        {data.state === "helper_failed" && <Report />}
      </>
    ) : step === "report" ? (
      <Report />
    ) : step === "preferences" ? (
      link("preferences", "Write what I look for")
    ) : step === "sources" ? (
      link("sources", "Where jobs come from")
    ) : step === "install" ? (
      <>
        <LookAgain ai={ai} />
        <Get id={data.harness!} />
      </>
    ) : (
      step === "sign_in" && <LookAgain ai={ai} />
    );
  return (
    <div
      className={cx("ch-trouble", (step === "sign_in" || help) && "stack s")}
    >
      <div className="ch-row wrap">
        <div className="grow" role="status" tabIndex={-1} ref={status}>
          <div className="ch-lead">
            {stale ? "How it stands now is not known" : lead}
          </div>
          {!stale &&
            (text || (data.state === "nothing_waiting" && <NextJobs />))}
        </div>
        {daily && (
          <DailyMore key={daily} version={daily} main onPress={onHelp} />
        )}
        {planMore && (
          <Answers
            checks={data}
            limit={hold}
            onlyGoOn
            onLost={() => status.current?.focus({ preventScroll: true })}
          />
        )}
        <Held>
          {data.enabled ? (
            <Stop
              key={`stop ${data.version}`}
              data-stop=""
              busy={saving?.enabled === false && "Turning off"}
              onClick={() => save({ enabled: false })}
            >
              Turn off
            </Stop>
          ) : (
            !asks &&
            ai.ready && (
              <Button
                main
                key={JSON.stringify([
                  ai.chosen,
                  ai.account,
                  ai.loginVersion,
                  data.version,
                ])}
                busy={
                  saving?.enabled
                    ? "Turning on"
                    : ai.reading && "Looking who it is"
                }
                disabled={ai.unsure && !ai.reading}
                onClick={onTurnOn}
              >
                Turn on
              </Button>
            )
          )}
        </Held>
      </div>
      {step === "sign_in" && <Code>{PROGRAMS[data.harness!].signIn}</Code>}
      {help && <div className="ch-acts">{help}</div>}
    </div>
  );
}

/** The AI that has the permission, and what keeps it from working. */
function Which({
  id,
  data,
  ai,
  onChange,
}: {
  id: Provider;
  data: Checks;
  ai: Chosen;
  onChange: () => void;
}) {
  const program = ai.programs.data?.[id];
  const { name } = PROGRAMS[id];
  const plan = planWords(program?.plan ?? null);
  const state = program?.state;
  // What the checks found themselves stands in their own words above.
  const told = data.state === "pending_login" || data.state === "cli_missing";
  const problem = !told && !ai.elsewhere && state && state !== "signed_in";
  return (
    <>
      <p>
        {name}, signed in as{" "}
        <strong>
          <bdi>{reported(data.account)}</bdi>
        </strong>
        {ai.same && plan ? (
          <>
            , <bdi>{plan}.</bdi>
          </>
        ) : (
          "."
        )}{" "}
        <TextButton onClick={onChange}>Change</TextButton>
      </p>
      {problem && (
        <div className="ch-rows">
          <ProgramProblem ai={ai} id={id} state={state} />
        </div>
      )}
      {ai.programs.isError && (
        <div className="ch-rows">
          <Problem
            title={`Could not look for ${name}`}
            text="Chai did not answer. What you see is how it was before."
          >
            <LookAgain ai={ai} />
          </Problem>
        </div>
      )}
    </>
  );
}

/**
 * The line that starts the checks on the computer that has the AI, when chai
 * runs somewhere else. It holds a secret, which stays only in this part, also
 * while the checks begin to run and the line is not `needed` any more.
 */
function StartLine({ needed }: { needed: boolean }) {
  const { say } = useSlip();
  const keys = useTokens(needed);
  const create = useCreateToken();
  const made = create.data;
  if (!needed && !made) return null;
  const active = keys.data?.find(
    (key) => key.scope === "matching" && key.state === "active",
  );
  return (
    <section className="stack" aria-labelledby="server">
      <h2 className="ch-sign" id="server">
        Only if chai runs on a server
      </h2>
      <p>
        The AI is on your own computer, so it starts there. This line holds a
        secret and is shown only once.
      </p>
      {made?.token ? (
        <>
          <Code>{matchCommand(made.token, location.origin)}</Code>
          <p>
            Paste it in a terminal in your chai folder and leave the terminal
            open. The secret can only check jobs, and it works until{" "}
            {formatDay(made.expires_at)}.
          </p>
        </>
      ) : canStart(location) ? (
        <>
          {active && (
            <p>
              Your last line works until {formatDay(active.expires_at)}. A new
              one does not stop it.
            </p>
          )}
          <div className="ch-acts">
            <Button
              main
              busy={create.isPending && "Making the line"}
              onClick={() =>
                create.mutate(
                  {
                    kind: "agent",
                    scope: "matching",
                    name: "chai match",
                    expires_in_days: 90,
                  },
                  {
                    onError: () =>
                      say({
                        text: "Chai did not answer, so the line cannot be shown. Look under “Connections” whether its key is there before you make another.",
                        stays: "refused",
                      }),
                  },
                )
              }
            >
              {active ? "Make a new line" : "Make the line"}
            </Button>
          </div>
        </>
      ) : (
        <p>
          <strong>This address is not safe for a secret.</strong> Open chai with
          https, or on the computer where it runs, to get the line.
        </p>
      )}
    </section>
  );
}

/** What a CV sends, for which chai asks each time. */
function PaperSharing({ id, onClose }: { id: Provider; onClose: () => void }) {
  return (
    <Over title="What a CV sends" onClose={onClose}>
      <p>
        Chai asks you each time before {PROGRAMS[id].name} puts one together.
      </p>
      <GoesAndStays
        to={PROGRAMS[id].company}
        goes={[
          "The job ad",
          "Your checked facts, in the language of the CV",
          "What stands under “What I am” in Profile",
          "Your wish, if you write one",
        ]}
        stays={[
          "Your name, email, phone and links from your profile",
          "Facts you have hidden",
          "Your notes",
        ]}
      />
      <p>Facts marked “Ask first” go only if you say so for that one CV.</p>
      <p>
        For an old CV, chai finds your name and contact details here. You can
        take more out of the text before you let AI read it.
      </p>
    </Over>
  );
}

/** How many checks a day. */
function Limits({
  used,
  form,
  limit,
  dirty,
  busy,
  onType,
  onUndo,
  onSave,
}: {
  used?: number;
  form: RefObject<HTMLFormElement | null>;
  limit: string;
  /** Something is typed and not saved yet. */
  dirty: boolean;
  busy: boolean;
  onType: (limit: string) => void;
  onUndo: () => void;
  onSave: () => void;
}) {
  return (
    <section aria-labelledby="most">
      <form
        ref={form}
        className="stack"
        onSubmit={(event) => {
          event.preventDefault();
          onSave();
        }}
      >
        <h2 className="ch-sign" id="most">
          At most
        </h2>
        <div className="ch-date">
          <Input
            className="y"
            type="number"
            aria-label="Checks a day"
            min={1}
            max={5000}
            required
            readOnly={busy}
            value={limit}
            onChange={({ target }) => onType(target.value)}
          />{" "}
          checks a day
        </div>
        <p className="ch-soft">
          {used !== undefined && `${usageLine(used)} `}
          Checking a job again after the ad or your wishes change uses another
          check. You can let checks go on at the daily limit, or ask for one job
          to be checked. All checks count against your plan.
        </p>
        <p className="ch-soft">
          Chai skips ads older than {OLDEST_CHECKED}&nbsp;days during automatic
          checks.
        </p>
        {dirty && (
          <div className="ch-acts">
            <Button type="submit" busy={busy && "Saving"}>
              Save
            </Button>
            <TextButton onClick={onUndo}>Leave it as it was</TextButton>
          </div>
        )}
      </form>
    </section>
  );
}

/** The checks that have a permission: how they stand, and their limits. */
export function Running({
  data,
  ai,
  saving,
  asks,
  uses,
  stale,
  onHelp,
  onChange,
}: {
  data: Checks;
  ai: Chosen;
  saving: Saving;
  /** Which AI and what it gets is asked below. */
  asks: boolean;
  /** What it used so far, and the choice of model and effort. */
  uses: ReactNode;
  stale: boolean;
  /** Something is being put right, and its button can go with it. */
  onHelp: (event: MouseEvent) => void;
  onChange: () => void;
}) {
  const { harness } = data;
  const [typed, setTyped] = useState<string>();
  const [papers, setPapers] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const limit = typed ?? String(data.daily_limit);
  /** What is typed goes along, unless it cannot be right. */
  function save(change: Parameters<Saving["save"]>[0]) {
    if (form.current?.reportValidity() === false) return;
    saving.save({ ...change, daily_limit: Number(limit) }, () =>
      setTyped(undefined),
    );
  }
  const limits = (
    <Limits
      used={stale ? undefined : data.used_today}
      form={form}
      limit={limit}
      dirty={limit !== String(data.daily_limit)}
      busy={!!saving.saving}
      onType={setTyped}
      onUndo={() => setTyped(undefined)}
      onSave={() => save({})}
    />
  );
  if (data.before_start) return limits;
  const given = !asks && harness;
  /** Whether the permission covers a check: it needs the background too. */
  const covers = harness && data.background;
  return (
    <>
      {given && !data.enabled && ai.ready && (
        <Startup id={given} program={ai.programs.data?.[given]} />
      )}
      <Status
        data={data}
        ai={ai}
        stale={stale}
        asks={asks}
        saving={saving}
        onHelp={onHelp}
        onTurnOn={() =>
          save({
            enabled: true,
            allowed: true,
            provider: harness,
            account: ai.account,
            login_version: ai.loginVersion,
          })
        }
      />
      {asks && covers && data.state !== "account_changed" && (
        <p>
          Allowed now: {PROGRAMS[harness].name} for{" "}
          <strong>
            <bdi>{reported(data.account)}</bdi>
          </strong>
          .
        </p>
      )}
      {given && <Which id={given} data={data} ai={ai} onChange={onChange} />}
      {harness && <StartLine needed={!asks && data.state === "no_runner"} />}
      {given && (
        <>
          {uses}
          <section className="stack" aria-labelledby="gets">
            <h2 className="ch-sign" id="gets">
              What it gets
            </h2>
            <Sharing id={given} ai={ai} />
            <Held className="ch-acts">
              <Button
                key={`back ${data.version}`}
                busy={saving.saving?.allowed === false && "Taking back"}
                onClick={() => saving.save({ allowed: false, enabled: false })}
              >
                Take back permission
              </Button>
            </Held>
          </section>
          {covers && <Background id={given} data={data} />}
          {limits}
          <div className="ch-row wrap last">
            <span className="grow">
              Putting a CV together asks for its own permission.
            </span>
            <TextButton onClick={() => setPapers(true)}>
              What that sends
            </TextButton>
          </div>
          {papers && (
            <PaperSharing id={given} onClose={() => setPapers(false)} />
          )}
        </>
      )}
    </>
  );
}
