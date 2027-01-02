import { useEffect, useRef, useState, type MouseEvent } from "react";
import { onDevice } from "../../api/client";
import { useMatching } from "../../query/shell";
import { onceGone } from "../../shell/Main";
import { part } from "../../shell/part";
import { href, useRoute } from "../../shell/router";
import { thisComputer } from "../../ui/computer";
import { Trouble, Waiting } from "../../ui/Trouble";
import { isDemo, PROGRAMS, PROVIDERS } from "../ai/programs";
import { Ask } from "./Ask";
import { Running } from "./Checks";
import { useAutomation } from "./gate";
import type { Typed } from "./ModelChoice";
import { PlanNow } from "./PlanNow";
import { Recovery } from "./Recovery";
import { useChoice, useSave, type Checks } from "./useYourAi";

const Allowed = part(() => import("./Allowed"), null);
const Companies = part(() => import("./Companies"), null);
const Model = part(() => import("./ModelChoice"), null);
const Used = part(() => import("./Used"), null);

/** The page, once it is known how the checks stand. */
function Loaded({ data, stale }: { data: Checks; stale: boolean }) {
  const review = useRoute().query.get("from") === "review";
  const recovery = useAutomation().data?.recovery;
  const [changing, setChanging] = useState(false);
  const [typed, setTyped] = useState<Typed>({});
  // What was pressed is replaced: the reading goes on at what it led to, named
  // by its selector. Empty is the top.
  const next = useRef<string | null>(null);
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
  const saving = useSave(data, (change) => {
    // A limit that is saved leaves alone what is being chosen meanwhile.
    if (change.enabled === undefined) return;
    ai.pick(undefined);
    setChanging(false);
    // The switch from before the answer can still stand there for a moment.
    next.current = `[aria-labelledby=check-new][aria-checked=${change.enabled}]`;
  });
  useEffect(() => {
    if (next.current === null || !top.current) return;
    const place = next.current
      ? top.current.querySelector<HTMLElement>(next.current)
      : top.current;
    if (!place) return;
    next.current = null;
    place.focus({ preventScroll: true });
  });

  // Which AI it is stands on the first page.
  const asks = !data.account || changing;
  const running = !!data.harness || data.enabled;
  const model = !onDevice && (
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
      <PlanNow data={data} ai={ai} stale={stale || asks || !ai.same} />
      <Used />
    </>
  );
  return (
    <div className="stack xl" ref={top} tabIndex={-1}>
      <Recovery on="ai" />
      {PROVIDERS.filter((id) => ai.programs.data?.[id].cleanup_warning).map(
        (id) => (
          <p role="status" key={id}>
            A conversation may still be in {PROGRAMS[id].name}’s history on{" "}
            {thisComputer()}.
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
            next.current = "";
          }}
        />
      )}
      {data.before_start && review && !onDevice && (
        <a
          className="ch-link"
          href={href("setup", {}, { step: "ai", from: "review" })}
        >
          Choose a harness for job checks
        </a>
      )}
      {data.before_start && !review && !onDevice && (
        <a className="ch-link" href={href("setup", {}, { step: "done" })}>
          Start job checks in First steps
        </a>
      )}
      {asks && !data.before_start && !recovery && !onDevice && (
        <Ask
          ai={ai}
          data={data}
          saving={saving}
          onBack={
            changing
              ? () => {
                  setChanging(false);
                  ai.pick(undefined);
                  next.current = "[role=status]";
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
      {onDevice && (
        <p>
          You choose the harness, its model and the daily limit on the computer
          chai runs on.
        </p>
      )}
      {ai.programs.data && !onDevice && (
        <Allowed
          programs={ai.programs.data}
          asked={ai.chosen}
          onGone={() => top.current?.focus({ preventScroll: true })}
        />
      )}
      {ai.programs.isFetched && !isDemo(ai.programs.data) && !onDevice && (
        <Companies programs={ai.programs.data} />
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
