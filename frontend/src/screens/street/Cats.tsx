// The cats of the street. They mean nothing and say nothing, so they are only
// drawn: no click, no focus, no word for a screen reader.
import {
  useEffect,
  useEffectEvent,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from "react";
import { film, type Light } from "../../ui/art";
import { cx } from "../../ui/cx";
import type { ApplicationRow } from "../applications/words";
import { dice, gather, goOn, POSES, type Cat, type Lot } from "./cats";
import { buildingState } from "./model";
import { inSight } from "./walk";
import "./cats.css";

/** One cat, for as long as it does one thing. Then `onDone`. */
function Puss({
  cat: { coat, place, acts, now },
  light,
  onDone,
}: {
  cat: Cat;
  light: Light;
  onDone: () => void;
}) {
  const { pose, move, x, y, go, right, seconds } = acts[now];
  const style = {
    "--x": x,
    "--y": y,
    "--go": go,
    "--row": POSES.indexOf(pose),
    animationDuration: `${seconds}s`,
    animationTimingFunction: go ? `steps(${go})` : undefined,
  } as CSSProperties;
  return (
    <span
      // Each act is an animation from its start.
      key={now}
      className={cx("reel puss", place.kind, pose, move, right && "right")}
      style={style}
      onAnimationEnd={onDone}
    >
      <img src={film(`cat-${coat}`, light)} alt="" />
    </span>
  );
}

/** The cats of one street. Another street has another key. */
function Gathered({
  lots,
  person,
  walkway,
  light,
}: {
  lots: Lot[];
} & Omit<Parameters<typeof Cats>[0], "apps">) {
  const [cats, setCats] = useState<Cat[]>([]);
  const roll = useRef(dice(0));

  /** The street as it is now, with what of it is in the window. */
  const look = () => {
    const { scrollLeft, clientWidth } = walkway.current!;
    const pixel = inSight(walkway.current!).lot / 60;
    // Whole art pixels: a walk of a part of one has no steps.
    const from = Math.floor(scrollLeft / pixel);
    const to = from + Math.ceil(clientWidth / pixel);
    return { lots, person, view: { from, to } };
  };
  const arrive = useEffectEvent(() => {
    // Somebody left the street in the same moment.
    if (!walkway.current) return;
    roll.current = dice(Math.random());
    setCats(gather(look(), roll.current));
  });
  useEffect(() => {
    // First the street goes to the building where the person is.
    const frame = requestAnimationFrame(arrive);
    return () => cancelAnimationFrame(frame);
  }, []);

  return (
    <span
      className="cats"
      style={{ "--lots": lots.length } as CSSProperties}
      aria-hidden="true"
    >
      {cats.map((cat, at) => (
        <Puss
          key={at}
          cat={cat}
          light={light}
          onDone={() => {
            const street = look();
            setCats((before) => goOn(before, at, street, roll.current));
          }}
        />
      ))}
    </span>
  );
}

/**
 * At most three cats, each at another place every time. They live by animations
 * of the stylesheet and by no timer, so all that stops the street stops them,
 * and a page nobody sees costs nothing.
 */
export default function Cats({
  apps,
  ...street
}: {
  /** The buildings after the chai house. */
  apps: ApplicationRow[];
  /** The lot before which the person stands. */
  person: number;
  walkway: RefObject<HTMLDivElement | null>;
  light: Light;
}): ReactNode {
  const lots: Lot[] = [
    { art: "teahouse" },
    ...apps.map((app): Lot => {
      const state = buildingState(app);
      return state ? { art: app.building, state } : { art: "plot" };
    }),
  ];
  return <Gathered key={JSON.stringify(lots)} lots={lots} {...street} />;
}
