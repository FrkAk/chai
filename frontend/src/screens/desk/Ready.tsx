import { useContext, useEffect, useRef, useState } from "react";
import { isConflict } from "../../query/mutation";
import { navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { useChooser } from "../../ui/Field";
import { plural } from "../../ui/format";
import { hostOf } from "../../ui/host";
import { plainKey } from "../../ui/keys";
import { CopyButton } from "../../ui/Paper";
import { SiteLink } from "../../ui/SiteLink";
import { Sheet } from "../../ui/Sheet";
import { Trouble } from "../../ui/Trouble";
import {
  jobOf,
  Moved,
  type Application,
  type ApplicationRow,
  type Revision,
} from "../applications/data";
import { nextReady, queuePlace, versionsOf } from "./queue";
import { sentOn, undoOf } from "../applications/list";
import { nameOf, standOf } from "../applications/words";
import type { DeskSlip } from "./Slips";
import { DeskPage, usePlaces } from "./DeskPage";
import { useRefreshDesk, useRun } from "./cv";
import { ByChai } from "./ByChai";
import { Questions, Requirements, useAsking } from "./AskedFor";
import {
  canStamp,
  justPressed,
  movedAway,
  SavedVersion,
  useAdding,
  useChange,
} from "./data";
import { openHints } from "./hints";
import {
  KIND_LABEL,
  allHere,
  downloadFile,
  papersOf,
  pdfOf,
  useCurrentDocuments,
  wordOf,
  type Kind,
} from "./papers";
import {
  AppliedTo,
  BuildingCard,
  Sill,
  Slip,
  Stands,
  useDeskKey,
} from "./parts";
import { MoreOf } from "./MoreOf";
import { forgetSite, openedSite, siteOpened } from "./opened";
import { LetterHelp } from "./LetterHelp";
import { WithoutPdf } from "./WithoutPdf";
import { deskOf, hintsOf, lookAt } from "./where";
import { shortName } from "./words";

/**
 * Add an optional letter without holding up the sending steps.
 * `all` are its versions. The next file takes the place of one whose PDF never came.
 */
function AddLetter({ app, all }: { app: Application; all: Revision[] }) {
  const { adding, refused, add, stop } = useAdding(
    app,
    "letter",
    all[0] ?? null,
  );
  const chooser = useChooser(add, {
    label: "Your letter as a PDF",
    accept: ".pdf,.tex,.ltx",
    several: true,
  });
  return (
    <div>
      A letter is optional, unless they ask for one.{" "}
      <TextButton busy={!!adding && "Adding"} onClick={chooser.open}>
        Add a PDF<span className="unseen"> as your letter</span>
      </TextButton>{" "}
      {adding && <TextButton onClick={stop}>Stop</TextButton>}
      {refused && <Trouble short={refused.what}>{refused.help}</Trouble>}
      {!adding && !all.length && <LetterHelp />}
      {!adding && <WithoutPdf all={all} />}
      {chooser.field}
    </div>
  );
}

/**
 * Ready to send: take the papers, apply on their site, come back and stamp
 * it. The ad and papers lie beside the steps. The stamp only records
 * what the person did. Then the next ready application opens, or `onLast`.
 */
export default function Ready({
  app,
  refresh,
  stamping,
  queue,
  onStamped,
  onLast,
}: {
  app: Application;
  stamping: boolean;
  refresh: () => Promise<Application>;
  /** All that are ready, once they are read. */
  queue?: ApplicationRow[];
  /** The stamp is on its way: this desk stays until the next one is open. */
  onStamped: (stamped: boolean) => void;
  onLast: (sent: Application | null) => void;
}) {
  const running = app.cv_writing === "running";
  const { data: run } = useRun(app.id, running);
  useRefreshDesk(running && run?.state !== "running" ? run : null);
  const job = jobOf(app);
  const current = useCurrentDocuments(app.id);
  const { send, told, refuse, busy: saving } = useChange(app);
  const busy = stamping || saving;
  const moved = useContext(Moved);
  const places = usePlaces("cv");
  const work = useRef<HTMLDivElement>(null);
  const [slip, setSlip] = useState<DeskSlip | null>(null);
  if (moved && slip === "sent?") setSlip(null);
  const [asking, setAsking] = useAsking(app);
  const [getting, setGetting] = useState<Kind | null>(null);
  const kinds = papersOf(app, current);

  // Follow edits made here, but never silently stamp a version received by polling.
  const [seen, setSeen] = useState(app.version);
  const [saved, setSaved] = useState(app.version);
  /** Record that it was sent, today unless `patch` says another day. It fails when refused. */
  async function stamp(
    patch = sentOn(),
    version = Math.max(seen, saved),
    before = app,
  ) {
    if (moved) throw movedAway();
    const next = queue && nextReady(queue, app.id);
    onStamped(true);
    let sent: Application;
    try {
      // A local save or a refusal can name a version the last refresh missed.
      if (version > before.version) before = await refresh();
      if (!canStamp(before) || !work.current) throw movedAway(slip === "sent");
      sent = await send(patch, version);
    } catch (error) {
      onStamped(false);
      if (isConflict(error)) {
        setSeen(error.currentVersion ?? version);
        // The question may disappear with this desk. Keep the refusal on the page.
        if (slip === "sent?") {
          setSlip((open) => (open === "sent?" ? null : open));
          refuse(error);
        }
      }
      throw error;
    }
    told(<AppliedTo app={sent} />, sent, undoOf(before, sent), () => {
      onLast(null);
      onStamped(false);
      navigate(deskOf(app.id));
    });
    // The person may already be on another desk, with another site open.
    if (!work.current) return;
    forgetSite();
    if (next) navigate(deskOf(next.id));
    else if (queue) onLast(sent);
    // Nobody knows yet whether another one is ready.
    else onStamped(false);
  }
  // Back from their site: ask once whether they sent it.
  const [asks, setAsks] = useState<number | null>(null);
  useEffect(() => {
    /** Ask when the page is looked at again. */
    const back = () => {
      const at = siteOpened(app.id);
      if (document.hidden || at === null) return;
      forgetSite();
      if (moved || document.querySelector("dialog[open] form")) return;
      setAsks(at);
      setSlip((now) => now ?? "sent?");
    };
    back();
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, [app.id, moved]);
  const [drawn] = useState(() => performance.now());
  /** The stamp of today. A press that was meant for the desk before is not. */
  function stampToday() {
    if (moved || busy || justPressed(drawn)) return;
    void stamp().catch(refuse);
  }

  /** Save one PDF. */
  async function take(kind: Kind) {
    const file = pdfOf(current[kind]);
    if (!file) return;
    setGetting(kind);
    try {
      await downloadFile(file);
    } catch (error) {
      refuse(error);
    } finally {
      setGetting(null);
    }
  }

  const place = queuePlace(queue ?? [], app.id);
  useDeskKey((event) => {
    const key = plainKey(event);
    if (key === "Enter" && event.shiftKey) {
      event.preventDefault();
      if (!event.repeat) stampToday();
    } else if (key === "]" || key === "[") {
      const to = key === "]" ? place?.next : place?.previous;
      if (to) navigate(deskOf(to.id));
    }
  });

  const host = hostOf(job.url);
  const site = (
    <SiteLink
      id="desk-open-site"
      aria-describedby={places.phone ? "desk-apply" : undefined}
      url={job.url}
      className="ch-btn main"
      onClick={() => openedSite(app.id)}
    >
      Open their site
    </SiteLink>
  );
  const stampButton = (
    <Button
      id="desk-applied"
      disabled={!!moved}
      aria-describedby={places.phone ? "desk-record" : undefined}
      main={places.phone && !host}
      busy={busy && "Stamping"}
      aria-keyshortcuts="Shift+Enter"
      onClick={stampToday}
    >
      Stamp “Applied”
    </Button>
  );
  const wanted = app.requirements.length > 0 || asking;
  const open = app.open_requirements;
  const one = kinds.length === 1;
  // The older papers can lie here while a new CV is made or waits.
  const unfinished = standOf(app) === "shortlisted";
  const summary = !unfinished && !current.failed && (
    <div>
      {open && !one ? "Your papers are here." : allHere(kinds)}
      {kinds.map((kind) => {
        const paper = current[kind];
        const count = paper && openHints(paper).length;
        return count ? (
          <div key={kind}>
            <a className="ch-link" href={hintsOf(app.id, kind)}>
              Check your {wordOf(kind)} ({plural(count, "hint")})
            </a>
          </div>
        ) : null;
      })}
      {open > 0 &&
        ` ${open} of the things they ask for ${open === 1 ? "is" : "are"} still open.`}
    </div>
  );
  const next = place?.next && nameOf(place.next);
  return (
    <SavedVersion value={setSaved}>
      <Sill
        app={app}
        place={
          unfinished
            ? undefined
            : place && place.total > 1
              ? `${place.position} of ${place.total} ready to send`
              : "Ready to send"
        }
        more={
          <MoreOf
            app={app}
            onRequirement={
              wanted
                ? undefined
                : () => {
                    places.choose("step");
                    setAsking(true);
                  }
            }
            items={kinds.flatMap((kind) =>
              pdfOf(current[kind])
                ? [
                    {
                      label: `Check or change the ${wordOf(kind)}`,
                      run: () => navigate(lookAt(app.id, kind)),
                    },
                  ]
                : [],
            )}
            onOpen={setSlip}
          />
        }
      >
        {next && (
          <Button
            className="next"
            aria-label={`Next: ${next}`}
            aria-keyshortcuts="]"
            onClick={() => navigate(deskOf(place!.next!.id))}
          >
            Next: {shortName(next)}
          </Button>
        )}
      </Sill>
      <DeskPage
        app={app}
        current={current}
        step="Steps"
        work={work}
        places={places}
        card={
          <BuildingCard
            app={app}
            state={unfinished ? "draft" : "ready"}
            details={places.phone ? "fold" : undefined}
            off={["interview", "offer"]}
            busy={busy || !!moved}
            onAd={() => openedSite(app.id)}
            onPlan={() => setSlip("plan")}
            onStamp={(name) =>
              name === "applied" ? stampToday() : setSlip("end")
            }
            more={!places.phone && summary}
          >
            <Stands app={app} onNext={() => work.current?.focus()}>
              {places.phone && summary}
            </Stands>
          </BuildingCard>
        }
      >
        <Sheet title="Send it in three steps" className="desk-steps">
          {wanted && (
            <Requirements app={app} adding={asking} onAdding={setAsking} />
          )}
          <div className="stack s">
            <div className="ch-row wrap">
              <div className="stack s grow">
                <h2 className="ch-lead">1. Take your papers</h2>
                {app.salary && (
                  <div>
                    You ask for <strong>{app.salary}</strong>{" "}
                    <CopyButton link text={app.salary}>
                      Copy<span className="unseen"> {app.salary}</span>
                    </CopyButton>
                  </div>
                )}
              </div>
              <div className="ch-acts">
                {kinds.map((kind) => (
                  <Button
                    key={kind}
                    busy={getting === kind && "Saving"}
                    aria-disabled={
                      getting === kind || !pdfOf(current[kind]) || undefined
                    }
                    onClick={() => void take(kind)}
                  >
                    {KIND_LABEL[kind]} PDF
                  </Button>
                ))}
              </div>
            </div>
            {kinds.includes("cv") && (
              <ByChai app={app} writing={app.cv_writing} />
            )}
            {/* A CV they do not want has no other line that says it. */}
            {!kinds.includes("cv") && (
              <WithoutPdf all={versionsOf(current.revisions, "cv")} />
            )}
            {current.listed && !kinds.includes("letter") && (
              <AddLetter
                app={app}
                all={versionsOf(current.revisions, "letter")}
              />
            )}

            {current.failed && (
              <Trouble
                title="Chai could not read your papers just now"
                onRetry={current.retry}
                trying={current.loading}
              >
                They are still where they were.
              </Trouble>
            )}
          </div>
          <div className="ch-row wrap">
            <div className="stack s grow">
              <h2 className="ch-lead" id="desk-apply">
                2. Apply on their site
              </h2>
              {host ? (
                <p className="any">
                  Opens {host} in a new tab. You send it there yourself.
                </p>
              ) : (
                <p>
                  {job.url
                    ? "The address of this ad can be read in two ways, so chai has no link to it."
                    : "Chai has no address for this job."}{" "}
                  You send it yourself.
                </p>
              )}
            </div>
            {!places.phone && site}
          </div>
          <div className="ch-row wrap">
            <div className="stack s grow">
              <h2 className="ch-lead" id="desk-record">
                3. Come back and stamp it
              </h2>
              <p>This only records it. It sends nothing.</p>
              <TextButton disabled={!!moved} onClick={() => setSlip("sent")}>
                I sent it another day
              </TextButton>
            </div>
            {!places.phone && stampButton}
          </div>
          <Questions app={app} />
        </Sheet>
      </DeskPage>
      {places.phone && places.onStep && (
        <div className="thumb">
          {site}
          {stampButton}
        </div>
      )}
      <Slip
        open={slip}
        app={app}
        busy={busy}
        opened={asks ?? undefined}
        saved={saved}
        onStamp={stamp}
        onOpen={setSlip}
      />
    </SavedVersion>
  );
}
