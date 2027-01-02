// Bring in an old CV: paste it, allow a harness to read it, and check what
// was found beside the old lines. Nothing is kept before that.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, call, type ApiError } from "../../api/client";
import { newKey } from "../../api/key";
import { usePreviewText } from "../../query/ai";
import { useApiMutation } from "../../query/mutation";
import { queryClient } from "../../query/query";
import { Main } from "../../shell/Main";
import { href, navigate, useRoute } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { TRY_AGAIN } from "../../ui/computer";
import { cx } from "../../ui/cx";
import { Drop } from "../../ui/Drop";
import { Check, Field, Input, Textarea } from "../../ui/Field";
import { Fold } from "../../ui/Fold";
import { formatNumber, plural } from "../../ui/format";
import { Look } from "../../ui/Marks";
import { Brew } from "../../ui/Reel";
import { useSlip } from "../../ui/Slip";
import { Trouble, Waiting } from "../../ui/Trouble";
import { cached, keys, writes, type Profile } from "./data";
import { PROGRAMS } from "../ai/programs";
import {
  AllowOnce,
  LookAgain,
  Missing,
  NoAi,
  PickAi,
  useWhichAi,
} from "../ai/WhichAi";
import { STEPS as FIRST_STEPS } from "../setup/model";
import { StepBar } from "../setup/StepBar";
import { failure } from "./failure";
import {
  LINES,
  belowTitle,
  fromUnused,
  newAboutMe,
  notTwice,
  toStore,
  type Found,
  type FoundEntry,
} from "./found";
import { fileGaps, fileRefused } from "./importWords";
import { onlyChecked, KIND_WORDS, ME_WORDS, type Me } from "./display";
import {
  MOST,
  bring,
  openDraft,
  readWithAi,
  startAnew,
  stopReading,
  takeFile,
  useBringing,
} from "./reading";
import { part } from "../../shell/part";
import { useCv } from "./records";
import { safePosition } from "./model";
import { Employment, Failed } from "./sheets";
import { NO_CV_LINE, OldLines } from "./OldLines";
import "./profile.css";

const AskProfile = part(
  () => import("./AskProfile"),
  <Waiting>Opening the sheet</Waiting>,
);

const STEPS = ["Bring", "Allow", "Read", "Check"];
const AT = { paste: 0, allow: 1, read: 2, check: 3 };
const RULE = {
  kinds: [".pdf", ".docx", ".txt", ".md", ".markdown"],
  limit: 20,
};

/** The step of the first steps that sent a person here and wants them back. */
function useFirstSteps() {
  const { query } = useRoute();
  return query.get("from") === "setup" ? (query.get("step") ?? "about") : null;
}

/** The page, at the step it is at. */
export default function Import() {
  useState(openDraft);
  const { step, found } = useBringing();
  const { cv, failed, trying, retry } = useCv();
  const setup = useFirstSteps();
  const page = useRef<HTMLDivElement>(null);
  const before = useRef(step);
  useEffect(() => {
    if (before.current === step) return;
    before.current = step;
    // The button that led here is gone: go on at the top of the step.
    page.current?.focus({ preventScroll: true });
    scrollTo({ top: 0 });
  }, [step]);

  let inside: ReactNode;
  if (!cv)
    inside = failed ? (
      <Trouble
        page
        title="Chai could not open your profile"
        onRetry={retry}
        trying={trying}
      >
        Nothing is lost. {TRY_AGAIN}
      </Trouble>
    ) : (
      <Waiting>Opening your profile</Waiting>
    );
  else if (step === "read") inside = <Read />;
  else if (step === "check" && found)
    inside = <CheckFound found={found} cv={cv} />;
  else inside = <Reader key={step} paste={step === "paste"} />;
  return (
    <Main>
      <div className={cx("ch-sheet window", step === "check" && "wide")}>
        <div className="in">
          <h1 className="ch-sign-page">Bring in an old CV</h1>
          {setup ? (
            <StepBar
              steps={FIRST_STEPS.map(({ label }) => label)}
              now={FIRST_STEPS.findIndex(({ id }) => id === "cv")}
            />
          ) : (
            <StepBar steps={STEPS} now={AT[step]} />
          )}
          <div
            ref={page}
            tabIndex={-1}
            role="group"
            aria-label={STEPS[AT[step]]}
            className="stack l cv-step"
          >
            {inside}
          </div>
        </div>
      </div>
    </Main>
  );
}

/** The text: taken out of a file, pasted, or typed. */
function Paste() {
  const { text } = useBringing();
  const { say } = useSlip();
  const [note, setNote] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const written = useRef<HTMLDivElement>(null);
  const file = useApiMutation({
    touches: [],
    mutationFn: async (file: File) => {
      if (/\.(txt|md|markdown)$/i.test(file.name))
        return { text: await file.text(), empty_pages: [], cut: false };
      return call(
        api.POST("/api/v1/career/import/file", {
          body: file as unknown as string,
        }),
      );
    },
    onSuccess: (read, { name }) => {
      setNote(fileGaps(read));
      if (!read.text.trim()) return;
      const before = takeFile(read.text);
      if (!before)
        return say({
          text: (
            <>
              You went on before <strong>{name}</strong> was read. Your text
              stays as it is.
            </>
          ),
        });
      say({
        text: (
          <>
            Took the text out of <strong>{name}</strong>.
          </>
        ),
        actions: before.text.trim()
          ? [
              {
                label: "Undo",
                undo: true,
                run: () => {
                  // An AI may be reading the text of the file by now.
                  startAnew();
                  bring(before);
                },
              },
            ]
          : undefined,
      });
    },
  });
  // The text of a file arrives below the edge of a low window.
  useEffect(() => {
    if (file.data?.text.trim())
      written.current?.scrollIntoView({ block: "nearest" });
  }, [file.data]);
  const over = text.length - MOST;
  const wrong =
    over > 0
      ? `This is ${plural(over, "character")} too long.`
      : tried && !text.trim()
        ? "There is no text yet."
        : undefined;
  return (
    <form
      className="stack l"
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (text.trim() && over <= 0) bring({ step: "allow", failure: null });
      }}
    >
      <div className="stack">
        <Drop
          title="Drop your CV here"
          hint="PDF, Word or text, up to 20 MB"
          rule={RULE}
          adding={file.isPending ? { name: file.variables.name } : undefined}
          refused={file.error ? fileRefused(file.error as ApiError) : undefined}
          onFile={(chosen) => {
            setNote(null);
            file.mutate(chosen);
          }}
        />
        {note && <Trouble short="Look over the text.">{note}</Trouble>}
        <p>
          Chai takes the text out of the file on the computer it runs on. Look
          over it before you go on.
        </p>
      </div>
      <div ref={written} className="stack cv-written">
        <Field label="The text of your CV" error={wrong}>
          <Textarea
            rows={8}
            placeholder="Or paste its text here. Any layout is fine."
            value={text}
            onChange={(event) => bring({ text: event.target.value })}
          />
        </Field>
        <div className="ch-row wrap">
          <span className="ch-soft">
            {formatNumber(text.length)} of {formatNumber(MOST)} characters
          </span>
          <Button
            main
            type="submit"
            busy={file.isPending && "Reading the file"}
          >
            Go on
          </Button>
        </div>
      </div>
    </form>
  );
}

/** Only offer a new reading when a harness can take it. Old drafts stay available. */
function Reader({ paste }: { paste: boolean }) {
  const ai = useWhichAi();
  const setup = useFirstSteps();
  const { text } = useBringing();
  if (ai.pending) return <Waiting>Looking for a harness</Waiting>;
  if (!ai.usable.length && !(paste && (text || ai.error)))
    return (
      <div className="stack">
        <p>A connected harness can read your CV.</p>
        <Missing ai={ai} />
        <div className="ch-acts">
          <a
            className="ch-btn main"
            href={setup ? href("setup", {}, { step: setup }) : href("profile")}
          >
            Type my facts
          </a>
          <LookAgain ai={ai} />
          {text && (
            <TextButton onClick={() => bring({ step: "paste" })}>
              Change the text
            </TextButton>
          )}
        </div>
      </div>
    );
  return paste ? <Paste /> : <Allow ai={ai} />;
}

/** Show what goes to the chosen harness before asking for permission. */
function Allow({ ai }: { ai: ReturnType<typeof useWhichAi> }) {
  const { text, name, omitted, again } = useBringing();
  /** The window that compares, or shows the text before that. */
  const [compare, setCompare] = useState<"compare" | "look">();
  const [none, setNone] = useState(false);
  const nameField = useRef<HTMLInputElement>(null);
  const settledName = usePreviewText(name);
  const preview = useQuery({
    queryKey: ["cv-share", text, settledName],
    placeholderData: keepPreviousData,
    enabled: ai.usable.length > 0 && (settledName?.length ?? 0) <= 200,
    gcTime: 0,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) =>
      call(
        api.POST("/api/v1/career/import/prepare", {
          body: { text, name: settledName },
          signal,
        }),
      ),
  });
  const canCompare = cached
    .entries()
    .some((entry) => entry.verified && entry.visibility === "visible");
  const proposed = preview.data?.name;
  useEffect(() => {
    if (proposed) bring({ proposed });
  }, [proposed]);
  const { provider, program } = ai;
  const back = (
    <TextButton onClick={() => bring({ step: "paste" })}>
      Change the text
    </TextButton>
  );
  const value = name ?? proposed ?? "";
  const pending =
    name !== settledName || preview.isPlaceholderData || preview.isFetching;
  const lines = preview.data?.sent.split("\n") ?? [];
  const allShown = preview.data?.review.length === lines.filter(Boolean).length;
  const changeName = (
    <TextButton onClick={() => nameField.current?.focus()}>
      Change the name
    </TextButton>
  );
  const left = new Set(omitted);
  const sent = lines.map((line, i) => (left.has(i) ? "[removed]" : line));

  /** A withheld line keeps its place in the numbered copy and can be put back. */
  function showLine(number: number) {
    const i = number - 1;
    const stays = left.has(i);
    return (
      <button
        key={i}
        type="button"
        aria-pressed={stays}
        onClick={() =>
          bring({
            omitted: stays ? omitted.filter((n) => n !== i) : [...omitted, i],
          })
        }
      >
        {number}: {sent[i]}
        {stays && (
          <>
            {" "}
            <s>{lines[i]}</s> <strong>stays here</strong>
          </>
        )}
      </button>
    );
  }
  return (
    <>
      <div className="ch-sheet cv-ask">
        <div className="in">
          {provider && program ? (
            <>
              <h2 className="ch-sign" id="cv-reader">
                May {PROGRAMS[provider].name} read this once?
              </h2>
              <p id="cv-recipient">
                The text below goes to{" "}
                <strong>{PROGRAMS[provider].company}</strong>
                {program.account && (
                  <>
                    , as <strong className="any">{program.account}</strong>
                  </>
                )}
                .
              </p>
              <p className="cv-more">
                {program.account
                  ? "If this is an account from your employer, they may be able to see it."
                  : `${PROGRAMS[provider].name} does not show which account is signed in. If it is one from your employer, they may be able to see it.`}
                {program.adds_global_instructions &&
                  ` ${PROGRAMS[provider].name} also sends the instructions you wrote for all its work.`}
              </p>
            </>
          ) : (
            <NoAi ai={ai} />
          )}
          <PickAi ai={ai} label="Who reads it" />
          {provider && program && (
            <>
              {again && (
                <Trouble short="Look over the name and the lines again.">
                  The text is not the one you checked before. What you left out
                  then may be in it.
                </Trouble>
              )}
              {/* A proposal must not come into a field somebody types in. */}
              {(preview.data || name !== null) && (
                <Field
                  label="Name to take out"
                  hint={
                    value.trim()
                      ? preview.data &&
                        !pending &&
                        !preview.data.sent.includes("[name]")
                        ? "Chai did not find this name in the text. Type the one that stands there."
                        : allShown
                          ? "If you still see your name below, type it here."
                          : "Check the name and correct it if needed."
                      : preview.data && !pending
                        ? "Chai found no name. Type yours."
                        : undefined
                  }
                >
                  <Input
                    ref={nameField}
                    value={value}
                    maxLength={200}
                    onChange={(event) => {
                      setNone(false);
                      bring({ name: event.target.value });
                    }}
                  />
                </Field>
              )}
              {!value.trim() && preview.data && (
                <Check
                  checked={none}
                  onChange={(event) => {
                    setNone(event.target.checked);
                    bring({ name: "" });
                  }}
                >
                  There is no name in this CV
                </Check>
              )}
              <p>
                Chai marks the name, email, phone and links it finds on this
                computer. A postal address, birth date, photo caption or another
                name may remain.
              </p>
              {preview.isError ? (
                <Trouble
                  title="Chai could not check the text."
                  onRetry={() => void preview.refetch()}
                  trying={preview.isFetching}
                >
                  Nothing was sent. Try again.
                </Trouble>
              ) : preview.data ? (
                <>
                  <p>
                    Press a line to leave it out. Press it again to put it back.
                  </p>
                  {preview.data.review.length > 0 && (
                    <Field group label="Lines to check">
                      <div className="cv-share">
                        {preview.data.review.map(showLine)}
                      </div>
                    </Field>
                  )}
                  {allShown ? (
                    changeName
                  ) : (
                    <Fold
                      title={`Show all ${plural(lines.length, "line")}`}
                      open={again}
                    >
                      <div className="cv-share">
                        {lines.map((_, i) => showLine(i + 1))}
                      </div>
                      {changeName}
                    </Fold>
                  )}
                </>
              ) : (
                <Waiting>Checking the text</Waiting>
              )}
            </>
          )}
          <div className={cx("foot cv-consent", allShown && "cv-after-copy")}>
            {provider && program ? (
              preview.data &&
              !preview.isError &&
              (value.trim() || none) &&
              value.length <= 200 && (
                <>
                  {canCompare && (
                    <>
                      <p>
                        Read adds what the CV says.
                        <br />
                        Compare also sends your checked profile and suggests
                        changes.
                      </p>
                      <Button
                        disabled={pending}
                        onClick={() => setCompare("compare")}
                      >
                        Compare with Profile
                      </Button>
                      <TextButton
                        disabled={pending}
                        onClick={() => setCompare("look")}
                      >
                        See what goes
                      </TextButton>
                      {compare && (
                        <AskProfile
                          question={{
                            text: "Compare my old CV with my profile.",
                            cv: { text, name, sent: sent.join("\n") },
                          }}
                          provider={provider}
                          look={compare === "look"}
                          onClose={() => setCompare(undefined)}
                          onSent={() => {
                            navigate(href("profile", {}, { talk: "1" }));
                          }}
                        />
                      )}
                    </>
                  )}
                  <AllowOnce
                    aria-describedby="cv-reader cv-recipient"
                    busy={pending && "Checking the text"}
                    onClick={() =>
                      void readWithAi(sent.join("\n"), provider, program)
                    }
                  >
                    Allow and read once
                  </AllowOnce>
                </>
              )
            ) : (
              <LookAgain ai={ai} />
            )}
          </div>
        </div>
      </div>
      <div className="cv-more">{back}</div>
    </>
  );
}

/** The AI reads, or it did not work. */
function Read() {
  const { failure } = useBringing();
  const setup = useFirstSteps();
  if (!failure)
    return (
      <div className="ch-sheet">
        <div className="in">
          <Brew title="Reading your CV">
            This takes up to 15 minutes. You can keep using chai. Reloading
            stops the reading. Your text stays here.
            {setup && " The next steps say when you can look over it."}
          </Brew>
          <div className="ch-acts">
            <Button onClick={stopReading}>Stop, keep my text</Button>
            {setup && (
              <Button
                main
                onClick={() => navigate(href("setup", {}, { step: setup }))}
              >
                Go on meanwhile
              </Button>
            )}
          </div>
        </div>
      </div>
    );
  return (
    <div className="stack">
      <Trouble short={failure.what}>{failure.help}</Trouble>
      <div className="ch-acts">
        <TextButton onClick={() => bring({ step: "allow", failure: null })}>
          Try again
        </TextButton>
        <TextButton onClick={() => bring({ step: "paste", failure: null })}>
          Change the text
        </TextButton>
      </div>
    </div>
  );
}

/** What stands in the old CV, beside what was found in it. */
function Beside({
  heading,
  children,
  source,
}: {
  heading?: ReactNode;
  children: ReactNode;
  source: string[];
}) {
  return (
    <div className="cols cv-found">
      <div className="stack s">{heading ?? children}</div>
      {source.length > 0 && (
        <div>
          <span className="ch-soft">In your old CV</span>
          <div className="cv-old any">{source.join("\n")}</div>
        </div>
      )}
      {heading && <div className="cv-comparisons">{children}</div>}
    </div>
  );
}

/** What to look at, over the words it is about. */
function lookAt(asks: string[], words: ReactNode) {
  if (!asks.length) return words;
  return <Look what={`Check this: ${asks.join(" And: ")}`}>{words}</Look>;
}

/** Leave out an empty skill list or a group of unticked standalone facts. */
function canAdd(entry: FoundEntry) {
  if (!entry.title.trim()) return false;
  if (entry.kind === "skill" && entry.skillOptions)
    return entry.skills.length > 0;
  if (entry.reading && entry.kind === "other")
    return entry.lines.some((line) => line.take && line.text.trim());
  return true;
}

/** What was found, to compare with the old CV and to tick. */
function CheckFound({ found, cv }: { found: Found; cv: { profile: Profile } }) {
  const { say } = useSlip();
  const setup = useFirstSteps();
  const leave = () =>
    navigate(setup ? href("setup", {}, { step: setup }) : href("profile"));
  const { me, entries, unused, looks = [] } = found;
  const looking_for = looks
    .filter((line) => line.take)
    .map((line) => line.text);
  const about = me && newAboutMe(me.values, cv.profile);
  const filled = about ? (Object.keys(about.values) as (keyof Me)[]) : [];
  const takesMe = Boolean(me?.take && filled.length);
  const taken = entries.filter((entry) => entry.take && canAdd(entry));
  const tooMany = taken.find(
    (entry) =>
      entry.reading &&
      entry.lines.filter((line) => line.take && line.text.trim()).length >
        LINES,
  );
  const count = taken.length + Number(takesMe);
  const all = entries.length + Number(Boolean(me));
  const needsLook =
    entries.filter(
      ({ asks, lines }) =>
        asks.length ||
        lines.some(
          (line) =>
            line.take &&
            (line.warning || (line.source && !Object.keys(line.source).length)),
        ),
    ).length + Number(Boolean(me?.asks.length));

  const before = useBringing();
  const { sent } = before;
  const add = useApiMutation({
    touches: ["career", "documents", "preferences"],
    mutationFn: async () => {
      const seen = new Map<string, number>();
      const now = taken.map((entry) => {
        const content = toStore(entry);
        const words = JSON.stringify(content);
        const same = (seen.get(words) ?? 0) + 1;
        seen.set(words, same);
        const id = `${same}:${words}`;
        const known = sent[id] ?? { idempotency_key: newKey() };
        return { entry, id, content, known };
      });
      // Another window may have added the same old CV meanwhile.
      const fresh = now.filter(({ id }) => !sent[id]).map(({ entry }) => entry);
      await queryClient.refetchQueries({ queryKey: keys.entries });
      const asked = notTwice(fresh, cached.entries());
      if (asked.some((entry, index) => entry !== fresh[index])) {
        const at = new Map(fresh.map((entry, index) => [entry, asked[index]]));
        set({ entries: entries.map((entry) => at.get(entry) ?? entry) });
        return false;
      }
      bring({
        sent: {
          ...sent,
          ...Object.fromEntries(now.map(({ id, known }) => [id, known])),
        },
      });
      const added = await writes.import({
        looking_for,
        entries: now.map(({ content, known }) => ({
          separate: false,
          ...content,
          ...known,
          position: safePosition(known.position),
        })),
        ...(takesMe && {
          profile: about!.values,
          expected_profile_version: cv.profile.version,
        }),
      });
      return added.items;
    },
    onSuccess: (items) => {
      if (!items)
        return say({
          text: "Some entries may already be in your profile. Check them before adding them.",
        });
      startAnew();
      // The next page waits for Profile with this in it.
      void queryClient.invalidateQueries({
        queryKey: ["career"],
        refetchType: "none",
      });
      leave();
      say({
        text: [
          looking_for.length
            ? "Added your choices."
            : `Added ${plural(count, "entry", "entries")}.`,
          onlyChecked(items) || (count && "Check the facts for your next CV."),
        ]
          .filter(Boolean)
          .join(" "),
        actions: count
          ? [{ label: "Start checking", run: () => navigate(href("facts")) }]
          : [],
      });
    },
  });

  /** Change what was found. */
  const set = (change: Partial<Found>) =>
    bring({ found: { ...found, ...change } });
  /** Change one entry. */
  const setEntry = (index: number, change: Partial<FoundEntry>) =>
    set({
      entries: entries.map((entry, at) =>
        at === index ? { ...entry, ...change } : entry,
      ),
    });

  return (
    <>
      <div className="ch-row wrap cv-add">
        <p className="grow cv-lead">
          <strong>
            {all
              ? `${plural(all, "entry", "entries")} found${needsLook ? `, ${needsLook} ${needsLook === 1 ? "needs" : "need"} a look` : ""}.`
              : looks.length
                ? "Choose what to keep."
                : "Nothing was found."}
          </strong>{" "}
          Nothing is kept until you add it.
        </p>
        <Button
          main
          disabled={(!count && !looking_for.length) || !!tooMany}
          busy={add.isPending && "Adding"}
          onClick={() =>
            add.mutate(undefined, { onError: () => scrollTo({ top: 0 }) })
          }
        >
          {looking_for.length
            ? "Add my choices"
            : `Add ${plural(count, "entry", "entries")}`}
        </Button>
      </div>
      {tooMany && (
        <p className="ch-trouble any">
          Choose up to {LINES} facts for {tooMany.title}. Untick the others
          before adding this entry.
        </p>
      )}
      <Failed failure={add.error && failure(add.error)} />
      <fieldset className="cv-founds" disabled={add.isPending}>
        {looks.length > 0 && <h2>What I look for</h2>}
        {looks.map(({ text, take, source }, index) => (
          <Beside key={index} source={source}>
            <Check
              checked={take}
              onChange={(event) =>
                set({
                  looks: looks.map((line, i) =>
                    i === index
                      ? { ...line, take: event.target.checked }
                      : line,
                  ),
                })
              }
            >
              <span className="any">{text}</span>
            </Check>
          </Beside>
        ))}
        {me && about && (
          <Beside source={me.source}>
            <Check
              checked={takesMe}
              disabled={!filled.length}
              onChange={(event) =>
                set({ me: { ...me, take: event.target.checked } })
              }
            >
              <strong className="cv-name">About you</strong>
            </Check>
            <div className="cv-in">
              {lookAt(
                me.asks,
                <span className="any">
                  {filled
                    .map((key) =>
                      key === "links"
                        ? about.values.links!.map(({ url }) => url).join(", ")
                        : about.values[key],
                    )
                    .join(", ")}
                </span>,
              )}
              {about.kept.length > 0 && (
                <p className="ch-soft">
                  Already in your profile and not changed:{" "}
                  {about.kept.map((key) => ME_WORDS[key]).join(", ")}.
                </p>
              )}
            </div>
          </Beside>
        )}
        {entries.map((entry, index) => (
          <Entry
            key={index}
            entry={entry}
            onChange={(change) => setEntry(index, change)}
          />
        ))}
      </fieldset>
      {unused.length > 0 && (
        <div className="ch-trouble">
          <strong>
            {plural(unused.length, "line")}{" "}
            {unused.length === 1 ? "was" : "were"} not used
          </strong>
          {unused.map((line, index) => (
            <p className="any" key={index}>
              {line}
            </p>
          ))}
          <TextButton
            onClick={() =>
              set({ entries: [...entries, fromUnused(unused)], unused: [] })
            }
          >
            {unused.length === 1
              ? "Add it as an entry"
              : "Add them as one entry"}
          </TextButton>
        </div>
      )}
      <div className="cv-more ch-acts">
        <TextButton onClick={() => bring({ step: "paste", found: null })}>
          Change the text and read it again
        </TextButton>
        <TextButton
          onClick={() => {
            startAnew();
            leave();
            say({
              text: "Threw the old CV away.",
              actions: [
                {
                  label: "Undo",
                  undo: true,
                  run: () => {
                    bring(before);
                    navigate(
                      href(
                        "import",
                        {},
                        setup ? { from: "setup", step: setup } : {},
                      ),
                    );
                  },
                },
              ],
            });
          }}
        >
          Do not bring it in
        </TextButton>
      </div>
    </>
  );
}

/** One entry that was found. */
function Entry({
  entry,
  onChange,
}: {
  entry: FoundEntry;
  onChange: (change: Partial<FoundEntry>) => void;
}) {
  const [choosing, setChoosing] = useState(false);
  // A name that was not found is typed, and its field stays while it is.
  const [nameless] = useState(!entry.title);
  const { kind, title, organization, lines, skills, narrative, skillOptions } =
    entry;
  const options = Object.keys(skillOptions ?? {});
  const choose =
    entry.reading && lines.length
      ? options.length
        ? "Change facts and skills"
        : "Choose or change facts"
      : !options.length
        ? "Choose lines"
        : lines.length
          ? "Choose lines and skills"
          : "Choose skills";
  const action = choosing ? "Done choosing" : choose;
  /** Show the lines behind the suggestion, or say when they are missing. */
  function label(skill: string) {
    if (!skillOptions) return skill;
    const source = skillOptions[skill];
    return `${skill} (${source ? `from “${source}”` : NO_CV_LINE})`;
  }
  /** Keep the order of the suggestions when a skill is ticked again. */
  function tick(skill: string, take: boolean) {
    const next = options.filter((s) =>
      s === skill ? take : skills.includes(s),
    );
    onChange({ skills: next });
  }
  const words = KIND_WORDS[kind];
  const name = [title.trim() || words.is, organization]
    .filter(Boolean)
    .join(", ");
  const heading = (
    <Check
      checked={entry.take && canAdd(entry)}
      disabled={!canAdd(entry)}
      onChange={(event) => onChange({ take: event.target.checked })}
    >
      <strong className="cv-name any">{name}</strong>
    </Check>
  );
  const compare = entry.reading && lines.length > 0;
  const toggle = (lines.length > 0 || options.length > 0) && (
    <div className="cv-more">
      <TextButton
        aria-expanded={choosing}
        aria-label={`${action}: ${name}`}
        onClick={() => setChoosing(!choosing)}
      >
        {action}
      </TextButton>
    </div>
  );
  const shown = lines.flatMap((line, index) => {
    const { text, take, warning, source } = line;
    if (!choosing && !take) return [];
    /** Keep the original lines attached through edits and changes of selection. */
    function update(change: Partial<typeof line>) {
      onChange({
        lines: lines.map((line, at) =>
          at === index ? { ...line, ...change } : line,
        ),
      });
    }
    const edit = (
      <>
        <Check
          checked={take}
          onChange={(event) => update({ take: event.target.checked })}
        >
          {source ? "Keep fact " + (index + 1) : text}
        </Check>
        {source && (
          <Textarea
            aria-label={"Fact " + (index + 1)}
            rows={3}
            maxLength={5000}
            value={text}
            onChange={(event) => update({ text: event.target.value })}
          />
        )}
      </>
    );
    return (
      <li className={source ? "cv-comparison any" : "any"} key={index}>
        <div>
          {choosing ? edit : text}
          {entry.take &&
            take &&
            line.questions?.map((q) => (
              <p key={q.order}>
                {q.question} <span className="ch-soft">{q.why}</span>
              </p>
            ))}
          {warning && (
            <div>
              <strong>{warning}</strong>
            </div>
          )}
        </div>
        <OldLines source={source} />
      </li>
    );
  });
  return (
    <Beside source={entry.source} heading={compare ? heading : undefined}>
      {!compare && heading}
      <div className="cv-in stack s">
        {nameless && (
          <Field label={words.title} hint="It needs a name before it is added.">
            <Input
              maxLength={300}
              value={title}
              onChange={(event) =>
                onChange({
                  title: event.target.value,
                  take: Boolean(event.target.value.trim()),
                })
              }
            />
          </Field>
        )}
        {kind === "experience" && (
          <Employment
            value={entry.employment ?? ""}
            onChange={(employment) =>
              onChange({ employment: employment || undefined })
            }
          />
        )}
        <div>
          {lookAt(entry.asks, belowTitle(entry))}
          {entry.take &&
            entry.questions?.map((q) => (
              <p className="any" key={q.order}>
                {q.question} <span className="ch-soft">{q.why}</span>
              </p>
            ))}
          {narrative && <p className="cv-about any">{narrative}</p>}
          {compare && toggle}
          {shown.length > 0 && (
            <ul className={compare ? "stack" : undefined}>{shown}</ul>
          )}
          {skills.length > 0 && !(choosing && skillOptions) && (
            <p className="any">
              {kind !== "skill" && "Skills: "}
              {skills.map(label).join(", ")}
            </p>
          )}
        </div>
        {choosing &&
          options.map((skill) => (
            <Check
              key={skill}
              checked={skills.includes(skill)}
              onChange={(event) => tick(skill, event.target.checked)}
            >
              <span className="any">{label(skill)}</span>
            </Check>
          ))}
        {!compare && toggle}
      </div>
    </Beside>
  );
}
