// What I look for: what the person wants and rules out, the languages they
// speak, where they live, and when chai reminds them of an application.
import { useId, useState } from "react";
import { isConflict } from "../../query/mutation";
import {
  usePreferences,
  useSaveSettings,
  useUnspokenNewJobs,
  type Settings,
} from "../../query/preferences";
import { href } from "../../shell/router";
import { Check, Input } from "../../ui/Field";
import { plural } from "../../ui/format";
import { useChoice } from "../../ui/look";
import { useSlip } from "../../ui/Slip";
import { Languages } from "../../ui/Words";
import { useProfile } from "../profile/data";
import { aboutFrom } from "../setup/model";
import { Country } from "./Country";
import { Page } from "./Page";
import { PAGES, wholeDays } from "./model";

export default function LookFor() {
  return (
    <Page
      title="What I look for"
      lead="Plain sentences are fine. You and AI both go by them."
      back={{ to: "jobs", name: "Jobs" }}
      sections={PAGES.look}
    >
      {(settings) => (
        <div className="cols pr-pair">
          <Spoken settings={settings} />
          <NoAnswer settings={settings} />
          <Lives settings={settings} />
        </div>
      )}
    </Page>
  );
}

/** Save one setting, and say it when that did not work. */
function useSave(settings: Settings) {
  const { say } = useSlip();
  const save = useSaveSettings();
  return {
    busy: save.isPending,
    save: (
      change: Partial<
        Pick<
          Settings,
          "spoken_languages" | "country" | "ask_again_days" | "no_reply_days"
        >
      >,
      done?: string,
    ) =>
      save.mutate(
        { expected_version: settings.version, ...change },
        {
          onSuccess: () => done && say({ text: done }),
          onError: (error) =>
            say({
              text: isConflict(error)
                ? "This was changed in another window. Here is how it is now. Try again."
                : `This was not kept. ${error.message}`,
              stays: "refused",
            }),
        },
      ),
  };
}

/** The languages the person speaks, and the jobs that ask for others. */
function Spoken({ settings }: { settings: Settings }) {
  const id = useId();
  const { save, busy } = useSave(settings);
  const spoken = settings.spoken_languages;
  const [only, setOnly] = useChoice("my-languages");
  const jobs = useUnspokenNewJobs(spoken.length > 0);
  return (
    <section className="stack s" aria-labelledby={id}>
      <h2 className="ch-sign" id={id}>
        Languages I speak
      </h2>
      <Languages
        value={spoken}
        disabled={busy}
        onChange={(spoken_languages) => {
          save({ spoken_languages });
          if (!spoken_languages.length) setOnly("no");
        }}
      />
      <p className="ch-soft">
        This says which languages you speak, not how well.{" "}
        <a href={href("profile", {}, { part: "languages" })}>
          Write your levels in Profile
        </a>
      </p>
      {spoken.length > 0 ? (
        <>
          <Check
            checked={only === "yes"}
            onChange={(event) => setOnly(event.target.checked ? "yes" : "no")}
          >
            Hide new jobs that need another language{" "}
            {jobs && (
              <span className="ch-soft">
                ({only === "yes" ? "hides" : "would hide"} {jobs.hidden} of{" "}
                {jobs.total})
              </span>
            )}
          </Check>
          <p className="ch-soft">
            Only a job check can say which languages you need. Unchecked jobs
            stay in the list.
          </p>
        </>
      ) : (
        <p className="ch-soft">
          AI goes by them when it checks a job, and you can hide jobs that need
          another one.
        </p>
      )}
    </section>
  );
}

/** The country the person lives in. */
function Lives({ settings }: { settings: Settings }) {
  const id = useId();
  const { save, busy } = useSave(settings);
  const { data: profile } = useProfile();
  const { data } = usePreferences();
  return (
    <section className="stack s" aria-labelledby={id}>
      <h2 className="ch-sign" id={id}>
        Where I live
      </h2>
      <Country
        value={settings.country}
        from={
          profile && data
            ? [profile.location ?? "", aboutFrom(profile, data).place]
            : []
        }
        disabled={busy}
        onChange={(country) => save({ country })}
      />
    </section>
  );
}

/** When chai reminds the person of an application without an answer. */
function NoAnswer({ settings }: { settings: Settings }) {
  const id = useId();
  const { save } = useSave(settings);
  const { ask_again_days: ask, no_reply_days: close } = settings;
  return (
    <section className="stack s" aria-labelledby={id}>
      <h2 className="ch-sign" id={id}>
        When nobody answers
      </h2>
      <Days
        key={`ask-${ask}`}
        before="Ask me again after"
        label="Days until asking again"
        value={ask}
        wrong={(days) =>
          days > close &&
          `This is after chai offers to close it, on day ${close}.`
        }
        onKeep={(days) =>
          save(
            { ask_again_days: days },
            `Chai asks you again after ${plural(days, "day")}.`,
          )
        }
      />
      <Days
        key={`close-${close}`}
        before="Offer to close it after"
        label="Days until closing"
        value={close}
        wrong={(days) =>
          days < ask && `This is before chai asks you again, on day ${ask}.`
        }
        onKeep={(days) =>
          save(
            { no_reply_days: days },
            `Chai offers to close it after ${plural(days, "day")}.`,
          )
        }
      />
      <p className="ch-soft">Nothing closes by itself.</p>
    </section>
  );
}

/** A number of days in a sentence, kept when its field is left. */
function Days({
  before,
  label,
  value,
  wrong,
  onKeep,
}: {
  before: string;
  label: string;
  value: number;
  /** Why this number does not go, if it does not. */
  wrong: (days: number) => string | false;
  onKeep: (days: number) => void;
}) {
  const id = useId();
  const [typed, setTyped] = useState(String(value));
  const [why, setWhy] = useState<string | false>(false);
  /** Read what is typed, and keep it if it is another number of days. */
  function take() {
    const days = wholeDays(typed);
    const no = days
      ? wrong(days)
      : "Write a whole number of days from 1 to 365.";
    setWhy(no);
    if (days && !no && days !== value) onKeep(days);
  }
  return (
    <>
      <div className="ch-date">
        {before}{" "}
        <Input
          className="y"
          inputMode="numeric"
          aria-label={label}
          aria-invalid={why ? true : undefined}
          aria-describedby={why ? id : undefined}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          onBlur={take}
          onKeyDown={(event) => event.key === "Enter" && take()}
        />{" "}
        days
      </div>
      {why && (
        <strong role="alert" id={id}>
          {why}
        </strong>
      )}
    </>
  );
}
