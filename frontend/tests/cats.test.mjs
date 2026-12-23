import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of these modules.
const { choose, dice, gather, goOn, placesOn, visit } =
  await import("../src/screens/street/cats.ts");
const { coatOf, COATS } = await import("../src/ui/cats.ts");

const states = ["applied", "offer", "closed", "ready", "interview"];
const arts = ["twintowers", "bakery", "office", "plot", "citygate", "kiln"];
/** A street of so many buildings, with six lots of it in a wide window. */
const street = (count = 20, view = { from: 0, to: 360 }) => ({
  lots: [
    { art: "teahouse" },
    ...Array.from({ length: count }, (_, at) => ({
      art: arts[at % arts.length],
      state: arts[at % arts.length] === "plot" ? undefined : states[at % 5],
    })),
  ],
  view,
  person: 0,
});
const inside = ({ from, to }, { x }) => x >= from && x + 18 <= to;
const firsts = Array.from({ length: 200 }, (_, index) => index / 200);

test("the same number gives the same cats, and another one others", () => {
  const cats = (first) => gather(street(), dice(first));
  assert.deepEqual(cats(0.3), cats(0.3));
  assert.ok(new Set(firsts.map((n) => JSON.stringify(cats(n)))).size > 190);
});

test("three cats of three coats rest apart from each other, one of them in the window", () => {
  for (const first of firsts) {
    const view = { from: 480, to: 840 };
    const cats = gather(street(20, view), dice(first));
    assert.equal(cats.length, 3);
    assert.equal(new Set(cats.map((cat) => cat.coat)).size, 3);
    assert.equal(new Set(cats.map((cat) => cat.place.kind)).size, 3);
    assert.ok(cats.some((cat) => inside(view, cat.place)));
    for (const { acts, now } of cats) assert.equal(acts[now].move, undefined);
    const [a, b, c] = cats.map((cat) => cat.place.x).sort((x, y) => x - y);
    assert.ok(b - a > 40 && c - b > 40);
  }
});

test("a cat goes on from where it is, and turns up at another place", () => {
  const roll = dice(0.5);
  const now = street();
  let cats = gather(now, roll);
  const kinds = new Set();
  for (let step = 0; step < 2000; step++) {
    const at = step % 3;
    const before = cats[at];
    cats = goOn(cats, at, now, roll);
    const { acts, now: act, place } = cats[at];
    kinds.add(place.kind);
    assert.equal(new Set(cats.map((cat) => cat.coat)).size, 3);
    if (act === 0) {
      assert.equal(before.acts.at(-1).move, "away");
      continue;
    }
    const last = acts[act - 1];
    // Its corner moves up or down only as far as another pose needs it.
    const end = last.x + (last.right ? last.go : -last.go);
    if (acts[act].move !== "away") assert.equal(acts[act].x, end);
  }
  assert.equal(kinds.size, 7);
});

test("a cat that comes back is in the window when the ones there are away", () => {
  const now = street(20, { from: 480, to: 840 });
  for (const first of firsts) {
    const roll = dice(first);
    const away = (cat) => ({ ...cat, now: cat.acts.length - 1 });
    const cats = goOn(gather(now, roll).map(away), 0, now, roll);
    assert.ok(inside(now.view, cats[0].place), String(first));
  }
});

test("no two cats are close to each other on a short street on a phone", () => {
  for (const width of [160, 180, 195]) {
    const now = street(2, { from: 0, to: width });
    for (const first of firsts) {
      const roll = dice(first);
      let cats = gather(now, roll);
      for (let step = 0; step < 100; step++) {
        cats = goOn(cats, Math.floor(roll() * cats.length), now, roll);
        const xs = cats.map((cat) => cat.place.x).sort((a, b) => a - b);
        for (let at = 1; at < xs.length; at++)
          assert.ok(xs[at] - xs[at - 1] > 40, `${width}, ${first}: ${xs}`);
      }
    }
  }
});

test("a cat without another free place comes back to its old one", () => {
  const roll = dice(0.5);
  const [cat] = gather(street(), roll);
  const last = { ...cat, now: cat.acts.length - 1 };
  // Nothing fits into a window this small.
  const [back] = goOn([last], 0, street(20, { from: 0, to: 10 }), roll);
  assert.equal(back.now, 0);
  assert.deepEqual(back.place, cat.place);
});

test("a cat on the pavement rests in the window", () => {
  for (let from = 0; from < 60; from++) {
    const view = { from, to: from + 300 };
    const places = placesOn({ ...street(20, view), person: 9 });
    const pavement = places.filter(({ kind }) => kind === "street");
    assert.ok(pavement.length > 0);
    for (const place of pavement) assert.ok(inside(view, place), String(from));
  }
});

test("a cat on a roof walks across it in one direction", () => {
  const roofs = placesOn(street()).filter(
    ({ kind, from, to }) => kind === "roof" && from < to,
  );
  assert.ok(roofs.length > 0);
  const ways = new Set();
  for (const place of roofs)
    for (const first of firsts) {
      const acts = visit(place, dice(first)).slice(0, -1);
      const { right } = acts[0];
      ways.add(right);
      assert.ok(acts.every((act) => act.right === right));
      assert.equal(acts[0].x, right ? place.from : place.to);
      assert.equal(acts.at(-1).x, right ? place.to : place.from);
    }
  assert.equal(ways.size, 2);
});

test("a cat that walked to its place still looks that way", () => {
  for (const place of placesOn(street()))
    for (const first of firsts) {
      const acts = visit(place, dice(first));
      const rests = acts.findIndex(({ move }) => !move);
      const before = acts[rests - 1];
      if (before?.move === "goes")
        assert.equal(acts[rests].right, before.right, place.kind);
    }
});

test("no cat looks through a shutter, lies on the bunting or stands with the person", () => {
  const of = (state, person = 5) =>
    placesOn({
      lots: [{ art: "teahouse" }, { art: "twintowers", state }],
      view: { from: 0, to: 360 },
      person,
    });
  const has = (state, kind) =>
    of(state).some((place) => place.kind === kind && place.x > 60);
  assert.deepEqual(
    ["applied", "closed", "offer"].map((state) => [
      has(state, "window"),
      has(state, "over"),
    ]),
    [
      [true, true],
      [false, true],
      [true, false],
    ],
  );
  const beside = (places) => places.filter(({ x }) => x > 100 && x < 120);
  assert.ok(beside(of("applied")).length > 0);
  assert.deepEqual(beside(of("applied", 1)), []);
});

test("a cat that walks starts and ends behind a building, a roof or the window", () => {
  const { lots, view } = street();
  for (const place of placesOn(street())) {
    const acts = visit(place, dice(0.4));
    const [first] = acts;
    const last = acts.at(-2);
    assert.equal(acts.at(-1).move, "away");
    if (first.move === "comes") {
      assert.equal(last.move, "leaves");
      continue;
    }
    const end = last.x + (last.right ? last.go : -last.go);
    for (const x of [first.x, end])
      assert.ok(
        x + 18 <= view.from ||
          x >= view.to ||
          (lots[Math.floor(x / 60)].art !== "plot" && x % 60 === 20),
        `${place.kind} at ${x}`,
      );
  }
});

test("on the first day there is a cat too", () => {
  const empty = { ...street(0), lots: [{ art: "teahouse" }] };
  for (const first of firsts)
    assert.ok(choose(empty, [], dice(first)), String(first));
});

test("an application keeps its cat, and each coat has some", () => {
  const ids = Array.from({ length: 100 }, (_, index) => `application-${index}`);
  assert.deepEqual(ids.map(coatOf), ids.map(coatOf));
  assert.equal(new Set(ids.map(coatOf)).size, COATS.length);
});
