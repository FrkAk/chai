import { useState, type FormEvent, type MouseEvent } from "react";
import { onDevice } from "../../api/client";
import { usePreparation } from "../../query/ai";
import { useMatching } from "../../query/shell";
import { onceGone } from "../../shell/Main";
import { href, navigate, useRoute } from "../../shell/router";
import { Button } from "../../ui/Button";
import { thisComputer } from "../../ui/computer";
import { Trouble, Waiting } from "../../ui/Trouble";
import { firstAi, keepFirstAi } from "../ai/firstAi";
import {
  problemOf,
  PROGRAMS,
  PROVIDERS,
  isDemo,
  usesOf,
  usesWords,
  type Provider,
} from "../ai/programs";
import { AllowHarness } from "../ai/AllowHarness";
import { AiList } from "../ai/WhichAi";
import { Problem } from "../settings/AiParts";
import { NoneHere, Problems } from "../settings/Ask";
import { useChoice, type Checks } from "../settings/useYourAi";

/** Keep the choice for the next pages and return to the review or go on to the CV. */
function goOn(
  provider: Provider | "none" | null,
  account: string | null,
  review = false,
) {
  keepFirstAi({ provider, account });
  navigate(
    href("setup", {}, review ? { step: "done", part: "ai" } : { step: "cv" }),
  );
}

/** The help that was pressed is gone: reading goes on at the question. */
const toQuestion = ({ currentTarget }: MouseEvent) =>
  onceGone(currentTarget, () =>
    document.querySelector<HTMLElement>(".first h1")?.focus(),
  );

/** The question, once it is known how the checks stand. */
function Asked({ data, stale }: { data: Checks; stale: boolean }) {
  const review = useRoute().query.get("from") === "review";
  const rest = usePreparation();
  const before = firstAi()?.provider;
  const ai = useChoice(
    data,
    stale,
    toQuestion,
    // Without an AI is no answer where one was allowed since then.
    (before === "none" && data.harness ? null : before) ?? undefined,
  );
  const [tried, setTried] = useState(false);
  const found = ai.programs.data;
  const demo = isDemo(found);
  /** Whether there is one to choose at all. */
  const some = !!found && !demo && (!ai.elsewhere || !!data.harness);
  const id = some && ai.ready ? ai.chosen : null;
  const sameModel =
    id === "antigravity" &&
    rest.data &&
    usesOf(data, id).model === usesOf(rest.data, id).model;

  const asks = id && !found![id].permission?.current;
  const next = () => goOn(ai.chosen, id && found![id].account, review);

  /** Keep what was picked and go on. */
  function submit(event: FormEvent) {
    event.preventDefault();
    if (asks) return;
    if (!found) return goOn(null, null, review);
    if (!some || ai.none) return goOn("none", null, review);
    setTried(true);
    if (!ai.chosen) return;
    next();
  }
  return (
    <form className="contents" noValidate onSubmit={submit}>
      {!found && !ai.programs.isError ? (
        <Waiting>{`Looking for the AI on ${thisComputer()}.`}</Waiting>
      ) : !found ? (
        <Trouble
          title="Could not see which AI is here"
          onRetry={ai.look}
          trying={ai.reading}
        >
          Chai did not answer. Nothing is sent.
        </Trouble>
      ) : demo ? (
        <Problem {...problemOf(PROVIDERS[0], "demo")} />
      ) : !some ? (
        <NoneHere ai={ai} />
      ) : (
        <div className="stack s">
          <AiList
            label="AI"
            programs={found}
            value={ai.none ? "none" : ai.chosen}
            onPick={ai.pick}
            none={!data.harness}
          />
          {id && (
            <p>
              {PROGRAMS[id].name} uses{" "}
              {usesWords(id, usesOf(data, id), found[id])} for job checks
              {sameModel && " and everything else"}.{" "}
              {!sameModel &&
                rest.data &&
                `For everything else it uses ${usesWords(id, usesOf(rest.data, id), found[id])}. `}
              {!onDevice &&
                `You can change the model${id === "antigravity" ? "" : " and effort"} any time in Settings under AI.`}
            </p>
          )}
          {tried && !ai.none && !ai.chosen && (
            <p role="alert">
              <strong>Pick one first.</strong> Chai works without an AI, too.
            </p>
          )}
        </div>
      )}
      {some && !id && <Problems ai={ai} />}
      {id && (
        <p>
          {data.enabled && ai.same ? (
            <>
              <strong>{PROGRAMS[id].name} may check new jobs already.</strong>{" "}
              You can turn it off any time in{" "}
              <a
                className="ch-link"
                href={href("settings", {}, { section: "preparation" })}
              >
                Settings
              </a>
              .
            </>
          ) : (
            <>
              <strong>This sends nothing yet.</strong>
              {!onDevice &&
                " Job checks start at the end, when you press Start."}
            </>
          )}
        </p>
      )}
      {asks ? (
        <AllowHarness
          key={id}
          id={id}
          program={found![id]}
          onAllowed={next}
          onNotNow={next}
        />
      ) : (
        <div className="foot">
          <span />
          <Button main type="submit">
            {!found || (some && !ai.none) ? "Go on" : "Go on without an AI"}
          </Button>
        </div>
      )}
    </form>
  );
}

/** The first step: which AI chai may ask. It works without one. */
export default function YourAi() {
  const { data, isError } = useMatching();
  return (
    <>
      <div className="stack s">
        <h1 className="ch-sign" tabIndex={-1}>
          Which AI may chai ask?
        </h1>
        <p>Chai has no AI of its own. It uses a harness on {thisComputer()}.</p>
      </div>
      {data ? (
        <Asked data={data} stale={isError} />
      ) : isError ? (
        <>
          <Trouble short="Chai did not answer.">
            Nothing is sent. You can choose an AI later in Settings.
          </Trouble>
          <div className="foot">
            <span />
            <Button main onClick={() => goOn(null, null)}>
              Go on
            </Button>
          </div>
        </>
      ) : (
        <Waiting>{`Looking for the AI on ${thisComputer()}.`}</Waiting>
      )}
    </>
  );
}
