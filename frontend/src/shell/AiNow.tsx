// The AI in the header: a teapot that boils while it works, what it does now,
// and a small sheet with more.
import { Fragment, useId, useRef, useState } from "react";
import { useChecks, usePlan } from "../query/shell";
import { cx } from "../ui/cx";
import { capital } from "../ui/format";
import Answers from "./Answers";
import { aiLine, aiNow, news, noNews } from "./aiWords";
import { allowedOnce } from "./needs";
import { hasLeft, inShort, openLimits, question } from "./limit";
import { LEVELS, pots } from "./plan";
import { href, useRoute } from "./router";
import { anotherWord } from "./teaWords";

/** What the AI does now, null without one, and what chai answered if that is about now. */
export function useAiNow() {
  const { checks, data, dataUpdatedAt } = useChecks();
  if (!data) return {};
  // By the time of the answer, each one draws again: the same "tomorrow" is
  // "at 18:00" after midnight.
  const now = aiNow(data, new Date(dataUpdatedAt));
  return checks ? { now, checks } : { now: now && noNews(data) };
}

type Pots = ReturnType<typeof pots>;

/** The double teapot. Fire and steam: the AI works. `plan`: what is left of its plan, the upper pot first. */
function Pot({
  film,
  plan,
  note,
}: {
  film: "work" | "rest";
  plan: Pots;
  note?: boolean;
}) {
  return (
    <span className={cx("reel pot", film)}>
      {plan.map(({ level }, at) => (
        <i
          key={at}
          style={{
            backgroundPositionX: `calc(${-8 * LEVELS.indexOf(level)} * var(--px))`,
          }}
        />
      ))}
      <img src={`/assets/art/pot/${film}.png`} alt="" />
      {note && <img className="note" src="/assets/art/pot/note.png" alt="" />}
    </span>
  );
}

/** The seconds after which another word comes: the pace of a tram. */
const WORD_STAYS = 60;

/** At work: the pot boils, and a word changes with its film, so both stop together. */
function Works({
  does,
  more,
  asks,
  plan,
}: {
  does: string;
  more?: string;
  /** `more` is a question about the plan, which comes before a word. */
  asks: boolean;
  plan: Pots;
}) {
  const [word, setWord] = useState(anotherWord);
  // The desk of one application, with its offer or its no, is no place for them.
  const plain = useRoute().id === "application" || asks;
  return (
    <span
      className="now"
      onAnimationIteration={({ elapsedTime }) => {
        if (Math.round(elapsedTime) % WORD_STAYS === 0) setWord(anotherWord());
      }}
    >
      <Pot film="work" plan={plan} />
      <span className="say">
        <span>{does}</span>
        {plain ? <small>{more}</small> : <small className="tea">{word}</small>}
      </span>
    </span>
  );
}

/** The pot beside Search. A press opens the sheet below it. */
export default function AiNow() {
  const { checks, now } = useAiNow();
  const [heard, setHeard] = useState<ReturnType<typeof news>>();
  const next = checks && now ? news(heard, checks, now) : heard;
  if (next !== heard) setHeard(next);
  // What the person allowed once can be the work of the other program.
  const program =
    checks && checks.state !== "account_changed"
      ? (allowedOnce(checks)?.program ?? checks.harness)
      : null;
  const used = usePlan(program, checks?.account);
  const sheet = useId();
  const box = useRef<HTMLDivElement>(null);
  const { id } = useRoute();
  if (!now) return null;
  const { does, more, needs, works } = now;
  // After a read that failed, the last answer is not about now.
  const plan = pots(
    used.isSuccess ? used.data : undefined,
    new Date(),
    program === checks?.harness ? checks?.plan : null,
  );
  // Beside what this program does. The sheet has the question everywhere.
  const asked =
    checks && id !== "application" && program === checks.harness
      ? inShort(checks)
      : null;
  const second = asked ?? more;
  const [upper, lower] = plan.map(({ says }) => says);
  return (
    <div className="ai-now">
      <button
        type="button"
        className="bare"
        // Also its name: the words inside change, and a screen reader hears only this.
        title={[aiLine({ ...now, more: second }), upper, lower]
          .filter(Boolean)
          .map((text) => capital(text!))
          .join(". ")}
        popoverTarget={sheet}
      >
        <span aria-hidden="true">
          {works ? (
            <Works does={does} more={second} asks={!!asked} plan={plan} />
          ) : (
            <span className={cx("now", needs && "needs")}>
              <Pot film="rest" plan={plan} note={!!needs} />
              <span className="say">
                <span>{does}</span>
                <small>{second}</small>
              </span>
            </span>
          )}
        </span>
      </button>
      <div
        // Another page closes it.
        key={id}
        ref={box}
        id={sheet}
        className="ch-menu ai-sheet"
        popover="auto"
        role="dialog"
        aria-label={does}
        tabIndex={-1}
        onBeforeToggle={({ currentTarget: box, newState }) => {
          if (newState !== "open") return;
          const { bottom, right } =
            box.previousElementSibling!.getBoundingClientRect();
          box.style.setProperty("--top", `${bottom + scrollY}px`);
          box.style.setProperty("--right", `${right}px`);
        }}
        onToggle={({ currentTarget, newState }) => {
          if (newState === "open") currentTarget.focus();
        }}
      >
        <strong>{does}</strong>
        {(needs?.why ?? more) && <p>{needs?.why ?? more}</p>}
        <p className="used">
          How much of the plan is used{upper ? "" : ": not known"}
        </p>
        {upper && <p>Top pot, {upper}</p>}
        {lower && <p>Lower pot, {lower}</p>}
        {checks &&
          openLimits(checks).map((limit) => {
            const { used, then } = question(checks, limit);
            return (
              <Fragment key={limit}>
                <p className="used">
                  {used} {then}
                  {checks.plan![limit]!.holds &&
                    hasLeft(checks) &&
                    " What you start yourself still runs."}
                </p>
                <Answers
                  checks={checks}
                  limit={limit}
                  // A second press would be about what comes next, unread.
                  onDone={() => box.current?.hidePopover()}
                  onLost={() => box.current?.focus()}
                />
              </Fragment>
            );
          })}
        <a
          href={needs?.to ?? href("settings", {}, { section: "preparation" })}
          onClick={({ currentTarget }) =>
            currentTarget.parentElement!.hidePopover()
          }
        >
          {needs?.act ?? "AI settings"}
        </a>
      </div>
      <span className="unseen" role="status">
        {next?.text}
      </span>
    </div>
  );
}
