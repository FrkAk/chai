import { useEffect, useRef, useState } from "react";
import { usePreferences } from "../../query/preferences";
import { useAnswered } from "../../query/query";
import { useSetup } from "../../query/setup";
import { useMatching } from "../../query/shell";
import { useTitle } from "../../shell/context";
import { part } from "../../shell/part";
import { href, navigate, useRoute } from "../../shell/router";
import { Trouble, Waiting } from "../../ui/Trouble";
import { useEntries, useProfile } from "../profile/data";
import { firstAi } from "../ai/firstAi";
import { resumeStep } from "./checklist";
import { fromCv, questionOf, type FromCv } from "./fromCv";
import { aboutFrom, otherSentences, STEPS, stepOf } from "./model";
import { Quiet } from "./Quiet";
import { StepBar } from "./StepBar";

/** Where to look and its lists are needed only on that step. */
const Places = part(
  () => import("./Places"),
  <Waiting>Opening this step.</Waiting>,
);
/** Load the start controls only on the last step. */
const Open = part(
  () => import("./Open"),
  <Waiting>Opening this step.</Waiting>,
);
/** What an AI needs is loaded for its step only. */
const YourAi = part(
  () => import("./YourAi"),
  <Waiting>Opening this step.</Waiting>,
);
/** The questions about the person are loaded for their step only. */
const You = part(() => import("./You"), <Waiting>Opening this step.</Waiting>);
/** What reads a CV is loaded for this step only. */
const OldCv = part(
  () => import("./OldCv"),
  <Waiting>Opening this step.</Waiting>,
);
/** The figures are loaded for their question only. */
const Who = part(
  () => import("./Who"),
  <Waiting>Opening the figures.</Waiting>,
);
/** The news of a CV that is read meanwhile. */
const CvRead = part(() => import("./CvRead"), null);
// It takes room on a phone, so it is there before the step.
void CvRead.load().catch(() => {});

/**
 * The first steps (#setup?step=…&ask=…): AI, Your CV, You, Where to look,
 * Review.
 * They open after the password of a new chai is chosen, and again from
 * Street or the settings. Every answer is kept at once, and everything but the
 * name can be skipped. Without a step in the address the first one that is not
 * done opens, and stays: what the person does there never moves it on. Only a
 * new chai opens at the AI, and only until that question is answered.
 */
export default function Setup() {
  const { query } = useRoute();
  const setup = useSetup();
  const profile = useProfile();
  const preferences = usePreferences();
  const person = profile.data;
  const wishes = preferences.data;
  const known = !!person && !!wishes;
  const upToDate = useAnswered(profile, preferences);

  const asked = query.get("step");
  const checks = useMatching();
  const fresh =
    setup.loaded &&
    setup.empty &&
    known &&
    // How CVs are written stands there from the start.
    wishes.sections.every(
      ({ section, items }) => section === "writing" || !items.length,
    );
  const settled =
    asked !== null ||
    !!setup.error ||
    (setup.loaded && !(fresh && checks.isPending));
  const about = known ? aboutFrom(person, wishes) : undefined;
  // Without the work a new chai has nothing to go by, whatever else is there.
  const begun = about?.name && (about.work || otherSentences(wishes!));
  const answered = !checks.data || checks.data.harness || firstAi();
  const left = begun ? resumeStep(setup.items) : "about";
  const step = stepOf(asked ?? (fresh ? (answered ? "cv" : "ai") : left));
  const now = STEPS.findIndex(({ id }) => id === step);
  const entries = useEntries();
  const ask = query.get("ask");
  /** Profile as it was when the question came: nothing changes under a hand. */
  const [seen, setSeen] = useState<{ ask: string | null; cv: FromCv | null }>();
  const asks = step === "about" && known;
  // What was brought in just now may still be on its way.
  const late = !seen && (entries.isFetching || profile.isFetching);
  if (asks && entries.data && !late && seen?.ask !== ask)
    setSeen({ ask, cv: fromCv(entries.data, person.location ?? "") });
  const cv = seen?.cv ?? null;
  const question =
    asks && seen && about
      ? questionOf(
          ask,
          { ...about, place: about.place || wishes?.settings.city?.name || "" },
          !!cv,
        )
      : undefined;
  const who = step === "about" && ask === "who";
  const ready = settled && known && upToDate && (step !== "about" || !!seen);
  const error =
    (!known && (profile.isError || preferences.isError)) ||
    (asks && !entries.data && entries.isError);
  useTitle(STEPS[now].label);
  useEffect(() => {
    if (ready && (asked === null || (question && !ask)))
      navigate(
        href("setup", {}, question ? { step, ask: question } : { step }),
        { replace: true },
      );
  }, [ready, asked, step, question, ask]);

  // Each question and step begins at its field or its heading.
  const sheet = useRef<HTMLDivElement>(null);
  const place = ready ? `${step} ${who ? "who" : (question ?? "")}` : "";
  const before = useRef("");
  useEffect(() => {
    if (!place) return;
    const moved = before.current && before.current !== place;
    before.current = place;
    if (!moved) return;
    const begin = () =>
      sheet.current!.querySelector<HTMLElement>("[data-focus]") ??
      sheet.current!.querySelector<HTMLElement>("h1");
    const now = begin();
    if (now) return now.focus();
    // The code of the step is still on its way.
    const comes = new MutationObserver(() => {
      if (!begin()) return;
      comes.disconnect();
      if (document.activeElement === document.body) begin()!.focus();
    });
    comes.observe(sheet.current!, { childList: true, subtree: true });
    return () => comes.disconnect();
  }, [place]);

  return (
    <Quiet>
      <section className="ch-sheet window" aria-labelledby="first-steps">
        <div className="bar">
          <strong id="first-steps">First steps</strong>
          {ready && step !== "ai" && step !== "cv" && <CvRead step={step} />}
          <a className="ch-link" href={href("street")}>
            Go on tomorrow
          </a>
        </div>
        <div ref={sheet} className="in">
          <StepBar steps={STEPS.map(({ label }) => label)} now={now} />
          {!ready && <h1 className="unseen">First steps</h1>}
          {error ? (
            <Trouble
              title="Could not open the first steps"
              onRetry={() => {
                void profile.refetch();
                void preferences.refetch();
                void entries.refetch();
              }}
              trying={
                profile.isFetching ||
                preferences.isFetching ||
                entries.isFetching
              }
            >
              Chai did not answer. What you said so far is kept.
            </Trouble>
          ) : !ready ? (
            <Waiting>Opening the first steps.</Waiting>
          ) : who ? (
            <>
              <h1 className="ch-sign" tabIndex={-1}>
                Who walks your street?
              </h1>
              <Who withCv={!!cv} />
            </>
          ) : question ? (
            <You
              key={question}
              ask={question}
              cv={cv}
              profile={person!}
              preferences={wishes!}
            />
          ) : step === "ai" ? (
            <YourAi />
          ) : step === "jobs" ? (
            <Places city={wishes.settings.city} />
          ) : step === "cv" ? (
            <OldCv
              has={setup.items.some((item) => item.step === "cv" && item.done)}
              next={left === "cv" ? "done" : "about"}
            />
          ) : (
            <Open />
          )}
        </div>
      </section>
    </Quiet>
  );
}
