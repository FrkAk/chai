// The line under the header that says how much of the AI plan is used, and asks
// whether job checks go on. chai keeps the answer, so every window knows it.
import { lazy, Suspense, useLayoutEffect, useRef, useState } from "react";
import { useChecks } from "../query/shell";
import { TextButton } from "../ui/Button";
import type Buttons from "./Answers";
import { answers } from "./Broken";
import { askedOf, outcome, question, type LimitKind } from "./limit";
import { focusPage } from "./Main";
import { useRoute } from "./router";

/** In place of the buttons when their code did not come, as for a page. */
const LoadAgain: typeof Buttons = () => [
  <TextButton
    key="again"
    onClick={async () => {
      if (await answers()) location.reload();
    }}
  >
    Load again
  </TextButton>,
];

const Answers = lazy(() =>
  import("./Answers").catch(() => ({ default: LoadAgain })),
);

/** What was asked when this page was opened. */
interface Opened {
  page: string;
  limit: LimitKind | null;
  /** Whether the checks were stopped: the buttons mean something else then. */
  holds?: boolean;
  /** The last question before, which nobody needs to hear again. */
  heard?: string;
}

/**
 * It comes with a page and not while one is open, so that nothing moves under a
 * hand. A question that is settled elsewhere leaves its place to what holds
 * now. The desk of an application, with its letters, its offer or its no, is no
 * place for it. The sheet of the teapot has the question everywhere.
 */
export function PlanLine() {
  const { id, params } = useRoute();
  const { checks, failed } = useChecks();
  const [opened, setOpened] = useState<Opened>();
  const [last, setLast] = useState<{ asked?: string; used?: number | null }>(
    {},
  );
  const line = useRef<HTMLDivElement>(null);
  const height = useRef(0);
  const page = `${id}:${params.id ?? ""}`;

  if (checks && opened?.page !== page) {
    // chai can answer when somebody already types or reads on the first page.
    const late =
      !opened &&
      (!document.activeElement?.matches("body, #content") || scrollY > 0);
    const limit = late || id === "application" ? null : askedOf(checks);
    setOpened({
      page,
      limit,
      holds: limit ? checks.plan![limit]!.holds : undefined,
      heard: last.asked,
    });
  }

  const limit = opened?.page === page ? opened.limit : null;
  const now = limit && checks && askedOf(checks) && checks.plan![limit];
  const asks = now && now.asks && now.holds === opened!.holds;
  const said = asks ? question(checks!, limit!) : null;
  const then = said
    ? said.then
    : !limit
      ? null
      : checks
        ? (outcome(checks) ?? "There is nothing to decide now.")
        : failed
          ? "Chai does not answer."
          : null;
  // The same words after an answer are another question. More of the same is not.
  const asked = asks
    ? [checks!.harness, limit, now.version, now.step, now.holds].join()
    : undefined;
  const used = asks ? now.used_percent : null;
  if (asked ? asked !== last.asked : last.asked && checks && !askedOf(checks))
    setLast({ asked, used });
  // What comes back to this page was heard before.
  if (limit && !said && opened!.heard !== last.asked)
    setOpened({ ...opened!, heard: last.asked });

  // The page below stays where it is when the question gets shorter.
  useLayoutEffect(() => {
    const { style } = line.current!;
    style.minHeight = "";
    if (said) height.current = line.current!.getBoundingClientRect().height;
    else if (then) style.minHeight = `${height.current}px`;
  });
  return (
    <div ref={line} className={then ? "ch-line" : undefined}>
      {/* It stays in the page: a new region is not read aloud. */}
      <span
        role="status"
        aria-live={
          asked && (asked === opened!.heard || used !== last.used)
            ? "off"
            : "polite"
        }
      >
        {said && <strong>{said.used}</strong>} {then}
      </span>
      {said && (
        <Suspense>
          <Answers
            checks={checks!}
            limit={limit!}
            onDone={() =>
              setOpened((now) =>
                now?.page === page ? { ...now, limit: null } : now,
              )
            }
            onLost={focusPage}
          />
        </Suspense>
      )}
    </div>
  );
}
