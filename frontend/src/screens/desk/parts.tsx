// What every desk has: the sill, the building with its stamps, what lies over it.
import { useEffect, useRef, type ComponentProps, type ReactNode } from "react";
import { navigate } from "../../shell/router";
import { building, film, scene, type BuildingState } from "../../ui/art";
import { AtDoor } from "../../ui/AtDoor";
import { TextButton } from "../../ui/Button";
import { coatOf } from "../../ui/cats";
import { cx } from "../../ui/cx";
import { Fold } from "../../ui/Fold";
import { StampIcon, type Stamp } from "../../ui/Icon";
import { isTyping } from "../../ui/keys";
import { useStreetLight } from "../../ui/look";
import { Lamp } from "../../ui/Marks";
import { Menu, type MenuItem } from "../../ui/Menu";
import { Reel } from "../../ui/Reel";
import { AdLink } from "../../ui/SiteLink";
import { dayName } from "../../ui/format";
import { listHref } from "../applications/back";
import { jobOf, type Application } from "../applications/data";
import {
  PRIORITIES,
  nameOf,
  standOf,
  statusWords,
} from "../applications/words";
import type { DeskSlip } from "./Slips";
import { useDesks, useOthers } from "./data";
import { sheet } from "./sheets";
import { deskOf } from "./where";
import { standing } from "./words";

const Slips = sheet("Application details", () => import("./Slips"));

/**
 * The window sill over a desk: where it stands, `children` as the way to the
 * next one, the way to all others, and what is rarely needed.
 */
export function Sill({
  app,
  place,
  more,
  children,
}: {
  app: Application;
  /** Where it stands, if not among all desks. */
  place?: string;
  more?: ReactNode;
  children?: ReactNode;
}) {
  const light = useStreetLight();
  const desks = useDesks() ?? [];
  const at = desks.findIndex(({ id }) => id === app.id) + 1;
  // The application says that it is closed; a list may not know yet.
  const ended = app.stage === "closed" && app.outcome !== "accepted";
  const names = new Set<string>();
  const items: MenuItem[] = desks.map((other) => {
    const { company, title } = jobOf(other);
    // Two jobs at one company: the second one is named by its title too.
    const label =
      company && !names.has(company) ? company : `${company} ${title}`;
    names.add(label);
    return {
      id: other.id,
      label,
      hint: `${title}. ${
        standOf(other) === "ready"
          ? "Ready to send"
          : other.stage === "closed"
            ? "You took this job"
            : statusWords(other)
      }`,
      on: other.id === app.id,
      run: () => navigate(deskOf(other.id)),
    };
  });
  return (
    <div className="ch-row wrap sillrow">
      <span className="sill" aria-hidden="true">
        <Reel className="r-tea" src={film("tea", light)} />
        <img className="r-books" src={scene("books", light)} alt="" />
        <Reel className="r-cat" src={film(`cat-${coatOf(app.id)}`, light)} />
      </span>
      <strong>
        {place ??
          (ended ? "Closed" : at > 0 && `Application ${at} of ${desks.length}`)}
      </strong>
      <span className="ch-acts">
        {children}
        <Menu
          items={[
            ...items,
            {
              label: "See the whole list",
              last: true,
              run: () => navigate(listHref()),
            },
          ]}
        >
          Change application
        </Menu>
        {more}
      </span>
    </div>
  );
}

const STAMPS: { name: Stamp; label: string }[] = [
  { name: "applied", label: "Applied" },
  { name: "interview", label: "Interview" },
  { name: "offer", label: "Offer" },
  { name: "closed", label: "Closed" },
];

/** The building of the application, what it is, and the stamps at its foot. */
export function BuildingCard({
  app,
  state,
  children,
  more,
  on,
  off,
  busy,
  onAd,
  onPlan,
  onStamp,
  details,
}: {
  app: Application;
  state: BuildingState;
  /** Where it stands and what comes next. The way to the ad follows it. */
  children: ReactNode;
  /** What is less urgent, below that. */
  more?: ReactNode;
  /** The stamp it has. */
  on?: Stamp;
  /** The stamps it cannot get now. */
  off: Stamp[];
  busy: boolean;
  /** The ad is opened. With papers that are ready they may send it there. */
  onAd?: () => void;
  /** Change the priority. A closed application shows none. */
  onPlan?: () => void;
  onStamp: (stamp: Stamp) => void;
  details?: "fold" | "hide";
}) {
  const job = jobOf(app);
  const light = useStreetLight();
  const controls = (
    <>
      <AdLink job={job} onClick={onAd} />
      {onPlan && (
        <div className="ch-acts">
          <span>
            Priority:{" "}
            <span className={cx(app.priority === 1 && "ch-first")}>
              {app.priority ? PRIORITIES[app.priority - 1] : "Not decided"}
            </span>
          </span>
          <TextButton
            aria-label={`${app.priority ? "Change" : "Set it"}: priority`}
            onClick={onPlan}
          >
            {app.priority ? "Change" : "Set it"}
          </TextButton>
        </div>
      )}
      {!details && more}
      <div className="desk-stamps">
        <strong id="desk-stamp">Stamp it</strong>
        <div className="stamps" role="group" aria-labelledby="desk-stamp">
          {STAMPS.map(({ name, label }) => (
            <button
              key={name}
              type="button"
              className={name}
              aria-pressed={name === on}
              disabled={busy || off.includes(name)}
              onClick={() => onStamp(name)}
            >
              <StampIcon name={name} />
              {label}
            </button>
          ))}
        </div>
      </div>
    </>
  );
  return (
    <section className="ch-sheet bcard stays" aria-label="This application">
      <div
        className="pic"
        style={{ backgroundImage: `url(${scene("background", light)})` }}
      >
        <img src={building(app.building, state, light)} alt="" />
        {state === "accepted" && <AtDoor of={app.building} light={light} />}
      </div>
      <div className="in">
        <div>
          <h1 className="ch-sign any">{nameOf(app)}</h1>
          <div className="any">
            {[job.company && job.title, job.location]
              .filter(Boolean)
              .join(". ")}
          </div>
        </div>
        {children}
        {details === "fold" ? (
          <>
            {more}
            <Fold title={onPlan ? "Priority, ad and stamps" : "Ad and stamps"}>
              {controls}
            </Fold>
          </>
        ) : (
          details !== "hide" && controls
        )}
      </div>
    </section>
  );
}

/** Where it stands and what comes next, as its building says it. `children` belong to where it stands. */
export function Stands({
  app,
  nextStep,
  onNext,
  children,
}: {
  app: Application;
  nextStep?: string;
  onNext?: () => void;
  children?: ReactNode;
}) {
  const { lead, line, next, here } = standing(app, useOthers(app)?.length);
  return (
    <>
      <div>
        {standOf(app) === "ready" ? (
          <Lamp>{lead}</Lamp>
        ) : (
          <div className="ch-lead">{lead}</div>
        )}
        {line && <div>{line}</div>}
        {children}
      </div>
      {next && (
        <div>
          <strong>Next:</strong>{" "}
          {here && onNext ? (
            <TextButton onClick={onNext}>{next}</TextButton>
          ) : (
            (nextStep ?? next)
          )}
        </div>
      )}
    </>
  );
}

/** The slip that lies over the desk, if one is open. */
export function Slip({
  open,
  ...rest
}: Omit<ComponentProps<typeof Slips>, "open"> & { open: DeskSlip | null }) {
  return open && <Slips open={open} {...rest} />;
}

/** What a slip says once an application was stamped as sent. */
export function AppliedTo({ app }: { app: Application }) {
  return (
    <>
      Applied to <strong>{nameOf(app)}</strong>.
      {app.ask_again_on && ` Ask again on ${dayName(app.ask_again_on)}.`}
    </>
  );
}

/** Press a key of the desk: not in a field and not behind an open sheet. */
export function useDeskKey(run: (event: KeyboardEvent) => void) {
  const latest = useRef(run);
  useEffect(() => {
    latest.current = run;
  });
  useEffect(() => {
    /** Hand the key on, with what the last render knows. */
    const listener = (event: KeyboardEvent) => {
      if (
        !event.defaultPrevented &&
        !isTyping(event.target) &&
        !document.querySelector("dialog[open], [popover=auto]:popover-open")
      )
        latest.current(event);
    };
    document.addEventListener("keydown", listener);
    return () => document.removeEventListener("keydown", listener);
  }, []);
}
