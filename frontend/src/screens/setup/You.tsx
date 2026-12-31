import {
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import type { Schema } from "../../api/client";
import { isConflict } from "../../query/mutation";
import { href, navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { countryName } from "../../ui/countries";
import { hasDraft } from "../../ui/drafts";
import { Check, Field, Input, Textarea } from "../../ui/Field";
import { NotDone } from "../../ui/Trouble";
import { languageName } from "../../ui/languages";
import { Languages } from "../../ui/Words";
import { CityPicker, cityError } from "../sources/CityPicker";
import { cityName, cityDraft, type CityDraft } from "../sources/city";
import { Country } from "../preferences/Country";
import { clashes, type Field as AnswerField } from "./answers";
import { useAnswer, useSaveAnswer } from "./data";
import type { FromCv } from "./fromCv";
import {
  aboutFrom,
  BEGINS,
  otherSentences,
  QUESTIONS,
  sectionOf,
  type Question,
} from "./model";
import { apart, together } from "./work";

const TITLES: Record<Question, string> = {
  name: "What is your name?",
  work: "What work do you look for?",
  place: "Where do you want to work?",
  languages: "Which languages do you speak?",
};

const LABELS = {
  name: "Your name",
  place: "The place",
  work: "The work",
  languages: "Languages",
  country: "The country",
  city: "The city",
  ruledOut: "What you rule out",
};

/** Show the competing answer with the names used in the form. */
function savedWords(field: AnswerField, text: string) {
  if (field === "city") {
    const { picked, km }: CityDraft = JSON.parse(text);
    return picked ? `Within ${km} km of ${cityName(picked)}` : "Not said";
  }
  if (!text) return "Not said";
  if (field === "country") return countryName(text);
  if (field === "languages")
    return text.split(" ").map(languageName).join(", ");
  return text;
}

/** A second press sooner than this came before the notice could be read. */
const READ_MS = 700;

/** Go to a question. After the ones chai keeps comes who walks the street. */
const goTo = (question: Question | "who" = "who") =>
  navigate(href("setup", {}, { step: "about", ask: question }));

/** One of the questions whose answer chai keeps. It is kept before the next one comes. */
export default function You({
  ask,
  cv,
  profile,
  preferences,
}: {
  ask: Question;
  /** What Profile has for it. Then name and languages are asked together. */
  cv: FromCv | null;
  profile: Schema<"Profile">;
  preferences: Schema<"Preferences">;
}) {
  const about = aboutFrom(profile, preferences);
  const asks = QUESTIONS.filter((one) => !cv || one !== "languages");
  const save = useSaveAnswer(preferences);
  const { settings } = preferences;
  const spoken = about.languages.join(" ");
  const looking = sectionOf(preferences, "looking_for")!.version;
  const saved = {
    name: { text: about.name, version: profile.version },
    work: { text: about.work, version: looking },
    place: { text: about.place, version: looking },
    languages: { text: spoken, version: settings.version },
    country: { text: settings.country, version: settings.version },
    ruledOut: {
      text: "",
      version: sectionOf(preferences, "ruled_out")!.version,
    },
  };
  const second =
    ask === "name" ? "languages" : ask === "place" ? "country" : "ruledOut";
  const first = useAnswer(ask, saved[ask], save);
  const beside = useAnswer(second, saved[second], save);
  const city = useAnswer(
    "city",
    {
      text: JSON.stringify(cityDraft(settings.city)),
      version: settings.version,
    },
    save,
  );
  const choice: CityDraft = JSON.parse(city.text);
  const placeWords = useRef<HTMLInputElement>(null);
  const [submitted, setSubmitted] = useState(false);
  const answers =
    ask === "place"
      ? [first, beside, city]
      : ask === "languages" || (ask === "name" && !cv)
        ? [first]
        : [first, beside];
  const { text, change: type } = first;
  const ruledOut = ask === "work" ? beside.text : "";
  const jobs = ask === "work" && cv ? cv.jobs : [];
  /** The past jobs that are ticked, and the other words of the same answer. */
  const split = () => ({
    text,
    ...apart(
      text,
      jobs.map(({ title }) => title),
    ),
  });
  const [wish, setWish] = useState(split);
  if (wish.text !== text) setWish(split());
  /** Show the name from the profile until another is typed. */
  const [given] = useState(
    () => cv && ask === "name" && about.name && !first.draft,
  );
  const [ruling, setRuling] = useState(!!ruledOut);
  const [nameless, setNameless] = useState(false);
  /** Somebody went on without a language. The second time they mean it. */
  const [silent, setSilent] = useState(false);
  const notice = useRef<HTMLParagraphElement>(null);
  /** When the last press came that went on without a language. */
  const pressed = useRef(0);
  // The notice and the first box below it are in sight, above the news and the dock.
  useLayoutEffect(() => {
    if (silent) notice.current?.scrollIntoView({ block: "center" });
  }, [silent]);
  const at = asks.indexOf(ask);
  const next = () => goTo(asks[at + 1]);

  /** Tick a past job or type other work: both are one answer. */
  function look(change: Partial<typeof wish>) {
    const now = { ...wish, ...change };
    now.text = together(now.again, now.other);
    setWish(now);
    type(now.text);
  }

  /** Keep the answer, then ask the next question. */
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (ask === "place" && cityError(choice)) {
      setSubmitted(true);
      event.currentTarget
        .querySelector<HTMLInputElement>(
          choice.picked ? '[inputmode="numeric"]' : "input",
        )
        ?.focus();
      return;
    }
    const missing = ask === "name" && !text.trim();
    setNameless(missing);
    if (missing)
      return document.querySelector<HTMLElement>("[data-focus]")?.focus();
    if (save.busy) return;
    if (cv && ask === "name" && !beside.text) {
      // Also a held key begins to count again with each press.
      const soon = event.timeStamp - pressed.current < READ_MS;
      pressed.current = event.timeStamp;
      if (!silent) {
        setSilent(true);
        return event.currentTarget
          .querySelector<HTMLElement>("[role=group] input")
          ?.focus({ preventScroll: true });
      }
      if (soon) return;
    }
    save.mutate(answers, {
      // What was typed since then is not kept yet.
      onSuccess: () => {
        if (!answers.some(({ key }) => hasDraft(key))) next();
      },
    });
  }

  /** The sentences of the work and of the place, as they will stand there. */
  const sentences = (["work", "place"] as const)
    .map((one) => [BEGINS[one], (one === ask ? text : about[one]).trim()])
    .filter(([, answer]) => answer)
    .map((sentence) => `“${sentence.join("")}”`);
  const preview = sentences.length > 0 && (
    <p>
      <strong>Chai keeps it like this:</strong> {sentences.join(" and ")}
    </p>
  );
  /** The languages someone speaks, and before them those of the profile to tick. */
  function languages(value: string, keep: (value: string) => void) {
    const codes = value.split(" ").filter(Boolean);
    const named = cv?.languages ?? [];
    const isNamed = (code: string) => named.some((one) => one.code === code);
    return (
      <>
        {silent && (
          <p ref={notice} role="alert">
            <strong>
              No language is {named.length > 0 && "ticked or "}added yet.
            </strong>{" "}
            Press “Go on” again to go on without.
          </p>
        )}
        {named.length > 0 && (
          <div className="stack" role="group" aria-labelledby="cv-names">
            <p id="cv-names">
              <strong>Your profile names these languages.</strong> Tick what you
              speak well enough for work.
            </p>
            <div className="ch-rows">
              {named.map(({ code, says }) => (
                <Check
                  key={code}
                  checked={codes.includes(code)}
                  onChange={({ target }) =>
                    keep(
                      [
                        ...codes.filter((one) => one !== code),
                        ...(target.checked ? [code] : []),
                      ].join(" "),
                    )
                  }
                >
                  <strong>{languageName(code)}</strong>{" "}
                  {says && <span className="ch-soft any">“{says}”</span>}
                </Check>
              ))}
            </div>
          </div>
        )}
        {cv && cv.unread.length > 0 && (
          <p className="ch-soft any">
            Your profile also says{" "}
            {cv.unread.map((one) => `“${one}”`).join(", ")}. Add below what is
            missing.
          </p>
        )}
        <Field
          group
          label={
            named.length
              ? "Other languages you speak"
              : cv
                ? "Languages you speak"
                : "Languages"
          }
          hint="AI goes by them when it checks a job, and you can hide jobs that need another one."
        >
          <Languages
            value={codes.filter((code) => !isNamed(code))}
            onChange={(other) =>
              keep([...new Set([...codes.filter(isNamed), ...other])].join(" "))
            }
          />
        </Field>
      </>
    );
  }
  const asked: Record<Question, ReactNode> = {
    name: (
      <>
        <Field
          label="Your name"
          error={nameless && !text.trim() && "Chai needs your name."}
          hint="It goes on your CVs and letters."
        >
          <Input
            data-focus=""
            autoComplete="name"
            maxLength={200}
            value={text}
            onChange={(event) => type(event.target.value)}
          />
        </Field>
        {cv &&
          languages(beside.text, (text) => {
            setSilent(false);
            beside.change(text);
          })}
      </>
    ),
    work: (
      <>
        {jobs.length > 0 && (
          <div className="stack" role="group" aria-labelledby="worked-as">
            <p id="worked-as">
              <strong>You worked as these.</strong> Tick only what you still
              look for.
            </p>
            <div className="ch-rows">
              {jobs.map(({ title, dates }) => (
                <Check
                  key={title}
                  checked={wish.again.includes(title)}
                  onChange={({ target }) =>
                    look({
                      again: jobs
                        .map((job) => job.title)
                        .filter((one) =>
                          one === title
                            ? target.checked
                            : wish.again.includes(one),
                        ),
                    })
                  }
                >
                  <strong className="any">{title}</strong>{" "}
                  <span className="ch-soft">{dates}</span>
                </Check>
              ))}
            </div>
          </div>
        )}
        <Field
          label={
            jobs.length
              ? "Other work you look for, in your own words"
              : "In your own words"
          }
          hint={`${jobs.length ? "" : "One word is enough, and you can change it any time. "}Name all the work you would do: with AI turned on, ads for completely different work are hidden.`}
        >
          <Textarea
            // With past jobs the question begins above them.
            data-focus={jobs.length ? undefined : ""}
            rows={2}
            maxLength={300}
            placeholder={
              jobs.length
                ? "Solutions engineer"
                : "Backend engineer, platform engineer"
            }
            value={wish.other}
            onChange={(event) => look({ other: event.target.value })}
          />
        </Field>
        {preview}
        <div className="more stack">
          {!jobs.length && (
            <p>
              Two or three job titles work best, like “Softwareentwickler,
              Software engineer”.
            </p>
          )}
          {otherSentences(preferences) > 0 && (
            <p>
              <a className="ch-link" href={href("preferences")}>
                What I look for
              </a>{" "}
              says more already. It stays as it is.
            </p>
          )}
          {ruling ? (
            <Field
              label="What do you rule out?"
              hint="One sentence. AI goes by it when it checks a job."
            >
              <Input
                autoFocus={!ruledOut}
                maxLength={300}
                placeholder="Jobs that need fluent French"
                value={ruledOut}
                onChange={(event) => beside.change(event.target.value)}
              />
            </Field>
          ) : (
            <div>
              <TextButton onClick={() => setRuling(true)}>
                There is something I rule out
              </TextButton>
            </div>
          )}
        </div>
      </>
    ),
    place: (
      <>
        <CityPicker
          value={choice}
          onChange={(next) => {
            city.change(JSON.stringify(next));
            setSubmitted(false);
          }}
          submitted={submitted}
          unknown="Clear the city and write the town in your own words below."
        />
        <p>To change where a saved source looks, edit it in Sources.</p>
        <Field
          label="In your own words"
          hint="Other places or remote work. Leave the city and this line empty for any place."
        >
          <Input
            ref={placeWords}
            maxLength={300}
            placeholder="Amsterdam, or remote in Europe"
            value={text}
            onChange={(event) => type(event.target.value)}
          />
        </Field>
        {cv?.town && !text.toLowerCase().includes(cv.town.toLowerCase()) && (
          <p>
            You live in <strong>{cv.town}</strong>.{" "}
            <TextButton
              onClick={() => {
                type([cv.town, text.trim()].filter(Boolean).join(", "));
                placeWords.current?.focus();
              }}
            >
              Put it in
            </TextButton>
          </p>
        )}
        {preview}
        <Country
          value={beside.text}
          from={[profile.location ?? "", text]}
          onChange={beside.change}
        />
      </>
    ),
    languages: languages(text, type),
  };
  const failed = save.failure?.field;
  const kept = save.failure?.kept && `${LABELS[save.failure.kept]} is kept`;
  const refused =
    failed === "city"
      ? "The city is not kept."
      : failed === "languages"
        ? "The languages are not kept."
        : failed === "country"
          ? "The country is not kept."
          : failed === "ruledOut"
            ? "What you rule out is not kept."
            : "Your answer was not kept.";
  const partial = {
    name: "Your name is kept, the languages are not.",
    work: "The work is kept, what you rule out is not.",
    place:
      failed === "city"
        ? kept + ". The city is not kept."
        : "The place is kept, the country is not.",
    languages: refused,
  };
  return (
    <form className="contents" noValidate onSubmit={submit}>
      <div className="stack s">
        <h1 className="ch-sign" tabIndex={-1}>
          {given ? "Is this right?" : TITLES[ask]}
        </h1>
        {given && (
          <p>Chai has this name for you. Change it if it is not right.</p>
        )}
      </div>
      {asked[ask]}
      <p className="ch-soft">
        {cv
          ? `Question ${at + 1} of 4: name and languages, work, place, who walks your street.`
          : `Question ${at + 1} of 5: name, work, place, languages, who walks your street.`}{" "}
        Only your name is needed.
      </p>
      {save.error && save.failure && (
        <NotDone
          error={save.error}
          what={kept ? partial[ask] : refused}
          unsure={`${kept ? kept + ". " : ""}Your answer still stands here. Press “Go on” again.`}
        >
          {isConflict(save.error)
            ? failed === "country" ||
              failed === "city" ||
              failed === "languages"
              ? "Your settings were changed in another window. Press “Go on” again."
              : "It was changed in another window. Look at it and press “Go on” again."
            : `${save.error.message} It still stands here. Press “Go on” again.`}
        </NotDone>
      )}
      {answers
        .filter((answer) => answer.shown && clashes(answer))
        .map(({ field, saved }) => (
          <p className="any" key={field}>
            {LABELS[field]} now saved:{" "}
            <strong>{savedWords(field, saved.text)}</strong>. Press “Go on” to
            keep your answer instead.
          </p>
        ))}
      <div className="foot">
        <Button
          onClick={() =>
            at > 0
              ? goTo(QUESTIONS[at - 1])
              : navigate(href("setup", {}, { step: "cv" }))
          }
        >
          Back
        </Button>
        <span className="ch-acts">
          {(ask !== "name" || (about.name && !cv)) && (
            <TextButton onClick={next}>Skip</TextButton>
          )}
          <Button main type="submit" busy={save.busy && "Keeping it"}>
            Go on
          </Button>
        </span>
      </div>
    </form>
  );
}
