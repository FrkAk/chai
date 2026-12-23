import { afterEach, beforeEach, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
// Node strips the types of this module.
const { choose, isStill, readChoice, streetLight } =
  await import("../src/ui/look.ts");

const LOOK = readFileSync(
  new URL("../public/assets/look.js", import.meta.url),
  "utf8",
);
const GLOBALS = ["document", "localStorage", "matchMedia", "window"];

let kept, refused, dark, reduced, root, frame, darkQuery;

/** A page of a browser: what look.js and look.ts ask of it. */
beforeEach(() => {
  kept = new Map();
  refused = false;
  dark = false;
  reduced = false;
  root = { dataset: {} };
  frame = { setAttribute: (_, value) => (frame.content = value) };
  darkQuery = new EventTarget();
  Object.defineProperty(darkQuery, "matches", { get: () => dark });
  const refuse = () => {
    if (refused) throw new Error("Storage is refused.");
  };
  globalThis.window = new EventTarget();
  globalThis.document = {
    documentElement: root,
    querySelector: () => frame,
  };
  globalThis.matchMedia = (query) =>
    query.includes("prefers-color-scheme") ? darkQuery : { matches: reduced };
  // Node warns about its own localStorage, so it is replaced, not assigned.
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      getItem: (key) => (refuse(), kept.get(key) ?? null),
      setItem: (key, value) => (refuse(), kept.set(key, value)),
    },
  });
});
afterEach(() => {
  for (const name of GLOBALS) delete globalThis[name];
});

/** Run look.js as the browser does, before any module. */
function open() {
  vm.runInNewContext(LOOK, {
    document,
    localStorage,
    matchMedia,
    addEventListener: window.addEventListener.bind(window),
  });
}
const shown = () => [root.dataset.theme, root.dataset.motion];

test("the first paint follows the computer until a look is chosen", () => {
  open();
  assert.deepEqual(shown(), ["light", "moving"]);
  dark = true;
  darkQuery.dispatchEvent(new Event("change"));
  assert.deepEqual(shown(), ["dark", "moving"]);
});

test("a kept look and Still hold from the first paint", () => {
  kept.set("chai-look", "dark").set("chai-motion", "still");
  open();
  assert.deepEqual(shown(), ["dark", "still"]);
  kept.set("chai-look", "light");
  dark = true;
  open();
  assert.equal(root.dataset.theme, "light");
});

test("the frame of the browser has the color of the header in both looks", () => {
  const css = readFileSync(
    new URL("../src/ui/tokens.css", import.meta.url),
    "utf8",
  );
  const [light, night] = [...css.matchAll(/--bar: (#\w+);/g)].map(
    (match) => match[1],
  );
  open();
  assert.equal(frame.content, light);
  choose("look", "dark");
  assert.equal(frame.content, night);
});

test("a picture that is not there is marked, and no more once it is", () => {
  const marks = [];
  const target = {
    localName: "img",
    toggleAttribute: (_, on) => marks.push(on),
  };
  open();
  for (const type of ["error", "load"])
    window.dispatchEvent(
      Object.defineProperty(new Event(type), "target", { value: target }),
    );
  assert.deepEqual(marks, [true, false]);
});

test("a value nobody can choose counts as the start value", () => {
  kept.set("chai-look", "purple").set("chai-motion", "");
  open();
  assert.deepEqual(shown(), ["light", "moving"]);
  assert.equal(readChoice("look"), "computer");
  assert.equal(readChoice("motion"), "moving");
});

test("a new choice shows at once and is kept", () => {
  open();
  choose("look", "dark");
  choose("motion", "still");
  assert.deepEqual(shown(), ["dark", "still"]);
  assert.equal(kept.get("chai-look"), "dark");
  choose("look", "computer");
  assert.equal(root.dataset.theme, "light");
});

test("without storage the start values hold, and a choice lasts for the page", () => {
  refused = true;
  open();
  assert.deepEqual(shown(), ["light", "moving"]);
  assert.equal(readChoice("street"), "clock");
  assert.equal(readChoice("list-only"), "no");
  choose("look", "dark");
  assert.equal(root.dataset.theme, "dark");
  assert.equal(readChoice("look"), "dark");
  // Once storage works again, a choice is kept.
  refused = false;
  choose("look", "light");
  assert.equal(readChoice("look"), "light");
  assert.equal(kept.get("chai-look"), "light");
});

test("printing is always light, and the look returns after it", () => {
  kept.set("chai-look", "dark");
  open();
  window.dispatchEvent(new Event("beforeprint"));
  assert.equal(root.dataset.theme, "light");
  window.dispatchEvent(new Event("afterprint"));
  assert.equal(root.dataset.theme, "dark");
});

test("the street is at dawn before 9:00, from 17:00 and in dark", () => {
  const at = (hour, minute = 0) => new Date(2026, 11, 22, hour, minute);
  open();
  assert.equal(streetLight(at(8, 59)), "dawn");
  assert.equal(streetLight(at(9)), "day");
  assert.equal(streetLight(at(16, 59)), "day");
  assert.equal(streetLight(at(17)), "dawn");
  choose("look", "dark");
  assert.equal(streetLight(at(12)), "dawn");
  choose("street", "day");
  assert.equal(streetLight(at(22)), "day");
  choose("street", "dawn");
  assert.equal(streetLight(at(12)), "dawn");
});

test("pictures stand still when chosen or when the computer asks", () => {
  assert.equal(isStill(), false);
  choose("motion", "still");
  assert.equal(isStill(), true);
  choose("motion", "moving");
  reduced = true;
  assert.equal(isStill(), true);
});
