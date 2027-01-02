// The line under the header that says how much of the AI plan is used, and asks
// whether job checks go on. chai keeps the answer, so every window knows it.
import { lazy, Suspense, useState } from "react";
import { onDevice } from "../api/client";
import { useChecks } from "../query/shell";
import { sectionOf } from "../screens/settings/shared";
import { Line } from "../ui/Frame";
import { TextButton } from "../ui/Button";
import type Buttons from "./Answers";
import { answers } from "./Broken";
import {
  answersTo,
  askedOf,
  dailyQuestion,
  dailyStop,
  onceMore,
  outcome,
  question,
  type LimitKind,
} from "./limit";
import { focusPage, pageInUse } from "./Main";
import { useRoute } from "./router";

/** In place of a button whose code did not come, as for a page. */
function LoadAgain({ className }: { className?: string }) {
  return (
    <TextButton
      className={className}
      onClick={async () => {
        if (await answers()) location.reload();
      }}
    >
      Load again
    </TextButton>
  );
}

const Answers = lazy(() =>
  import("./Answers").catch(() => ({
    default: (() => [<LoadAgain key="again" />]) satisfies typeof Buttons,
  })),
);

const DailyMore = lazy(() =>
  import("./DailyMore")
    .then(({ DailyMore }) => ({ default: DailyMore }))
    .catch(() => ({ default: () => <LoadAgain className="daily-answer" /> })),
);

/** What was asked when this page was opened. */
interface Opened {
  page: string;
  limit: LimitKind | null;
  daily: boolean;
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

  const dailyStopNow = checks?.state === "daily_limit" && checks.waiting > 0;
  if (checks && (opened?.page !== page || opened.daily !== dailyStopNow)) {
    const late = !opened && pageInUse();
    const limit = late || id === "application" ? null : askedOf(checks);
    setOpened({
      page,
      daily: dailyStopNow,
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

  if (id === "settings" && sectionOf(query.get("section")).id === "preparation")
    return null;

  if (checks && dailyStopNow) {
    const daily = checks.daily_more ?? checks.resume_at;
    const time =
      checks.resume_at && onceMore(checks.resume_at, new Date(), true);
    if (id === "application" || daily === closed) return null;
    return (
      <Line
        status={
          <>
            <strong>{dailyStop(checks)}.</strong>{" "}
            {checks.daily_more
              ? dailyQuestion(checks)
              : time && `It goes on by itself ${time}.`}
          </>
        }
      >
        {checks.daily_more && (
          <Suspense
            fallback={
              <TextButton
                className="daily-answer"
                style={{ visibility: "hidden" }}
              >
                Go on
              </TextButton>
            }
          >
            <DailyMore
              key={checks.daily_more}
              version={checks.daily_more}
              className="daily-answer"
              onLost={focusPage}
            />
          </Suspense>
        )}
        <TextButton
          onClick={() => {
            close(daily ?? undefined);
            focusPage();
          }}
        >
          Close
        </TextButton>
      </Line>
    );
  }

  if (asked && asked === closed) return null;
  return (
    <Line
      status={then}
      quiet={!!asked && (asked === opened!.heard || used !== last.used)}
    >
      {said && (
        <Suspense
          // The line measures itself when it is drawn, not when the code is there.
          fallback={answersTo(now!).map(([answer, label]) => (
            <TextButton key={answer} style={{ visibility: "hidden" }}>
              {label}
            </TextButton>
          ))}
        >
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
      {said && onDevice && (
        <TextButton
          onClick={() => {
            close(asked);
            focusPage();
          }}
        >
          Close
        </TextButton>
      )}
    </Line>
  );
}
