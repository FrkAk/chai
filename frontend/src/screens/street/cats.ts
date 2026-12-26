// Where the cats of the street are and what they do there. All of it follows from
// one row of random numbers, so the same first number gives the same cats.
// Places are in art pixels: a lot is 60 wide, and x counts from the chai house.
import type { Building, BuildingState, Coat } from "../../ui/art";
import { COATS } from "../../ui/cats.ts";
import { HILLS, SPOTS } from "./spots.ts";

/** What stands on a lot. The chai house and an empty plot have no state. */
export interface Lot {
  art: Building | "teahouse" | "plot";
  state?: BuildingState;
}

/** The poses, in the order of the rows of a sheet. */
export const POSES = ["sits", "walks", "lies", "far"] as const;
type Pose = (typeof POSES)[number];

/** The row of a pose that stands in the row of the ledge. */
const FEET: Record<Pose, number> = { sits: 12, walks: 13, lies: 9, far: 13 };

/** How wide the picture of the hills is, which repeats. */
const TILE = 360;

/** Where a cat can be. */
export interface Place {
  kind: "roof" | "over" | "window" | "gap" | "field" | "hill" | "street";
  /** Where it rests, and the row of what is under its feet. */
  x: number;
  y: number;
  /** Where it comes from and where it goes, if it walks. */
  from: number;
  to: number;
}

/** One thing a cat does. `away` it is nowhere. */
export interface Act {
  pose: Pose;
  move?: "goes" | "comes" | "leaves" | "away";
  /** The left upper corner at the start, and how far it walks from there. */
  x: number;
  y: number;
  go: number;
  /** It looks and walks to the right. */
  right: boolean;
  seconds: number;
}

/** What of the street is in the window: two columns. */
export interface View {
  from: number;
  to: number;
}

export interface Street {
  lots: Lot[];
  view: View;
  /** The lot before which the person stands. No cat goes there. */
  person: number;
}

export type Dice = () => number;

/** A row of random numbers between 0 and 1 that follows from its first one. */
export function dice(first: number): Dice {
  let state = Math.floor(first * 2 ** 32);
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let mixed = Math.imul(state ^ (state >>> 15), 1 | state);
    mixed ^= mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed);
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 2 ** 32;
  };
}

/** One of them by chance. */
function one<T>(of: readonly T[], roll: Dice): T | undefined {
  return of[Math.floor(roll() * of.length)];
}

/** Every place for a cat on this street. */
export function placesOn({ lots, view, person }: Street): Place[] {
  const places: Place[] = [];
  const add = (
    kind: Place["kind"],
    x: number,
    y: number,
    from = x,
    to = from,
  ) => places.push({ kind, x, y, from, to });
  /** Whether a building hides what goes on behind a lot. */
  const hides = (at: number) => !!lots[at] && lots[at].art !== "plot";
  lots.forEach(({ art, state }, at) => {
    const left = at * 60;
    const { roof = [], over = [], window = [] } = SPOTS[art];
    for (const [y, from, to, x] of roof)
      add("roof", left + x, y, left + from, left + to);
    // The bunting of an offer hangs there.
    if (state !== "offer") for (const [x, y] of over) add("over", left + x, y);
    if (state !== "closed")
      for (const [x, y] of window) add("window", left + x, y);
    if (!hides(at)) return;
    // Out from behind the corner of the house, and on the far side of the field.
    add("gap", left + 50, 85, left + 20);
    if (hides(at + 2)) add("field", left + 51, 83, left + 20, left + 140);
    // Before the houses it rests only where there is no door.
    if (left + 50 > view.from && left + 68 < view.to)
      add("street", left + 50, 89, view.from - 18, view.to);
  });
  const end = Math.max(lots.length * 60, view.to);
  for (let tile = 0; tile < end; tile += TILE)
    for (const [x, y] of HILLS)
      if (tile + x + 18 < end) add("hill", tile + x, y);
  // The person stands in the gap after their lot.
  return places.filter(({ x }) => Math.abs(x - person * 60 - 50) > 10);
}

/** Whether a place is in this part of the street. */
const sees = ({ from, to }: View, { x }: Place) => x >= from && x + 18 <= to;

/**
 * Where the next cat turns up: in the window if no other one is there, else also
 * a window further to either side. Never close to another one, nor doing the
 * same.
 */
export function choose(street: Street, others: Cat[], roll: Dice) {
  const free = placesOn(street).filter((place) =>
    others.every(
      ({ place: { kind, x } }) =>
        kind !== place.kind && Math.abs(x - place.x) > 40,
    ),
  );
  const { from, to } = street.view;
  const there = others.some(
    ({ acts, now, place }) =>
      acts[now].move !== "away" && sees(street.view, place),
  );
  const far = there ? to - from : 0;
  const some = free.filter((place) =>
    sees({ from: from - far, to: to + far }, place),
  );
  const kind = one([...new Set(some.map((place) => place.kind))], roll);
  return one(
    some.filter((place) => place.kind === kind),
    roll,
  );
}

/** How many art pixels a cat walks in a second. */
const PACE = 12;

/** What a cat does at a place, from its coming until it is gone for a while. */
export function visit(place: Place, roll: Dice): Act[] {
  const { kind, x, y, from, to } = place;
  const small = kind === "hill" || kind === "field";
  const turned = kind !== "window" && kind !== "over" && roll() < 0.5;
  /** One act. Between 10 and 30 seconds, if nothing says how long. */
  const act = (
    pose: Pose,
    at: number,
    move?: Act["move"],
    right = turned,
    seconds = 10 + 20 * roll(),
  ): Act => ({
    pose: small ? "far" : pose,
    move,
    // A cat in a window: only its head, over the lower edge of the pane.
    ...(kind === "window"
      ? { x: at - 1, y: y + 1 }
      : { x: at, y: y - FEET[small ? "far" : pose] }),
    go: 0,
    right,
    seconds,
  });
  const walks = (start: number, end: number): Act[] =>
    start === end
      ? []
      : [
          {
            ...act("walks", start, "goes", end > start),
            go: Math.abs(end - start),
            seconds: Math.abs(end - start) / PACE,
          },
        ];
  const away = act("sits", x, "away");
  if (kind === "over")
    return [
      act("lies", x, "comes", false, 1),
      act("lies", x),
      act("lies", x, "leaves", false, 1),
      away,
    ];
  // On a roof it can come from either end. Elsewhere it walks behind a house.
  const [start, end] = turned || kind === "gap" ? [from, to] : [to, from];
  const right = start === x ? turned : x > start;
  /** It comes up from behind a roof, a hill or a sill, and goes down there. */
  const climbs = (move: "comes" | "leaves", at: number, toRight: boolean) =>
    kind === "gap" || kind === "field" || kind === "street"
      ? []
      : [act(at === x ? "sits" : "walks", at, move, toRight, 1)];
  return [
    ...climbs("comes", start, right),
    ...walks(start, x),
    act("sits", x, undefined, right),
    ...(kind === "roof" ? [act("lies", x, undefined, right)] : []),
    ...walks(x, end),
    ...climbs("leaves", end, end === x ? right : end > x),
    away,
  ];
}

/** A cat at its place. */
export interface Cat {
  coat: Coat;
  place: Place;
  acts: Act[];
  /** Which of the acts it does now. */
  now: number;
}

/** Never more than three, or it is a street of cats. */
const MOST = 3;

/** The cats that are there when a person comes home. Each one rests. */
export function gather(street: Street, roll: Dice): Cat[] {
  const cats: Cat[] = [];
  const first = Math.floor(roll() * COATS.length);
  for (let more = 0; more < MOST; more++) {
    const place = choose(street, cats, roll);
    if (!place) break;
    const acts = visit(place, roll);
    const now = acts.findIndex(({ move }) => !move);
    cats.push({ coat: COATS[(first + more) % COATS.length], place, acts, now });
  }
  return cats;
}

/** The cats after one of them has done what it did. */
export function goOn(
  cats: Cat[],
  at: number,
  street: Street,
  roll: Dice,
): Cat[] {
  let next = { ...cats[at], now: cats[at].now + 1 };
  if (next.now === next.acts.length) {
    const others = cats.filter((_, index) => index !== at);
    const place = choose(street, others, roll) ?? next.place;
    // The coat that was not there comes next.
    const coat = COATS.find((name) => cats.every((cat) => cat.coat !== name));
    next = { coat: coat!, place, acts: visit(place, roll), now: 0 };
  }
  return cats.map((cat, index) => (index === at ? next : cat));
}
