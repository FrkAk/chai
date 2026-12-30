// The line under the header that says how much of the AI plan is used, and asks
// whether job checks go on. chai keeps the answer, so every window knows it.
import { lazy, Suspense, useState } from "react";
import { useChecks } from "../query/shell";
import { sectionOf } from "../screens/settings/model";
import { Line } from "../ui/Frame";
import { TextButton } from "../ui/Button";
import { DailyMore } from "./DailyMore";
import type Buttons from "./Answers";
import { answers } from "./Broken";
import {
  askedOf,
  dailyQuestion,
  dailyStop,
  outcome,
  question,
  type LimitKind,
} from "./limit";
import { focusPage, pageInUse } from "./Main";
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
  const { id, params, query } = useRoute();
  const { checks, failed } = useChecks();
  const [closed, close] = useState<string>();
  const [opened, setOpened] = useState<Opened>();
  const [last, setLast] = useState<{ asked?: string; used?: number | null }>(
    {},
  );
  const page = `${id}:${params.id ?? ""}`;

  if (checks && opened?.page !== page) {
    const late = !opened && pageInUse();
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
  const then = said ? (
    <>
      <strong>{said.used}</strong> {said.then}
    </>
  ) : !limit ? null : checks ? (
    (outcome(checks) ?? "There is nothing to decide now.")
  ) : failed ? (
    "Chai does not answer."
  ) : null;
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

  const daily = checks?.daily_more;
  if (checks && daily) {
    if (
      id === "application" ||
      (id === "settings" &&
        sectionOf(query.get("section")).id === "preparation") ||
      daily === closed
    )
      return null;
    return (
      <Line
        status={
          <>
            <strong>{dailyStop(checks)}.</strong> {dailyQuestion(checks)}
          </>
        }
      >
        <DailyMore key={daily} version={daily} onLost={focusPage} />
        <TextButton
          onClick={() => {
            close(daily);
            focusPage();
          }}
        >
          Close
        </TextButton>
      </Line>
    );
  }

  return (
    <Line
      status={then}
      quiet={!!asked && (asked === opened!.heard || used !== last.used)}
    >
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
    </Line>
  );
}
