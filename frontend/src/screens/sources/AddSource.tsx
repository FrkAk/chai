import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { newKey } from "../../api/key";
import { isConflict } from "../../query/mutation";
import { usePreferences, type Settings } from "../../query/preferences";
import { useAnswered } from "../../query/query";
import { useWorkspaceInfo } from "../../query/workspace";
import { loaded } from "../../shell/Broken";
import { part } from "../../shell/part";
import { useShell } from "../../shell/context";
import { href, navigate, useRoute } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Choice } from "../../ui/Choice";
import { cx } from "../../ui/cx";
import { draftKeys, peekDraft, useDraft } from "../../ui/drafts";
import { useOffline } from "../../ui/Frame";
import { useLeaving } from "../../ui/Leaving";
import { Over } from "../../ui/Over";
import { useSlip } from "../../ui/Slip";
import { NotDone, Trouble } from "../../ui/Trouble";
import { aboutFrom, type About } from "../setup/model";
import { StepBar } from "../setup/StepBar";
import { cityError } from "./CityPicker";
import { cityDraft } from "./city";
import { Details, QUESTIONS } from "./Details";
import {
  bodyOf,
  differences,
  draftOf,
  nameOf,
  opensFirst,
  problems,
  searchCity,
  titlesIn,
  wishedFor,
  withTyped,
  type Draft,
} from "./form";
import { text, usualCountry, type SourceKind, type SourceView } from "./model";
import {
  readAgain,
  sourceNow,
  useCreateSource,
  useSources,
  useSourceTest,
  useUpdateSource,
} from "./queries";
import { NOT_OWNER, SitemapFields, useSitemapTest } from "./Sitemap";
import { useStartNotice } from "./StartNotice";
import { testWords } from "./words";
import "./sources.css";

/** Load the page behind the dialog separately. */
const Where = part(() => import("./Where"), null);

const readTested = () => import("./Tested");
const Tested = lazy(() => loaded(readTested));

const KINDS: { value: SourceKind; label: string; hint: string }[] = [
  {
    value: "company",
    label: "Follow one company",
    hint: "Their careers page. One address is enough. Most useful",
  },
  {
    value: "search",
    label: "Search job sites",
    hint: "Words and a place, on LinkedIn, Indeed, Glassdoor, Arbeitsagentur, Eleman.net or Kariyer.net",
  },
  { value: "feed", label: "A feed", hint: "An RSS or Atom address" },
  { value: "arbeitnow", label: "Arbeitnow", hint: "Jobs in Germany" },
  {
    value: "hn",
    label: "Hacker News, once a month",
    hint: "The thread “Who is hiring?”",
  },
];

/** What keeps the tested source: the button of the last step. */
const KEEP: Record<SourceKind, string> = {
  company: "Follow this company",
  search: "Save this search",
  feed: "Follow this feed",
  arbeitnow: "Follow Arbeitnow",
  hn: "Follow this thread",
};

const STEPS = ["What kind", "Details", "Test"];
type Step = "kind" | "details" | "test" | "sitemap";

/** The page of the sources with the form over it. */
export default function AddSource() {
  const { query } = useRoute();
  const sources = useSources();
  const list = sources.data?.items ?? [];
  const asked = query.get("edit") ?? query.get("copy");
  const from = list.find(({ id, managed }) => id === asked && !managed);
  const edit = query.has("edit");
  const title = edit ? "Edit a source" : "Add a source";
  /** The first steps send a person here and want them back. */
  const setup = query.get("from") === "setup";
  const wishes = usePreferences();
  const upToDate = useAnswered(wishes);
  const opening = !asked && !upToDate;
  const said = wishes.data && aboutFrom({}, wishes.data);
  const leave = (id = asked) =>
    navigate(
      setup
        ? href("setup", {}, { step: id ? "done" : "jobs" })
        : href("sources", {}, id ? { source: id } : {}),
    );
  return (
    <>
      <Where />
      {opening || (asked && !from) ? (
        <Over title={title} size="slim" onClose={() => leave(null)}>
          {opening || !sources.isFetched ? (
            <p role="status">Opening the source.</p>
          ) : !sources.data ? (
            <Trouble
              title="Could not load your sources"
              onRetry={() => void sources.refetch()}
              trying={sources.isFetching}
            >
              Chai did not answer. Nothing is lost.
            </Trouble>
          ) : (
            <p>
              This source cannot be opened. It may be deleted, or it belongs to
              the reviewed sources.
            </p>
          )}
        </Over>
      ) : (
        sources.isFetched && (
          <Form
            key={asked ?? query.get("board")}
            title={title}
            from={from}
            edit={edit}
            about={setup && !asked ? said : undefined}
            home={wishes.data?.settings.city}
            work={said?.work ?? ""}
            kind={query.get("kind")}
            country={usualCountry(list)}
            onClose={leave}
          />
        )
      )}
    </>
  );
}

/** Three steps for a new source, or the details of one to change. */
function Form({
  title,
  from,
  edit,
  about,
  home,
  work,
  kind,
  country,
  onClose,
}: {
  title: string;
  /** The source to change or to copy. */
  from?: SourceView;
  edit: boolean;
  /** What the person said in the first steps, to begin with. */
  about?: About;
  home?: Settings["city"];
  /** Their job titles, in their own words. */
  work: string;
  /** The kind the address asks for. */
  kind: string | null;
  /** The country most searches use, for a new one. */
  country: string;
  /** How often the other sources are looked into, in minutes. */
  onClose: (id?: string | null) => void;
}) {
  const { say } = useSlip();
  const { addJob } = useShell();
  const offline = useOffline();
  // The form stays with the version it was opened on. A draft names its own, so
  // one that was begun before another window saved asks before it is saved.
  const [opened, setOpened] = useState(from);
  const start = about
    ? wishedFor(draftOf(opened, country), about)
    : draftOf(opened, country);
  // The kind the address asks for is no draft of the person.
  const known = KINDS.find(({ value }) => value === kind)?.value;
  const { query } = useRoute();
  if (!opened && known === "company" && query.has("board")) {
    start.url = query.get("board")!;
    start.name = query.get("company") ?? "";
  }
  if (known && !opened) start.kind = known;
  if (!opened && home && start.kind === "search")
    Object.assign(start, searchCity(cityDraft(home)));
  if (opened && !edit) start.name = `${opened.name} copy`;
  const [draftKey] = useState(() => {
    if (opened) return `source:${edit ? "edit" : "copy"}:${opened.id}`;
    // Add a source resumes the original draft first. An offer finds its
    // board by address even if the owner gave it a different name.
    const first = "source:new";
    for (const key of [first, ...draftKeys(first + ":")]) {
      const kept = peekDraft(key, start);
      if (!kept) continue;
      if (!start.url || (kept.kind === start.kind && kept.url === start.url))
        return key;
    }
    return peekDraft(first, start) ? first + ":" + newKey() : first;
  });
  const draft = useDraft(draftKey, start);
  const { leave, noRoom } = useLeaving(draftKey, onClose, () => {
    draft.drop();
    onClose();
  });
  const value: Draft = draft.value;
  const [kept] = useState(() => differences(value, start).length > 0);
  const [step, setStep] = useState<Step>(from || known ? "details" : "kind");
  const [narrowed, setNarrowed] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  /** Another place, typed in the test and not added yet. */
  const [word, setWord] = useState("");
  const board = edit && !opened?.url ? text(opened?.config.board) : "";
  const errors = submitted ? problems(value, board) : {};

  const test = useSourceTest();
  const byDistance =
    (value.kind === "company" || value.kind === "search") &&
    value.places &&
    !Array.isArray(value.places)
      ? value.places.cities
      : null;
  const changedDistance =
    byDistance && JSON.stringify(value.places) !== JSON.stringify(start.places);
  const sitemap = useSitemapTest();
  const workspace = useWorkspaceInfo();
  const owner = workspace.isSuccess && workspace.data.actor === "owner";
  const create = useCreateSource();
  const update = useUpdateSource();
  const saving = create.isPending || update.isPending;
  const conflict = isConflict(update.error);
  const error = create.error ?? (conflict ? null : update.error);

  // The address asks for a kind: it wins over the one of a kept draft.
  useEffect(() => {
    if (known && known !== value.kind) change({ kind: known });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only once
  }, []);

  // Read before the site has answered, so that the jobs show at once.
  useEffect(() => void readTested().catch(() => {}), []);

  // Each step begins where the person goes on: its field or its heading.
  const page = useRef<HTMLDivElement>(null);
  const begun = useRef(false);
  useEffect(() => {
    if (begun.current)
      (
        page.current!.querySelector<HTMLElement>("[data-focus]") ??
        page.current!.querySelector<HTMLElement>("h2")
      )?.focus();
    begun.current = true;
  }, [step]);

  function change(part: Partial<Draft>) {
    // Another company has other places.
    const other = part.url !== undefined && !opened && { places: null };
    const switched =
      part.kind &&
      part.kind !== value.kind &&
      (part.kind === "search" && home
        ? searchCity(cityDraft(home))
        : { places: null });
    draft.change({ ...value, ...other, ...switched, ...part });
    // A result describes what it was asked with.
    test.reset();
  }
  function go(next: Step, narrow = false) {
    if (word) draft.change(withTyped(value, word));
    setWord("");
    setNarrowed(narrow);
    setStep(next);
  }
  /** Whether the details can be sent. If not, the first that cannot is next. */
  function complete() {
    const wrong = () =>
      page.current?.querySelector<HTMLElement>("[aria-invalid='true']");
    setSubmitted(true);
    // A text that is too long says so itself.
    if (!Object.keys(problems(value, board)).length && !wrong()) return true;
    requestAnimationFrame(() => wrong()?.focus());
    return false;
  }
  const body = (next = withTyped(value, word)) => ({
    ...bodyOf(next, opened, edit),
    name: nameOf(next),
  });

  function look() {
    if (!complete()) return;
    if (value.kind === "search" && byDistance?.some(cityError)) return;
    go("test");
    if (byDistance?.some(cityError)) {
      test.reset();
      return;
    }
    // A second test stays on this step, and its button goes away.
    page.current?.querySelector<HTMLElement>("h2")?.focus();
    const next =
      value.kind === "company" && !opened && !value.places && home
        ? { ...value, places: { cities: [cityDraft(home)] } }
        : withTyped(value, word);
    if (next !== value) draft.change(next);
    const preview = body(next);
    void test.run(
      {
        ...preview,
        ...(opened &&
          preview.filters.circles?.length &&
          !opened.circle_error && { previous_filters: opened.filters }),
      },
      (places) => draft.change({ ...next, places }),
    );
  }

  const notice = useStartNotice();
  async function save() {
    if (saving || !complete()) return;
    if (changedDistance && step === "details") return look();
    try {
      const saved = edit
        ? await update.mutateAsync({
            id: opened!.id,
            expected_version: value.version,
            ...body(),
          })
        : await create.mutateAsync({
            ...body(),
            enabled: true,
            draft: draftKey,
          });
      draft.reset();
      say({
        text: edit ? (
          <>
            Saved <strong>{saved.name}</strong>.
          </>
        ) : (
          <>
            Added <strong>{saved.name}</strong>.{" "}
            {notice ?? "Chai looks there now."}
          </>
        ),
      });
      onClose(saved.id);
    } catch {
      // `error` or `conflict` says it.
    }
  }

  const unread = !!test.error && !test.result && opensFirst(body());
  /** Asking the same address again does not help. */
  const otherAddress =
    !opened?.circle_error &&
    unread &&
    (test.badAddress || test.refused || test.silent);
  const toDetails = () => {
    test.reset();
    create.reset();
    go("details");
  };
  const at = { kind: 0, details: 1, test: 2, sitemap: -1 }[step];
  const heading = {
    kind: "Where should chai look?",
    details: QUESTIONS[value.kind],
    test: !otherAddress
      ? test.phase === "idle"
        ? "Where could you work?"
        : testWords(test, byDistance ?? [])
      : test.badAddress
        ? "Chai could not find jobs there"
        : "This site does not answer chai",
    sitemap: "Test a careers sitemap",
  }[step];
  const keep = (main = true) => (
    <Button
      main={main}
      busy={saving && "Saving"}
      disabled={offline}
      onClick={() => void save()}
    >
      {edit ? "Save" : KEEP[value.kind]}
    </Button>
  );

  return (
    <Over title={title} onClose={leave}>
      <div ref={page} className="stack source-editor">
        {at >= 0 && !edit && <StepBar steps={STEPS} now={at} />}
        <h2 className="ch-sign" tabIndex={-1} aria-live="polite">
          {heading}
        </h2>
        {kept &&
          differences(value, start).length > 0 &&
          step !== "test" &&
          step !== "sitemap" && (
            <p>
              This is what you typed before.{" "}
              <TextButton
                onClick={() => {
                  draft.change({ ...start, kind: value.kind });
                  test.reset();
                }}
              >
                {edit ? "Take the saved one" : "Begin again"}
              </TextButton>
            </p>
          )}
        {conflict && (
          <Changed
            mine={withTyped(value, word)}
            other={from}
            onMine={async () => {
              await readAgain();
              update.reset();
              const now = sourceNow(opened!.id);
              setOpened(now);
              if (now) {
                draft.change({ ...value, version: now.version });
                if (byDistance) test.reset();
              }
            }}
            onOther={async () => {
              await readAgain();
              update.reset();
              draft.reset();
              onClose();
            }}
          />
        )}
        {step === "kind" ? (
          <>
            <Choice
              label="Where should chai look?"
              options={KINDS}
              value={value.kind}
              onChange={(chosen) => change({ kind: chosen })}
            />
            {owner && (
              <div>
                <TextButton
                  onClick={() => {
                    sitemap.clear();
                    go("sitemap");
                  }}
                >
                  For experts: test a careers sitemap
                </TextButton>
              </div>
            )}
          </>
        ) : step === "details" ? (
          <form
            id="source-details"
            className="stack"
            noValidate
            onSubmit={(event) => {
              event.preventDefault();
              if (edit) void save();
              else look();
            }}
          >
            <fieldset className="bare stack" disabled={saving}>
              <Details
                key={`${value.kind}${narrowed}`}
                draft={value}
                edit={edit}
                submitted={submitted}
                errors={errors}
                onChange={change}
                narrowed={narrowed}
                board={board}
                titles={titlesIn(work).join(", ")}
              />
            </fieldset>
          </form>
        ) : step === "test" ? (
          // What is ticked while chai saves, or before the person has decided
          // between two versions, would be lost.
          <fieldset className="bare stack" disabled={saving || conflict}>
            <Suspense>
              <Tested
                test={test}
                draft={value}
                fresh={!opened}
                unread={unread}
                word={word}
                onWord={setWord}
                onCities={(cities) => {
                  setWord("");
                  draft.change({ ...value, places: { cities } });
                  test.reset();
                }}
                onPlaces={(places) => {
                  // The list stays: only its numbers and titles follow the ticks.
                  draft.change({ ...value, places });
                  if (value.places || places.length) void test.narrow(places);
                }}
                onNarrow={() => go("details", true)}
                onCompany={
                  value.kind === "search" && !edit
                    ? () => {
                        change({ kind: "company" });
                        go("details");
                      }
                    : undefined
                }
              />
            </Suspense>
          </fieldset>
        ) : owner ? (
          <SitemapFields preview={sitemap} />
        ) : (
          <p>
            <strong>{NOT_OWNER}</strong>
          </p>
        )}
        {error && !unread && (
          <NotDone
            error={error}
            what="It is not saved."
            unsure={`Try again${edit ? "" : ", the source is added only once"}.`}
          >
            {error instanceof ApiError && (error.fields[0] || error.message)}
          </NotDone>
        )}
        {noRoom}
        {/* A new row of buttons for each step: a press must not reach the next. */}
        <div className={cx("foot", step === "test" && "edge")} key={step}>
          {step === "kind" ? (
            <>
              <TextButton onClick={() => onClose()}>Cancel</TextButton>
              <Button main onClick={() => go("details")}>
                Go on
              </Button>
            </>
          ) : step === "details" ? (
            edit ? (
              <>
                <TextButton onClick={() => onClose()}>Cancel</TextButton>
                <span className="ch-acts">
                  <Button onClick={look}>Test it</Button>
                  {!changedDistance && keep()}
                </span>
              </>
            ) : (
              <>
                {from ? (
                  <TextButton onClick={() => onClose()}>Cancel</TextButton>
                ) : (
                  <Button onClick={() => go("kind")}>Back</Button>
                )}
                <Button main type="submit" form="source-details">
                  Test it
                </Button>
              </>
            )
          ) : otherAddress && step === "test" ? (
            <>
              <Button onClick={addJob}>Add one job</Button>
              <Button main onClick={toDetails}>
                Change the address
              </Button>
            </>
          ) : step === "test" ? (
            <>
              <Button disabled={saving} onClick={toDetails}>
                Back
              </Button>
              {unread ||
              test.phase === "idle" ||
              (value.kind === "company" &&
                byDistance &&
                (test.error ||
                  test.result?.diagnostics.some(
                    (d) => d.state === "error" || d.state === "deferred",
                  ))) ? (
                <Button
                  key="again"
                  main
                  disabled={byDistance?.some(cityError)}
                  onClick={look}
                >
                  Test it again
                </Button>
              ) : (
                // The person's own places are not ticked yet.
                ((value.kind !== "company" && !byDistance) ||
                  test.phase !== "listing") &&
                keep()
              )}
            </>
          ) : (
            <>
              <Button
                onClick={() => {
                  sitemap.clear();
                  go("kind");
                }}
              >
                Back
              </Button>
              <Button
                main
                busy={sitemap.pending && "Testing"}
                disabled={!owner || workspace.isFetching}
                onClick={sitemap.run}
              >
                Test it
              </Button>
            </>
          )}
        </div>
      </div>
    </Over>
  );
}

/** The source was saved in another window since the form was opened. */
function Changed({
  mine,
  other,
  onMine,
  onOther,
}: {
  mine: Draft;
  other?: SourceView;
  onMine: () => Promise<void>;
  onOther: () => Promise<void>;
}) {
  const parts = other ? differences(mine, draftOf(other)) : [];
  // A long list of places locks when this appears, and it stands above the list.
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => void box.current!.scrollIntoView({ block: "nearest" }), []);
  return (
    <div ref={box} className="ch-trouble stack" role="alert">
      <div className="ch-lead">This source was changed in another window</div>
      <p>Your own changes are still here. Look at both before you decide.</p>
      {parts.length > 0 && (
        <div className="ch-two">
          {(["mine", "other"] as const).map((side) => (
            <div key={side}>
              <strong>
                {side === "mine" ? "Yours" : "In the other window"}
              </strong>
              <ul>
                {parts.map((part) => (
                  <li key={part.mine}>{part[side]}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
      <div className="ch-acts">
        <Button onClick={() => void onOther()}>Take the other one</Button>
        <Button main onClick={() => void onMine()}>
          Keep mine
        </Button>
      </div>
    </div>
  );
}
