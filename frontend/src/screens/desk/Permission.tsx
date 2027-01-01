import { Fragment, useCallback, useRef, useState } from "react";
import { usePreviewText } from "../../query/ai";
import type { Schema } from "../../api/client";
import { href, navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { dropSent, peekDraft } from "../../ui/drafts";
import { Check, Field, Input, Textarea } from "../../ui/Field";
import { Fields } from "../../ui/Fields";
import { Fold } from "../../ui/Fold";
import { inert, plural } from "../../ui/format";
import { languageLabel } from "../../ui/languages";
import { Over } from "../../ui/Over";
import { GoesAndStays } from "../../ui/Sheet";
import { Trouble, Waiting } from "../../ui/Trouble";
import { useTyped, useWaysOut } from "../applications/Asking";
import type { Application } from "../applications/data";
import { refusal } from "../applications/words";
import { usePreview, useRun, useStart, waitingIn, type Answers } from "./cv";
import { useEntries } from "../profile/data";
import { planWords, PROGRAMS } from "../ai/programs";
import { AllowOnce, LookAgain, NoAi, PickAi, useWhichAi } from "../ai/WhichAi";
import { BLOCKED, leftOut, startRefused } from "./cvWords";
import { lookAt } from "./where";

/** What a fact says, as the person reads it before saying that it may go. */
const wordsOf = ({ title, organization, lines }: Schema<"CVAsk">) =>
  JSON.stringify([title, organization, lines]);

const WISH_MAX = 500;

/**
 * May chai send this? Who gets what, in the words that are sent. It holds
 * for one time only.
 */
export default function Permission({
  app,
  onClose,
}: {
  app: Application;
  onClose: () => void;
}) {
  const ai = useWhichAi();
  const profile = useEntries("language");
  const [look, setLook] = useState<Schema<"Look">>();
  const [photo, setPhoto] = useState<boolean>();
  const [picked, pick] = useState<string>();
  const [other, type] = useState("");
  const names = profile.data ?? [];
  const custom = !names.length || picked === "";
  const choice = custom ? other : names.find(({ id }) => id === picked)?.title;
  const language = choice?.trim() ? choice : undefined;
  // What may be sent although it asks first, with the words that were read.
  const [allowed, setAllowed] = useState<Record<string, string>>({});
  // Other words have another digest: a yes never goes over to them.
  const [answers, setAnswers] = useState<Answers>({});
  const { typed, set, ...typing } = useTyped(
    `cv-${app.id}`,
    { wish: "" },
    () => {},
  );
  // Whether the person closed this or went to another page since they allowed it.
  const left = useRef(false);
  const { leave, noRoom } = useWaysOut(typing, () => {
    left.current = true;
    onClose();
  });
  const { data: run } = useRun(app.id);
  const { wish } = typed;
  const ask = Object.keys(allowed);
  const settledWish = usePreviewText(wish);
  const settledLanguage = usePreviewText(custom ? (language ?? null) : null);
  const preview = usePreview(
    app.id,
    custom ? (settledLanguage ?? undefined) : language,
    ask,
    settledWish,
    answers,
    look,
    photo,
  );
  const goes = useRef<HTMLUListElement>(null);
  const [outOfSight, setOutOfSight] = useState(false);
  /** Follow the list as the sheet scrolls or changes size. */
  const watch = useCallback((foot: HTMLDivElement | null) => {
    if (!foot) return;
    const dialog = foot.closest("dialog")!;
    /** On a phone the footer covers the bottom of the window. */
    const check = () => {
      const { top, bottom } = goes.current!.getBoundingClientRect();
      const edge = Math.min(
        dialog.clientHeight,
        foot.getBoundingClientRect().top,
      );
      setOutOfSight(bottom <= 0 || top >= edge);
    };
    check();
    const size = new ResizeObserver(check);
    size.observe(dialog);
    size.observe(foot.parentElement!);
    dialog.addEventListener("scroll", check);
    return () => {
      size.disconnect();
      dialog.removeEventListener("scroll", check);
    };
  }, []);
  const start = useStart(app.id);
  const shown = preview.data;
  // Other words need another yes.
  const changed = (shown?.ask ?? []).filter(
    (fact) => fact.id in allowed && allowed[fact.id] !== wordsOf(fact),
  );
  if (changed.length)
    setAllowed(
      Object.fromEntries(
        Object.entries(allowed).filter(
          ([id]) => !changed.some((fact) => fact.id === id),
        ),
      ),
    );
  const { provider, program } = ai;
  // It keeps its place and the focus when one is picked.
  const who = <PickAi key="who" ai={ai} label="Who puts it together" />;

  /** Start it, and go to the new CV with whoever still waits for it here. */
  function allow(body: Parameters<typeof start.mutateAsync>[0]) {
    const sent = peekDraft(typing.draft, { was: typed, typed });
    left.current = false;
    window.addEventListener("popstate", () => (left.current = true), {
      once: true,
    });
    start.mutateAsync(body).then(
      () => {
        dropSent(typing.draft, sent);
        // The desk below may have made way for the new CV already.
        if (left.current) return;
        onClose();
        navigate(lookAt(app.id, "writing"));
      },
      // What is shown now is not what would be sent any more.
      (error) => {
        void preview.refetch();
        ai.refetch(error);
      },
    );
  }

  const choices = shown && (
    <Fragment key="choices">
      {shown.ask.length > 0 && (
        <div className="stack s">
          <p>
            <strong>
              {plural(shown.ask.length, "fact")}{" "}
              {shown.ask.length === 1 ? "is" : "are"} marked “Ask first”:
            </strong>
          </p>
          {shown.ask.map((fact) => (
            <Check
              key={fact.id}
              checked={fact.id in allowed}
              onChange={(event) => {
                const { [fact.id]: _, ...rest } = allowed;
                setAllowed(
                  event.target.checked
                    ? { ...rest, [fact.id]: wordsOf(fact) }
                    : rest,
                );
              }}
            >
              <strong>
                {[fact.title, fact.organization].filter(Boolean).join(", ")}
              </strong>{" "}
              {fact.lines.map((line) => `“${line}”`).join(" ")} Send it too,
              only this time
            </Check>
          ))}
        </div>
      )}
    </Fragment>
  );

  let inside;
  if (!language)
    inside = (
      <div className="foot">
        <TextButton onClick={leave}>Not now</TextButton>
        <Button main disabled>
          Allow and make it
        </Button>
      </div>
    );
  else if (shown?.blocked) {
    const { what, help } = BLOCKED[shown.blocked];
    const canChoose = shown.blocked === "no_selected_heading";
    inside = (
      <>
        <Trouble short={what}>{help}</Trouble>
        {canChoose && choices}
        <div className="foot">
          <TextButton onClick={leave}>Not now</TextButton>
          {canChoose && (
            <Button main disabled>
              Allow and make it
            </Button>
          )}
          {(shown.blocked === "no_facts" ||
            shown.blocked === "unsupported_text") && (
            <a className="ch-btn main" href={href("profile")}>
              Open Profile
            </a>
          )}
        </div>
      </>
    );
  } else if (preview.error || ai.error)
    inside = (
      <Trouble
        title="Chai could not get this ready"
        onRetry={() => {
          void preview.refetch();
          ai.refetch();
        }}
        trying={preview.isFetching || ai.fetching}
      >
        {refusal(preview.error ?? ai.error)} Nothing was sent.
      </Trouble>
    );
  else if (!shown || !ai.programs) inside = <Waiting>Getting it ready</Waiting>;
  else if (!provider || !program)
    inside = (
      <>
        <NoAi ai={ai} />
        {who}
        <div className="foot">
          <TextButton onClick={leave}>Not now</TextButton>
          <LookAgain ai={ai} />
        </div>
      </>
    );
  else {
    const { name, company } = PROGRAMS[provider];
    const inShort = shown.in_short.map(
      ({ digest, title, organization, text, agreed }, index) => ({
        agreed,
        goes: answers[digest] ?? agreed,
        tick: (
          <Check
            key={index}
            checked={answers[digest] ?? agreed}
            onChange={(event) =>
              setAnswers({ ...answers, [digest]: event.target.checked })
            }
          >
            <strong>{[title, organization].filter(Boolean).join(", ")}</strong>{" "}
            “{text}”
          </Check>
        ),
      }),
    );
    const unread = inShort.filter(({ agreed }) => !agreed);
    const read = inShort.filter(({ agreed }) => agreed);
    const refused =
      start.error && startRefused(start.error, start.variables.provider);
    inside = (
      <>
        <h2 className="ch-sign">May chai send this to {company}?</h2>
        <p>
          {name} writes the CV from your profile
          {program.account ? (
            <>
              , signed in as <strong className="any">{program.account}</strong>
              {program.plan && `, ${planWords(program.plan)}`}. If that is an
              account from your employer, they may be able to see it.
            </>
          ) : (
            `. ${name} does not show which account is signed in. If it is one from your employer, they may be able to see it.`
          )}
          {program.adds_global_instructions &&
            ` ${name} also sends the instructions you wrote for all its work.`}
        </p>
        {who}
        <GoesAndStays
          goesRef={goes}
          to={company}
          goes={[
            "The job ad",
            "Your checked facts",
            "What stands under “What I am” in Profile",
            ...(inShort.some(({ goes }) => goes)
              ? ["What you wrote under “In short”, where it has a tick"]
              : []),
            "Your Writing rules for all papers and for the CV",
            "Your wish, if you write one",
            ...(program.adds_global_instructions
              ? [`The instructions you wrote for all ${name} work`]
              : []),
          ]}
          stays={[
            ...(shown.with_photo ? ["Your photo"] : []),
            "Your name, email, phone and links from your profile",
            "Facts you have hidden",
            "Your notes",
          ]}
        />
        <p>
          {name} gets one question and writes the whole CV for this job. You
          then read it line by line, with your facts behind each line, and
          change what you want. You decide.
        </p>
        <p>
          Chai removes contact details it finds in your words. A name like Will
          can disappear from a sentence too. Check the text below for other
          names and addresses.
        </p>
        {choices}
        {unread.length > 0 && (
          <div className="stack s">
            <p>
              <strong>
                What you wrote under “In short” in Profile often says best what
                you did.
              </strong>{" "}
              Tick what {name} may read. A line in your CV can say what stands
              there. Chai remembers a tick for your next CVs until you change
              the text.
            </p>
            {unread.map(({ tick }) => tick)}
          </div>
        )}
        {read.length > 0 && (
          <Fold title="What you wrote under “In short”">
            <div className="stack s">{read.map(({ tick }) => tick)}</div>
          </Fold>
        )}
        <Fields busy={start.isPending}>
          <Fold title="A wish for this CV" open={typing.changed}>
            <Field
              label="Is there something it should bring forward?"
              hint="For example: my work with customers. You do not have to."
            >
              <Textarea
                rows={2}
                maxLength={WISH_MAX}
                value={wish}
                onChange={(event) => set({ wish: event.target.value })}
              />
            </Field>
          </Fold>
        </Fields>
        <Fold title="Show the text chai sends">
          <div
            className="desk-sent"
            tabIndex={0}
            role="group"
            aria-label="The text chai sends"
          >
            {shown.language === language
              ? inert(shown.sent)
              : "Getting it ready"}
          </div>
        </Fold>
        {refused && <Trouble short={refused.what}>{refused.help}</Trouble>}
        <div className="foot" ref={watch}>
          <TextButton onClick={leave}>Not now</TextButton>
          {outOfSight && !waitingIn(run) && (
            <TextButton
              onClick={() => {
                goes.current!.parentElement!.scrollIntoView({ block: "start" });
                goes.current!.focus({ preventScroll: true });
              }}
            >
              See what goes
            </TextButton>
          )}
          {waitingIn(run) ? (
            // Another start would throw away the one that waits.
            <a
              className="ch-btn main"
              href={lookAt(app.id, "writing")}
              onClick={leave}
            >
              Look at the new version first
            </a>
          ) : (
            <AllowOnce
              busy={
                (start.isPending && "Starting") ||
                ((shown.language !== language ||
                  preview.isFetching ||
                  settledWish !== wish ||
                  preview.isPlaceholderData) &&
                  "Getting it ready")
              }
              onClick={() =>
                allow({
                  provider,
                  account: program.account,
                  login_version: program.login_version ?? null,
                  model: program.model,
                  effort: program.effort,
                  language: shown.language,
                  look: shown.look,
                  with_photo: shown.with_photo,
                  ask_ids: ask,
                  wish,
                  in_short: answers,
                  digest: shown.digest,
                  allow_once: true,
                })
              }
            >
              Allow and make it
            </AllowOnce>
          )}
        </div>
      </>
    );
  }
  return (
    <Over title="Let chai put the CV together" onClose={leave}>
      <Field
        group
        label="Language of the CV"
        hint={
          profile.isError
            ? "Chai could not read Profile. Type a language here."
            : profile.data && !names.length
              ? "You can add languages in Profile."
              : !language
                ? "Choose a language to continue."
                : undefined
        }
      >
        {profile.isPending ? (
          <Waiting>Reading Profile</Waiting>
        ) : (
          <>
            {!!names.length && (
              <div className="ch-acts">
                {[...names, { id: "", title: "Another language" }].map(
                  ({ id, title }) => (
                    <Button
                      key={id}
                      className="any"
                      aria-pressed={picked === id}
                      main={picked === id}
                      onClick={() => pick(id)}
                    >
                      {id ? languageLabel(title) : title}
                    </Button>
                  ),
                )}
              </div>
            )}
            {custom && (
              <Input
                aria-label="Language of the CV"
                maxLength={300}
                value={other}
                onChange={(e) => type(e.target.value)}
              />
            )}
          </>
        )}
        {shown &&
          shown.language === language &&
          leftOut(shown).map((text) => (
            <p className="ch-soft" key={text}>
              {text}
            </p>
          ))}
      </Field>
      {shown && (
        <Looks
          chosen={look ?? shown.look}
          photo={photo ?? shown.with_photo}
          disabled={start.isPending}
          choose={setLook}
        />
      )}
      {shown &&
        (shown.has_photo ? (
          <Field group label="Photo on the CV">
            <div className="ch-acts">
              {[false, true].map((include) => {
                const selected = (photo ?? shown.with_photo) === include;
                return (
                  <Button
                    key={String(include)}
                    main={selected}
                    aria-pressed={selected}
                    disabled={start.isPending}
                    onClick={() => setPhoto(include)}
                  >
                    {include ? "With photo" : "Without photo"}
                  </Button>
                );
              })}
            </div>
          </Field>
        ) : (
          <a href={href("profile")}>Add a photo in Profile</a>
        ))}
      {noRoom}
      {inside}
    </Over>
  );
}

type Look = Schema<"Look">;

/** Trying looks on the example leaves the order alone until the person chooses one. */
function Looks({
  chosen,
  photo,
  disabled,
  choose,
}: {
  chosen: Look;
  photo: boolean;
  disabled: boolean;
  choose: (look: Look) => void;
}) {
  const [sample, show] = useState<Look>();
  const [zoom, setZoom] = useState(false);
  /** Keep the same order and selection marks in both windows. */
  function buttons(large: boolean) {
    return (
      <div className={large ? "ch-acts" : "desk-looks"}>
        {(
          ["classic", "modern", "executive", "leadership", "compact"] as const
        ).map((name) => {
          const selected = (large ? sample : chosen) === name;
          return (
            <Button
              key={name}
              main={selected}
              aria-pressed={selected}
              data-focus={large && selected ? "" : undefined}
              disabled={disabled}
              onClick={() => (large ? show(name) : choose(name))}
            >
              {!large && <img src={`/assets/cv-${name}.webp`} alt="" />}
              {name[0].toUpperCase() + name.slice(1)}
            </Button>
          );
        })}
      </div>
    );
  }
  return (
    <Field group label="Look of the CV">
      {buttons(false)}
      <TextButton
        disabled={disabled}
        onClick={() => {
          setZoom(false);
          show(chosen);
        }}
      >
        See it large
      </TextButton>
      {sample && (
        <Over
          size="wide"
          title="Example CV for an invented person"
          onClose={() => show(undefined)}
        >
          {buttons(true)}
          <div
            className="desk-sample"
            key={sample}
            tabIndex={0}
            role="group"
            aria-label="Example CV"
          >
            <img
              src={`/assets/cv-${sample}-${photo ? "photo" : "large"}.webp`}
              alt={`Deniz Kaya’s ${sample} CV ${photo ? "with" : "without"} a photo`}
              style={{ width: zoom ? "auto" : "100%" }}
            />
          </div>
          <div className="foot">
            <TextButton onClick={() => setZoom(!zoom)}>
              {zoom ? "Fit to width" : "Zoom in"}
            </TextButton>
            <Button
              main
              disabled={disabled}
              onClick={() => {
                choose(sample);
                show(undefined);
              }}
            >
              Use this look
            </Button>
          </div>
        </Over>
      )}
    </Field>
  );
}
