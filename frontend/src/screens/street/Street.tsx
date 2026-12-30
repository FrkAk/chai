import {
  lazy,
  Suspense,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from "react";
import { href, navigate } from "../../shell/router";
import { building, film, moves, person, plot, type Light } from "../../ui/art";
import { AtDoor } from "../../ui/AtDoor";
import { TextButton } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { formatNumber } from "../../ui/format";
import { Line } from "../../ui/Frame";
import { isStill, useChoice, useStreetLight } from "../../ui/look";
import { Air, Reel } from "../../ui/Reel";
import { languageOf, nameOf, type ApplicationRow } from "../applications/words";
import { buildingState, buildingWords, signOf, streetOf } from "./model";
import { bring, inSight, walk } from "./walk";
import "./street.css";

/** The street is whole without them, so nothing says that they did not load. */
const Cats = lazy(() =>
  import("./StreetCats").catch(() => ({ default: () => null })),
);

/** One place on the street: its picture over its name sign, one button. */
function Lot({
  name,
  title = name,
  slides,
  lang,
  label = name,
  here = false,
  onClick,
  children,
}: {
  /** What its sign says. */
  name: string;
  /** What the sign would say with more room. */
  title?: string;
  /** A name longer than its sign slides there and back in it. */
  slides?: boolean;
  /** The language of the name. */
  lang?: string;
  /** The whole sentence for a screen reader. */
  label?: string;
  /** What the page below shows belongs to this place. */
  here?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  // Each sign starts at a place of its own, so that they never move in step.
  const [start] = useState(Math.random);
  return (
    <button
      type="button"
      className="lot"
      aria-pressed={here}
      aria-label={label}
      onClick={onClick}
    >
      {children}
      <span
        className={cx("name", slides && "slides")}
        title={title}
        lang={lang}
        style={
          slides
            ? ({ "--long": name.length, "--start": start } as CSSProperties)
            : undefined
        }
      >
        {slides ? <span>{name}</span> : name}
      </span>
    </button>
  );
}

/** The picture of an application: an empty plot, a still building or a film. */
function Building({ app, light }: { app: ApplicationRow; light: Light }) {
  const state = buildingState(app);
  if (state && moves(app.building, state))
    return (
      <>
        <Reel src={film(`${app.building}-${state}`, light)} />
        {state === "accepted" && <AtDoor of={app.building} light={light} />}
      </>
    );
  return (
    <img
      src={state ? building(app.building, state, light) : plot(light)}
      alt=""
      loading="lazy"
    />
  );
}

/** The person, in front of a lot. They walk to the next one. */
function Person({ at, light }: { at: number; light: Light }) {
  const you = useRef<HTMLSpanElement>(null);
  const [who] = useChoice("you");
  const [way, setWay] = useState<"left" | "right" | null>(null);
  const shown = useRef<{ at: number; walk?: Animation }>({ at });

  useLayoutEffect(() => {
    const { at: from, walk: before } = shown.current;
    if (from === at) return;
    // Called elsewhere on the way, they turn where they are.
    const start = getComputedStyle(you.current!).transform;
    before?.cancel();
    const end = getComputedStyle(you.current!).transform;
    const lot = you.current!.parentElement!.querySelector("button")!;
    const left = before ? new DOMMatrix(start).m41 : from * lot.offsetWidth;
    const path = new DOMMatrix(end).m41 - left;
    shown.current = { at };
    if (isStill() || !path) return setWay(null);
    const far = Math.abs(path);
    // Steps of 8 px, and never longer than 1.2 seconds. Nothing waits for them.
    const walk = you.current!.animate(
      [{ transform: `translateX(${left}px)` }, { transform: end }],
      {
        duration: Math.min(1200, far * 3),
        easing: `steps(${Math.max(1, Math.round(far / 8))})`,
      },
    );
    shown.current.walk = walk;
    setWay(path < 0 ? "left" : "right");
    walk.onfinish = () => {
      shown.current = { at };
      setWay(null);
    };
  }, [at]);

  return (
    <span
      ref={you}
      className={cx("you", way && "walks", way)}
      style={{ "--lot": at } as React.CSSProperties}
      aria-hidden="true"
    >
      <Reel src={person(who, light)} />
    </span>
  );
}

/** Which of its buildings stand whole in the window: "4 to 9 of 15 buildings". */
function useWhereabouts(
  walkway: RefObject<HTMLDivElement | null>,
  count: number,
) {
  const [words, setWords] = useState("");
  useLayoutEffect(() => {
    const street = walkway.current!;
    /** Look again. The tea house is no building of theirs. */
    const look = () => {
      const { from, to } = inSight(street);
      const first = Math.min(Math.max(from, 1), count);
      const last = Math.min(to - 1, count);
      setWords(
        last > first
          ? `${first} to ${last} of ${count} buildings`
          : `building ${first} of ${count}`,
      );
    };
    look();
    street.addEventListener("scroll", look, { passive: true });
    window.addEventListener("resize", look);
    return () => {
      street.removeEventListener("scroll", look);
      window.removeEventListener("resize", look);
    };
  }, [walkway, count]);
  return words;
}

/** The closed applications, in the list. */
const CLOSED = href("applications", {}, { stage: "closed" });

/**
 * The street: the tea house, then a building for each application in the order
 * they were started. A long one scrolls in the walkway (`walkway`), so that the
 * snow and the trams stay in their place.
 */
export function Street({
  apps,
  picked,
  onPick,
  walkway,
}: {
  /** All applications, once they are read. */
  apps: ApplicationRow[] | undefined;
  /** The application whose building the person went to; none is the tea house. */
  picked: string | null;
  onPick: (id: string | null) => void;
  walkway: RefObject<HTMLDivElement | null>;
}) {
  const light = useStreetLight();
  useChoice("motion");
  const still = isStill();
  const { shown, long, corner } = streetOf(apps ?? []);
  const read = !!apps;
  const whereabouts = useWhereabouts(walkway, shown.length);
  const at = shown.findIndex((app) => app.id === picked) + 1;

  // Where the person goes is in the window, also when chai opens there.
  const before = useRef<number>(null);
  useEffect(() => {
    if (!read) return;
    bring(walkway.current!, at, before.current === null);
    before.current = at;
  }, [walkway, read, at]);

  return (
    <>
      {long && (
        <Line>
          <span>You are looking at {whereabouts}.</span>
          <TextButton onClick={() => walk(walkway.current!, -1)}>
            Walk back
          </TextButton>
          <TextButton onClick={() => walk(walkway.current!)}>
            Walk on
          </TextButton>
          {corner > 0 && (
            <a className="ch-link" href={CLOSED}>
              Round the corner: {formatNumber(corner)} closed
            </a>
          )}
        </Line>
      )}
      <section className="str" aria-label="Your street">
        <Air light={light} />
        <div ref={walkway} className={`walkway ${light}`}>
          <div className="row">
            <Suspense>
              {read && (
                <Cats
                  apps={shown}
                  person={at}
                  walkway={walkway}
                  light={light}
                />
              )}
            </Suspense>
            <Lot
              name="Chai house"
              label="Chai house, today"
              here={!at}
              onClick={() => onPick(null)}
            >
              <Reel src={film("teahouse-open", light)} />
            </Lot>
            {shown.map((app, index) => (
              <Lot
                key={app.id}
                // Without movement a long sign would only show its beginning.
                name={still ? nameOf(app) : signOf(app)}
                title={signOf(app)}
                slides={!still}
                lang={languageOf(app)}
                label={buildingWords(app)}
                here={at === index + 1}
                onClick={() => onPick(app.id)}
              >
                <Building app={app} light={light} />
              </Lot>
            ))}
            {apps?.length === 0 && (
              <Lot
                name="Your first job"
                label="Empty plot, find your first job"
                onClick={() => navigate(href("jobs"))}
              >
                <img src={plot(light)} alt="" />
              </Lot>
            )}
            {long && corner > 0 && (
              <Lot
                name={`${formatNumber(corner)} closed`}
                label={`Round the corner: ${formatNumber(corner)} closed`}
                onClick={() => navigate(CLOSED)}
              >
                <img src={building("citygate", "closed", light)} alt="" />
              </Lot>
            )}
            {/* They stand there from the start, and walk only when asked to. */}
            <Person key={String(read)} at={at} light={light} />
          </div>
        </div>
        <Reel className="tram" src={film("tram-munich", light)} />
        <Reel className="tram back" src={film("tram-istanbul", light)} />
      </section>
    </>
  );
}
