import type { useSetup } from "../../query/setup";
import { href } from "../../shell/router";
import { TextButton } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { Lamp, Mark } from "../../ui/Marks";
import {
  deskHref,
  languageOf,
  lineHref,
  nameOf,
  nextInFull,
  standOf,
  statusWords,
  type ApplicationRow,
} from "../applications/words";
import type { SetupStep } from "../setup/checklist";
import { useHasBrief } from "./data";
import { standsWords, type Thing } from "./model";
import { Part } from "./Part";

/** What needs the person today. The first one is the main button. */
export function Things({ things }: { things: Thing[] }) {
  return (
    <div className="ch-rows things">
      {things.map(({ title, text, action, href }, index) => (
        <div key={`${title} ${href}`} className="ch-row">
          <div className="grow">
            <strong>{title}</strong>
            <br />
            {text}
          </div>
          <a
            className={cx("ch-btn", !index && "main")}
            href={href}
            aria-label={`${action}: ${title}`}
          >
            {action}
          </a>
        </div>
      ))}
    </div>
  );
}

/** The three first steps: the name, the button that does it, and what for. */
const STEPS: Record<SetupStep, { name: string; action: string; why: string }> =
  {
    about: {
      name: "What you look for",
      action: "Say what I look for",
      why: "Say what you look for, and chai can tell you which jobs fit.",
    },
    jobs: {
      name: "Where to look",
      action: "Choose where chai looks",
      why: "Chai then looks there for new jobs by itself, as long as it runs.",
    },
    cv: {
      name: "Your CV",
      action: "Add my CV",
      why: "Bring an old CV and choose what to add to your profile.",
    },
  };

/** Before the first application: the steps that are left, and the next one. */
export function FirstSteps({
  setup: { items, done, total },
  reviewing,
}: {
  setup: ReturnType<typeof useSetup>;
  reviewing: boolean;
}) {
  const [now, later] = items.filter((item) => !item.done);
  const to = (step: SetupStep) => href("setup", {}, { step });
  return (
    <>
      <ol className="ch-steps">
        {items.map((item) => (
          <li
            key={item.step}
            className={cx(item.done && "done", item === now && "now")}
            aria-current={item === now ? "step" : undefined}
          >
            {STEPS[item.step].name}
            {item.done && <span className="unseen">, done</span>}
          </li>
        ))}
      </ol>
      <p>
        <strong>
          {done} of {total} done.
        </strong>{" "}
        {STEPS[now.step].why}
      </p>
      <div className="ch-acts">
        <a
          className={reviewing ? "ch-link" : "ch-btn main"}
          href={to(now.step)}
        >
          {STEPS[now.step].action}
        </a>
        {later && (
          <a className="ch-link" href={to(later.step)}>
            First {STEPS[later.step].action[0].toLowerCase()}
            {STEPS[later.step].action.slice(1)}
          </a>
        )}
      </div>
    </>
  );
}

/** The status of an open application: a lamp, a stamp or plain words. */
export function Status({ app }: { app: ApplicationRow }) {
  const stage = standOf(app);
  if (stage === "ready") return <Lamp>Ready</Lamp>;
  if (stage === "shortlisted") return <span>{statusWords(app)}</span>;
  return <Mark is={stage} />;
}

/** The building the person went to: what stands there and the way to its desk. */
export function Picked({
  app,
  onBack,
}: {
  app: ApplicationRow;
  onBack: () => void;
}) {
  const brief = useHasBrief(app);
  const next = nextInFull(app);
  const lang = languageOf(app);
  const { title, location } = app.job;
  return (
    <Part
      note
      sign={nameOf(app)}
      lang={lang}
      end={<TextButton onClick={onBack}>Back to today</TextButton>}
    >
      <div lang={lang}>
        {[title || "A job without a title", location]
          .filter(Boolean)
          .map((words) => `${String(words).replace(/\.$/, "")}.`)
          .join(" ")}
      </div>
      <div className="ch-row stands">
        {app.stage !== "closed" && <Status app={app} />}
        <strong>{standsWords(app)}</strong>
      </div>
      {next && <div className="ch-lead">{next}</div>}
      <div className="ch-acts">
        {brief && (
          <a className="ch-btn main" href={deskHref(app.id)}>
            Read the brief
          </a>
        )}
        <a className={cx("ch-btn", !brief && "main")} href={lineHref(app)}>
          Open Desk
        </a>
      </div>
    </Part>
  );
}
