import { useEffect, useRef, useState, type MouseEvent } from "react";
import { useMatching } from "../../query/shell";
import { onceGone } from "../../shell/Main";
import { part } from "../../shell/part";
import { href, useRoute } from "../../shell/router";
import { Trouble, Waiting } from "../../ui/Trouble";
import { isDemo, PROGRAMS, PROVIDERS } from "../ai/programs";
import { Ask } from "./Ask";
import { Running } from "./Checks";
import { useAutomation } from "./gate";
import type { Typed } from "./ModelChoice";
import { PlanNow } from "./PlanNow";
import { Recovery } from "./Recovery";
import { Used } from "./Used";
import { useChoice, useSave, useShownLogin, type Checks } from "./useYourAi";

const Allowed = part(() => import("./Allowed"), null);
const Companies = part(() => import("./Companies"), null);
const Model = part(() => import("./ModelChoice"), null);

/** The page, once it is known how the checks stand. */
function Loaded({ data, stale }: { data: Checks; stale: boolean }) {
  const review = useRoute().query.get("from") === "review";
  const recovery = useAutomation().data?.recovery;
  const [changing, setChanging] = useState(false);
  const [typed, setTyped] = useState<Typed>({});
  // What was pressed is replaced: the reading goes on at what it led to.
  const next = useRef<"stop" | "status" | "top" | null>(null);
  const top = useRef<HTMLDivElement>(null);
  /** The button that is pressed goes with what it helps with. */
  const onHelp = (event: MouseEvent) =>
    onceGone(event.currentTarget, () =>
      (
        top.current?.querySelector<HTMLElement>("[role=status][tabindex]") ??
        top.current
      )?.focus({ preventScroll: true }),
    );
  const ai = useChoice(data, stale, onHelp);
  const login = useShownLogin(
    !data.enabled && ai.same ? data.harness : null,
    data.harness ? ai.programs.data?.[data.harness] : undefined,
  );
  const saving = useSave(data, (change) => {
    // A limit that is saved leaves alone what is being chosen meanwhile.
    if (change.enabled === undefined) return;
    if (change.provider === "antigravity" && change.allowed) ai.refresh(false);
    login.reset();
    ai.pick(undefined);
    setChanging(false);
    next.current =
      change.allowed === false ? "top" : change.enabled ? "stop" : "status";
  });
  useEffect(() => {
    if (!next.current || !top.current) return;
    const place =
      next.current === "top"
        ? top.current
        : top.current.querySelector<HTMLElement>(
            next.current === "stop" ? "[data-stop]" : "[role=status]",
          );
    if (!place) return;
    next.current = null;
    place.focus({ preventScroll: true });
  });

  // An account or AI that was not allowed yet is asked for on the first page.
  const asks =
    !data.account ||
    login.moved ||
    changing ||
    data.state === "account_changed" ||
    data.state === "not_allowed" ||
    (ai.ready && !ai.same);
  const running = !!data.harness || data.enabled;
  const model = (
    <Model
      data={data}
      programs={ai.programs.data}
      saving={saving}
      typed={typed}
      setTyped={setTyped}
    />
  );
  const used = (
    <>
      <PlanNow data={data} ai={ai} stale={stale || asks} />
      <Used />
    </>
  );
  return (
    <div className="stack xl" ref={top} tabIndex={-1}>
      <Recovery on="ai" />
      {PROVIDERS.filter((id) => ai.programs.data?.[id].cleanup_warning).map(
        (id) => (
          <p role="status" key={id}>
            A conversation may still be in {PROGRAMS[id].name}’s history on this
            computer.
          </p>
        ),
      )}
      {!running && (
        <p className="lede">
          AI can read new ads and tell you which ones fit, and why. It never
          applies and never writes to anyone. Chai uses your own harness.
        </p>
      )}
      {(running || data.before_start) && (
        <Running
          key={data.harness}
          data={data}
          ai={ai}
          saving={saving}
          asks={asks}
          uses={
            <>
              {used}
              {model}
            </>
          }
          stale={stale}
          onHelp={onHelp}
          onChange={() => {
            setChanging(true);
            next.current = "top";
          }}
        />
      )}
      {data.before_start && review && (
        <a
          className="ch-link"
          href={href("setup", {}, { step: "ai", from: "review" })}
        >
          Choose a harness for job checks
        </a>
      )}
      {data.before_start && !review && (
        <a className="ch-link" href={href("setup", {}, { step: "done" })}>
          Start job checks in First steps
        </a>
      )}
      {asks && !data.before_start && !recovery && (
        <Ask
          ai={ai}
          data={data}
          saving={saving}
          onBack={
            changing
              ? () => {
                  setChanging(false);
                  ai.pick(undefined);
                  next.current = "status";
                }
              : undefined
          }
        />
      )}
      {(asks || data.before_start) && (
        <>
          {model}
          {used}
        </>
      )}
      {ai.programs.data && (
        <Allowed
          programs={ai.programs.data}
          onGone={() => top.current?.focus({ preventScroll: true })}
        />
      )}
      {ai.programs.isFetched && !isDemo(ai.programs.data) && (
        <Companies ai={ai} />
      )}
    </div>
  );
}

/** AI: which one, what it gets, and whether it checks new jobs. */
export default function YourAi() {
  // This page helps with the sign-in, after which it goes on within seconds.
  const checks = useMatching(undefined, ["starting", "pending_login"]);
  const again = {
    onRetry: () => void checks.refetch(),
    trying: checks.isFetching,
  };
  if (!checks.data)
    return checks.isError ? (
      <Trouble title="Could not load the AI settings" {...again}>
        Chai did not answer. What is on stays on, and what is off stays off.
      </Trouble>
    ) : (
      <Waiting>Loading the AI settings.</Waiting>
    );
  return (
    <>
      {checks.isError && (
        <Trouble title="Could not load how it stands now" {...again}>
          Chai did not answer. This is how it was before.
        </Trouble>
      )}
      <Loaded data={checks.data} stale={checks.isError} />
    </>
  );
}
