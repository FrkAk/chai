import { useRef, useState } from "react";
import { ApiError, onDevice, type Schema } from "../../api/client";
import { usePreviewText } from "../../query/ai";
import { href, navigate } from "../../shell/router";
import { AtComputer } from "../../ui/AtComputer";
import { Button, TextButton } from "../../ui/Button";
import { dropSent, peekDraft } from "../../ui/drafts";
import { Check, Field, Input, Textarea } from "../../ui/Field";
import { Fields } from "../../ui/Fields";
import { Fold } from "../../ui/Fold";
import { languageLabel } from "../../ui/languages";
import { Over } from "../../ui/Over";
import { Trouble, Waiting } from "../../ui/Trouble";
import { PROGRAMS } from "../ai/programs";
import { NoHarness, useHarness, usePress, WhatGoes } from "../ai/useHarness";
import { useTyped, useWaysOut } from "../applications/Asking";
import type { Application } from "../applications/data";
import { refusal } from "../applications/words";
import { useEntries } from "../profile/data";
import { usePreview, useRun, useStart, waitingIn, type Answers } from "./cv";
import { BLOCKED, leftOut, startRefused } from "./cvWords";
import { Looks, PhotoChoice } from "./Looks";
import { lookAt } from "./where";

/** What a fact says, as the person reads it before saying that it may go. */
const wordsOf = ({ title, organization, lines }: Schema<"CVAsk">) =>
  JSON.stringify([title, organization, lines]);

const WISH_MAX = 500;

type Props = { app: Application; onClose: () => void };
const TITLE = "Let chai put the CV together";

/** The sheet that makes a CV. */
export default function MakeCv(props: Props) {
  return onDevice ? (
    <AtComputer title={TITLE} onClose={props.onClose} />
  ) : (
    <Make {...props} />
  );
}

/** What the CV is made with, chosen already, and one press that makes it. */
function Make({ app, onClose }: Props) {
  const harness = useHarness();
  const { ai, provider, missing } = harness;
  const { name } = PROGRAMS[provider];
  const profile = useEntries("language");
  const names = profile.data ?? [];
  const [look, setLook] = useState<Schema<"Look">>();
  const [photo, setPhoto] = useState<boolean>();
  // Until one is chosen here, the service proposes the language.
  const [chosen, choose] = useState<string>();
  const [another, setAnother] = useState(false);
  // What may be sent although it asks first, with the words that were read.
  const [allowed, setAllowed] = useState<Record<string, string>>({});
  // Other words have another digest: a yes never goes over to them.
  const [answers, setAnswers] = useState<Answers>({});
  const [inShort, showInShort] = useState(false);
  const [sent, showSent] = useState(false);
  const { typed, set, ...typing } = useTyped(
    `cv-${app.id}`,
    { wish: "" },
    () => {},
  );
  // Whether the person closed this or went to another page since they pressed.
  const left = useRef(false);
  const { leave, noRoom } = useWaysOut(typing, () => {
    left.current = true;
    onClose();
  });
  const { data: run } = useRun(app.id);
  const { wish } = typed;
  const ask = Object.keys(allowed);
  const settledWish = usePreviewText(wish);
  const settledLanguage = usePreviewText(another ? (chosen ?? null) : null);
  const preview = usePreview(
    app.id,
    another ? (settledLanguage?.trim() ? settledLanguage : null) : chosen,
    ask,
    settledWish,
    answers,
    look,
    photo,
  );
  const shown = preview.data;
  const unknown =
    preview.error instanceof ApiError && preview.error.code === "language";
  const language = chosen ?? shown?.language;
  const own =
    another || (!!language && !names.some(({ title }) => title === language));
  const current = shown?.language === language;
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
  const start = useStart(app.id);
  const makeIt = useRef<HTMLButtonElement>(null);
  const { press, question } = usePress(harness, make, () =>
    requestAnimationFrame(() => makeIt.current?.focus()),
  );

  /** Start it, and go to the new CV with whoever still waits for it here. */
  async function make(program: Schema<"AIProgram">) {
    const before = peekDraft(typing.draft, { was: typed, typed });
    left.current = false;
    window.addEventListener("popstate", () => (left.current = true), {
      once: true,
    });
    const { look, with_photo, digest, language } = shown!;
    try {
      await start.mutateAsync({
        provider,
        account: program.account,
        login_version: program.login_version ?? null,
        language,
        look,
        with_photo,
        ask_ids: ask,
        wish,
        in_short: answers,
        digest,
      });
    } catch (error) {
      // What is shown now is not what would be sent any more.
      void preview.refetch();
      throw error;
    }
    dropSent(typing.draft, before);
    // The desk below may have made way for the new CV already.
    if (left.current) return;
    onClose();
    navigate(lookAt(app.id, "writing"));
  }

  /** The texts that no CV may use yet, or those that the person allowed before. */
  const texts = (agreed: boolean) =>
    shown?.in_short
      .filter((text) => text.agreed === agreed)
      .map(({ digest, title, organization, text }) => (
        <Check
          key={digest}
          checked={answers[digest] ?? agreed}
          onChange={(event) =>
            setAnswers({ ...answers, [digest]: event.target.checked })
          }
        >
          <strong>{[title, organization].filter(Boolean).join(", ")}</strong> “
          {text}”
        </Check>
      )) ?? [];
  const unread = texts(false);
  const read = texts(true);
  const blocked = shown?.blocked;
  const canChoose = !blocked || blocked === "no_selected_heading";
  const makeButton = (ready: boolean) => (
    <Button
      main
      ref={makeIt}
      disabled={!ready}
      busy={
        (start.isPending && "Starting") ||
        (ready &&
          (!current ||
            preview.isFetching ||
            settledWish !== wish ||
            preview.isPlaceholderData) &&
          "Getting it ready")
      }
      onClick={({ detail }) => detail < 2 && press()}
    >
      Make it
    </Button>
  );
  const notNow = <TextButton onClick={leave}>Not now</TextButton>;
  const waiting = waitingIn(run);

  let inside;
  if (unknown || (language !== undefined && !language.trim()))
    inside = (
      <div className="foot">
        {notNow}
        {makeButton(false)}
      </div>
    );
  else if (blocked)
    inside = (
      <>
        <Trouble short={BLOCKED[blocked].what}>{BLOCKED[blocked].help}</Trouble>
        <div className="foot">
          {notNow}
          {canChoose && makeButton(false)}
          {(blocked === "no_facts" || blocked === "unsupported_text") && (
            <a className="ch-btn main" href={href("profile")}>
              Open Profile
            </a>
          )}
        </div>
      </>
    );
  else if (preview.error)
    inside = (
      <Trouble
        title="Chai could not get this ready"
        onRetry={() => void preview.refetch()}
        trying={preview.isFetching}
      >
        {refusal(preview.error)} Nothing was sent.
      </Trouble>
    );
  else if (ai.error || missing)
    inside = (
      <>
        <NoHarness harness={harness} />
        <div className="foot">{notNow}</div>
      </>
    );
  else if (!shown || harness.choosing)
    inside = <Waiting>Getting it ready</Waiting>;
  else if (question) inside = question;
  else {
    const refused =
      start.error && startRefused(start.error, start.variables!.provider);
    inside = (
      <>
        <div className="ch-acts">
          <span>{name} writes it.</span>
          <TextButton aria-expanded={sent} onClick={() => showSent(!sent)}>
            See what goes
          </TextButton>
          {read.length > 0 && (
            <TextButton
              aria-expanded={inShort}
              onClick={() => showInShort(!inShort)}
            >
              Change “In short”
            </TextButton>
          )}
        </div>
        {inShort && <div className="stack s">{read}</div>}
        {sent && (
          <WhatGoes
            harness={harness}
            text={current ? shown.sent : "Getting it ready"}
          >
            {leftOut(shown).map((text) => (
              <p key={text}>{text}</p>
            ))}
          </WhatGoes>
        )}
        {refused && <Trouble short={refused.what}>{refused.help}</Trouble>}
        <div className="foot">
          {notNow}
          {waiting ? (
            // Another start would throw away the one that waits.
            <a
              className="ch-btn main"
              href={lookAt(app.id, "writing")}
              onClick={leave}
            >
              Look at the new version first
            </a>
          ) : (
            makeButton(true)
          )}
        </div>
      </>
    );
  }
  return (
    <Over title={TITLE} onClose={leave}>
      <Fields busy={start.isPending || !!question}>
        <Field
          group
          label="Language"
          hint={
            profile.isError
              ? "Chai could not read Profile. Type a language here."
              : profile.data && !names.length
                ? "You can add languages in Profile."
                : (unknown || language !== undefined) && !language?.trim()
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
                  {names.map(({ id, title }) => (
                    <Button
                      key={id}
                      className="any"
                      aria-pressed={!own && title === language}
                      main={!own && title === language}
                      onClick={() => {
                        setAnother(false);
                        choose(title);
                      }}
                    >
                      {languageLabel(title)}
                    </Button>
                  ))}
                  <Button
                    aria-pressed={own}
                    main={own}
                    onClick={() => {
                      if (own) return;
                      setAnother(true);
                      choose("");
                    }}
                  >
                    Another language
                  </Button>
                </div>
              )}
              {(own || !names.length) && (
                <Input
                  aria-label="Language of the CV"
                  maxLength={300}
                  value={language ?? ""}
                  onChange={(event) => {
                    setAnother(true);
                    choose(event.target.value);
                  }}
                />
              )}
            </>
          )}
        </Field>
        {shown && (
          <>
            <Looks
              chosen={look ?? shown.look}
              photo={photo ?? shown.with_photo}
              disabled={start.isPending}
              choose={setLook}
            />
            {shown.has_photo ? (
              <Field group label="Photo">
                <PhotoChoice
                  photo={photo ?? shown.with_photo}
                  disabled={start.isPending}
                  choose={setPhoto}
                />
              </Field>
            ) : (
              <a href={href("profile")}>Add a photo in Profile</a>
            )}
            {canChoose && unread.length > 0 && (
              <div className="stack s" role="group" aria-labelledby="in-short">
                <strong id="in-short">
                  From “In short” in Profile. May your CVs use it?
                </strong>
                {unread}
              </div>
            )}
            {canChoose && shown.ask.length > 0 && (
              <div className="stack s" role="group" aria-labelledby="ask-first">
                <strong id="ask-first">
                  Marked “Ask first”. May this CV use it?
                </strong>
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
                      {[fact.title, fact.organization]
                        .filter(Boolean)
                        .join(", ")}
                    </strong>{" "}
                    {fact.lines.map((line) => `“${line}”`).join(" ")}
                  </Check>
                ))}
              </div>
            )}
            {!blocked && (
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
            )}
          </>
        )}
      </Fields>
      {noRoom}
      {inside}
    </Over>
  );
}
