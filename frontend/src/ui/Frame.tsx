import { useSyncExternalStore, type ReactNode } from "react";
import { isHere, savedOn } from "./computer";
import { Gap } from "./Marks";
import { DockIcon, SkyIcon, type PlaceIcon } from "./Icon";
import { choose, useDark } from "./look";

/** A place of chai: in the header, and on a phone in the dock at the foot. */
export interface Place {
  id: PlaceIcon;
  label: string;
  href: string;
  /** How many things there wait for the person. */
  count?: number;
  /** What waits there, for a screen reader, where the label does not say it. */
  waits?: string;
}

/** The badge in the dock has room for two digits. */
const BADGE_MAX = 99;

/** What marks the place this page belongs to. */
const current = (place: Place, here: PlaceIcon | null) =>
  place.id === here ? ("page" as const) : undefined;

/** The wordmark at 3x, 34 by 17 art pixels. */
export function Wordmark({ alt = "" }: { alt?: string }) {
  return (
    <img
      className="wordmark"
      src="/assets/art/brand/wordmark-on-dark.png"
      alt={alt}
      width="102"
      height="51"
    />
  );
}

/** The sun or the moon at the end of the header. A press brings the other one. */
function SkyButton() {
  const dark = useDark();
  const next = dark ? "light" : "dark";
  return (
    <button
      type="button"
      className="bare sky"
      // Also its name: an aria-label beside it could be said twice.
      title={`Switch to ${next}`}
      onClick={() => choose("look", next)}
    >
      <SkyIcon dark={dark} />
    </button>
  );
}

/** The header: chai, the five places, search, adding a job, light or dark. */
export function Header({
  demo = false,
  places,
  here,
  ai,
  onSearch,
  onAdd,
}: {
  demo?: boolean;
  places: Place[];
  /** The place this page belongs to. */
  here: PlaceIcon | null;
  /** What the AI does now, in one place at every width. */
  ai?: ReactNode;
  onSearch: () => void;
  onAdd: () => void;
}) {
  return (
    <header className="ch-top">
      <a className="home" href={places[0].href} aria-label="Chai, home">
        <Wordmark />
      </a>
      <nav aria-label="Places">
        {places.map((place) => (
          <a
            key={place.id}
            href={place.href}
            aria-current={current(place, here)}
          >
            {place.label}
            {!!place.count && (
              <>
                <Gap />
                <b>{place.count}</b>
              </>
            )}
          </a>
        ))}
      </nav>
      <div className="end">
        <span className="saved">{savedOn(demo)}</span>
        {ai}
        <button type="button" className="bare" onClick={onSearch}>
          Search
        </button>
        <button type="button" onClick={onAdd}>
          Add<span className="long"> a job</span>
        </button>
        <SkyButton />
      </div>
    </header>
  );
}

/** The places at the foot of a phone. The last one is More, not Settings. */
export function Dock({
  places,
  here,
}: {
  places: Place[];
  here: PlaceIcon | null;
}) {
  return (
    <nav className="ch-dock" aria-label="Places">
      {places.map((place) => (
        <a key={place.id} href={place.href} aria-current={current(place, here)}>
          <span className="ic">
            <DockIcon name={place.id} />
            {!!place.count && (
              <b>{place.count > BADGE_MAX ? `${BADGE_MAX}+` : place.count}</b>
            )}
            <Gap />
          </span>
          <span>{place.label}</span>
          {place.waits && <span className="unseen">{place.waits}</span>}
        </a>
      ))}
    </nav>
  );
}

/** A changing status stays mounted for screen readers and keeps its place above the page. */
export function Line({
  old,
  status,
  quiet,
  children,
}: {
  old?: boolean;
  status?: ReactNode;
  quiet?: boolean;
  children: ReactNode;
}) {
  return (
    <div
      ref={(box) => {
        if (box)
          box.style.minHeight = status
            ? `${box.getBoundingClientRect().height}px`
            : "";
      }}
      className={status === null ? undefined : old ? "ch-line old" : "ch-line"}
      role={status === undefined ? "status" : undefined}
    >
      {status !== undefined && (
        <span role="status" aria-live={quiet ? "off" : "polite"}>
          {status}
        </span>
      )}
      {children}
    </div>
  );
}

/** Hears when the computer goes offline or comes back. */
export function onConnection(changed: () => void) {
  addEventListener("online", changed);
  addEventListener("offline", changed);
  return () => {
    removeEventListener("online", changed);
    removeEventListener("offline", changed);
  };
}

/**
 * Whether chai cannot be reached because this computer has no network. On the
 * computer that runs chai it can always be reached.
 */
export const isOffline = () => !navigator.onLine && !isHere();

/** `isOffline`, for a part that shows it: it changes with the connection. */
export const useOffline = () => useSyncExternalStore(onConnection, isOffline);

/** Said once, on every page, while chai cannot be reached. */
export function OfflineLine() {
  return (
    <Line>
      <strong>You are offline.</strong> You can read, but not decide or change
      anything.
    </Line>
  );
}
