import { useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { focusPage } from "../../shell/Main";
import { OldData } from "../../shell/OldData";
import { href } from "../../shell/router";
import { named, plural } from "../../ui/format";
import { Button, CloseButton, TextButton } from "../../ui/Button";
import { useOffline } from "../../ui/Frame";
import { Address } from "../../ui/Address";
import { hostOf } from "../../ui/host";
import { Over } from "../../ui/Over";
import { GoesAndStays, Sheet } from "../../ui/Sheet";
import { useSlip } from "../../ui/Slip";
import { NotDone, Trouble } from "../../ui/Trouble";
import { within } from "./city";
import { Check } from "./Checks";
import { kindOf, list, refusal, siteRisks, type SourceView } from "./model";
import { TermsNotice } from "./Terms";
import { useChecksOf, useDeleteSource, useSiteTerms } from "./queries";
import { useStartNotice } from "./StartNotice";
import type { SourceActions } from "./useSourceActions";
import { atTime } from "./waiting";
import {
  everyWords,
  failure,
  isTyped,
  notStarted,
  pausedSearch,
  onlySome,
  scheduleWords,
  type Standing,
} from "./words";

/** The second press of a double click would do the opposite of the first. */
const once = (run: () => void) => (event: { detail: number }) => {
  if (event.detail < 2) run();
};

/** What is wrong or going on with a source, then what chai does next. */
function Words({
  source,
  is,
  first,
}: {
  source: SourceView;
  is: Standing;
  /** Which sites of a search refused, when that is known. */
  first: string;
}) {
  const next = source.next_run_at && atTime(source.next_run_at);
  const start = useStartNotice();
  if (is.is === "failed" && source.access_refused)
    return (
      <>
        <div className="ch-lead">{is.line}</div>
        <p>
          Personio refused access. Chai will not check this employer again on
          its own.{" "}
          {source.managed
            ? "You can change this employer in the reviewed sources."
            : "To check again, press Try now."}
        </p>
      </>
    );
  const seen = source.detect?.p50_s;
  /** Said in every state in which chai looks again by itself. */
  const again = next
    ? is.is === "failed"
      ? `Chai tries again ${next}.`
      : `Chai looks again ${next}.`
    : "";
  const trouble = failure(source.last_error ?? "");
  const said: Record<Standing["is"], [title: string, ...ReactNode[]]> = {
    failed: [
      trouble.title,
      trouble.said,
      first,
      again,
      "Your jobs are not affected.",
      !trouble.blocked &&
        (source.managed
          ? "If this goes on, take it off the reviewed sources."
          : "If this goes on, look at its address with Edit."),
    ],
    unable: [
      "Chai cannot check this source by itself",
      "The site does not give the text of its ads. The jobs you have from it stay.",
    ],
    paused: [
      is.line,
      source.managed
        ? "Chai does not look there. You choose it in the reviewed sources."
        : isTyped(source) && !hostOf(source.url)
          ? "Chai does not open this address, because it can be read in two ways. Put it right with Edit."
          : isTyped(source) && notStarted(source)
            ? "Look at the address. If it looks right, start it. Until then chai does not open it."
            : "Chai does not look there until you let it go on. Its jobs stay.",
    ],
    held: [
      "It waits because all checks are paused",
      "Let them go on, and chai starts with the ones that wait.",
    ],
    waiting: [
      is.line,
      "Chai asks each site slowly, one source after the other.",
    ],
    checking: [is.line, "New ads appear in Jobs while chai reads."],
    new: ["Not checked yet", again],
    works: [
      is.line,
      // The numbers in the list and of this check do not add up otherwise.
      kindOf(source) === "search" &&
        "An ad that two searches find counts for the first one.",
      again,
      typeof seen === "number" &&
        `It usually finds an ad ${everyWords(minutesOf(seen))} after it came out.`,
    ],
  };
  const [title, ...rest] = said[is.is];
  return (
    <>
      <div className="ch-lead">{title}</div>
      <p>
        {rest.filter(Boolean).join(" ")}
        {source.enabled &&
          (start ? (
            <> {start}</>
          ) : (
            source.managed &&
            !source.access_refused &&
            ` Chai looks there ${scheduleWords(source)}.`
          ))}
      </p>
      {is.is === "paused" && isTyped(source) && <Address url={source.url} />}
    </>
  );
}

/** Whole minutes, then whole hours, then whole days. */
function minutesOf(seconds: number) {
  const minutes = Math.max(1, Math.round(seconds / 60));
  if (minutes < 60) return minutes;
  return minutes < 2880
    ? Math.round(minutes / 60) * 60
    : Math.round(minutes / 1440) * 1440;
}

/** Before a source is deleted: what goes and what stays. */
function Delete({
  source,
  onPause,
  onClose,
  onDeleted,
}: {
  source: SourceView;
  onPause?: () => void;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const { say } = useSlip();
  const remove = useDeleteSource();
  const found = source.counts?.found ?? 0;
  /** The list is read again before this ends, and then the source is gone. */
  async function forGood() {
    try {
      await remove.mutateAsync(source);
    } catch {
      return; // `remove.error` says it.
    }
    say({
      text: (
        <>
          Deleted <strong>{source.name}</strong>. Its jobs stay.
        </>
      ),
    });
    onDeleted();
  }
  return (
    <Over title="Delete for good" onClose={onClose}>
      <h2 className="ch-sign">Delete {source.name}?</h2>
      <GoesAndStays
        goes={["What it looks for, and how often", "The list of its checks"]}
        stays={[
          found ? `The ${plural(found, "job")} it found` : "All your jobs",
          "Your applications and papers",
        ]}
      />
      {remove.error && (
        <NotDone
          error={remove.error}
          what="It is not deleted."
          unsure="It may be done already. Look at the list before you try again."
        >
          {refusal(remove.error)}
        </NotDone>
      )}
      <div className="foot">
        {source.enabled && (
          <Button
            disabled={!onPause}
            onClick={() => {
              onClose();
              onPause?.();
            }}
          >
            Pause it instead
          </Button>
        )}
        <Button
          busy={remove.isPending && "Deleting"}
          onClick={() => void forGood()}
        >
          Delete for good
        </Button>
      </div>
    </Over>
  );
}

/** The last checks of this source. */
function Recent({
  checks,
  actions,
  failed,
}: {
  checks: ReturnType<typeof useChecksOf>;
  actions: SourceActions;
  /** The sheet begins with why the last check did not work. */
  failed: boolean;
}) {
  return (
    <div>
      <h2 className="ch-sign">Recent checks</h2>
      <OldData reads={[checks]} />
      {checks.data ? (
        checks.data.length ? (
          <div className="ch-rows">
            {checks.data.map((check, index) => (
              <Check
                key={check.id}
                check={check}
                actions={actions}
                brief={failed && index === 0}
              />
            ))}
          </div>
        ) : (
          <p>Nothing was checked yet.</p>
        )
      ) : checks.isError ? (
        <Trouble short="Could not load them.">
          <TextButton onClick={() => void checks.refetch()}>
            Try again
          </TextButton>
        </Trouble>
      ) : (
        <p role="status">Loading them.</p>
      )}
    </div>
  );
}

/** One source beside the list: how it stands, what to do, its last checks. */
export default function Chosen({
  source,
  is,
  actions,
  onClose,
}: {
  source: SourceView;
  is: Standing;
  actions: SourceActions;
  onClose: () => void;
}) {
  const offline = useOffline();
  const checks = useChecksOf(source.id);
  const [deleting, setDeleting] = useState(false);
  const { checking, collection, stopping, switching } = actions;
  const terms = useSiteTerms();
  const sites = pausedSearch(source) ? list(source.config.providers) : [];
  const clear =
    (!isTyped(source) || !!hostOf(source.url)) &&
    sites.every((id) => terms.some((site) => site.site === id));
  const places = list(source.filters.locations);
  const around = source.around;
  const active = ["checking", "waiting", "held"].includes(is.is);
  const run = source.last_run?.id;
  const stop = active && typeof run === "string" && (
    <Button
      disabled={offline || (!!stopping && stopping !== run)}
      busy={stopping === run && "Stopping"}
      onClick={() => actions.stop(run, source.name)}
    >
      Stop
    </Button>
  );
  const toggleBusy =
    switching?.source.id === source.id &&
    (switching.enabled ? "Going on" : "Pausing");
  const toggleDisabled = offline || (!!switching && !toggleBusy);
  const checkBusy = checking === source.id && "Starting";
  const checkDisabled = offline || (!!checking && !checkBusy);
  const check = once(() => actions.check(source));
  return (
    <Sheet title={source.name} end={<CloseButton onClick={onClose} />}>
      <Words
        source={source}
        is={is}
        first={is.is === "failed" ? onlySome(source, checks.data?.[0]) : ""}
      />
      {siteRisks(terms, sites).map((site) => (
        <TermsNotice key={site.name} site={site} />
      ))}
      {source.circle_error && <Trouble short={source.circle_error} />}
      {source.circles?.map((city, index) => (
        <p key={index}>{within(city)}</p>
      ))}
      {!source.managed && places.length > 0 && (
        <p>
          Keeps ads in <bdi>{named(places, 6)}</bdi>
          {around.length > 0 &&
            (places.length === 1 ? (
              " and towns around it"
            ) : (
              <>
                , and in towns around <bdi>{named(around, 6)}</bdi>
              </>
            ))}
          .
        </p>
      )}
      <div className="ch-acts">
        {is.is === "held" && (
          <Button
            main
            disabled={offline}
            busy={collection.pending && "Going on"}
            onClick={once(collection.toggle)}
          >
            Go on with all checks
          </Button>
        )}
        {source.managed ? (
          <a className="ch-btn" href={href("reviewed")}>
            Change it in the reviewed sources
          </a>
        ) : is.is === "paused" ? (
          clear && (
            <Button
              main
              disabled={toggleDisabled}
              busy={toggleBusy}
              onClick={once(() => actions.toggle(source))}
            >
              {notStarted(source) ? "Start it" : "Go on"}
            </Button>
          )
        ) : (
          is.is !== "unable" && (
            <Button
              main
              disabled={checkDisabled}
              busy={
                active
                  ? is.is === "checking"
                    ? "Checking"
                    : "Waiting"
                  : checkBusy
              }
              onClick={check}
            >
              {is.is === "failed" ? "Try now" : "Check now"}
            </Button>
          )
        )}
        {!source.managed && (
          <a className="ch-btn" href={href("source", {}, { edit: source.id })}>
            Edit
          </a>
        )}
        {stop}
      </div>
      <Recent checks={checks} actions={actions} failed={is.is === "failed"} />
      {!source.managed && (
        <div className="ch-acts">
          {source.automatic_collection &&
            source.kind !== "auto" &&
            clear &&
            (is.is === "paused" ? (
              <TextButton
                disabled={checkDisabled}
                busy={checkBusy}
                onClick={check}
              >
                Check it once
              </TextButton>
            ) : (
              <TextButton
                disabled={toggleDisabled}
                busy={toggleBusy}
                onClick={once(() => actions.toggle(source))}
              >
                {source.enabled ? "Pause" : "Go on"}
              </TextButton>
            ))}
          <a className="ch-link" href={href("source", {}, { copy: source.id })}>
            Copy it
          </a>
          <TextButton
            atComputer
            disabled={offline}
            onClick={() => setDeleting(true)}
          >
            Delete, its jobs stay
          </TextButton>
        </div>
      )}
      {deleting && (
        <Delete
          source={source}
          onPause={switching ? undefined : () => actions.toggle(source)}
          onClose={() => setDeleting(false)}
          onDeleted={() => {
            // The question has to be gone before the page can take the focus.
            flushSync(onClose);
            focusPage();
          }}
        />
      )}
    </Sheet>
  );
}
