import { beforeEach, test } from "node:test";
import assert from "node:assert/strict";

// What was typed and not saved. The browser is a stand-in with little room.
const kept = new Map();
let room = Infinity;
const listeners = new Set();
Object.assign(globalThis, {
  localStorage: {
    getItem: (key) => kept.get(key) ?? null,
    setItem: (key, value) => {
      if (value.length > room) throw Error("QuotaExceededError");
      kept.set(key, value);
    },
    removeItem: (key) => kept.delete(key),
  },
  addEventListener: (name) => listeners.add(name),
  removeEventListener: (name) => listeners.delete(name),
});
// Two windows of one browser: each has its own page over the same storage.
const one = await import("../src/ui/drafts.ts");
const two = await import("../src/ui/drafts.ts?two");
const {
  attemptOf,
  dropDraft,
  dropSent,
  forgetDraft,
  hasDraft,
  isKept,
  isTaken,
  keepAgain,
  keepDraft,
  keyOf,
  readDraft,
} = one;
beforeEach(() => {
  room = Infinity;
  for (const page of [one, two]) page.forgetDraft("note");
  kept.clear();
  for (const page of [one, two]) page.readDraft("note", "");
});

test("a draft without room is said to be so, and lives with the page", () => {
  room = 20;
  keepDraft("note", { body: "short" });
  assert.equal(isKept("note"), true);
  keepDraft("note", { body: "a text that does not fit" });
  assert.equal(isKept("note"), false);
  assert.equal(isTaken("note"), false);
  assert.deepEqual(readDraft("note", { body: "" }), {
    body: "a text that does not fit",
  });
  assert.equal(listeners.has("beforeunload"), true);
  // With room again it is kept without a new letter.
  room = Infinity;
  keepAgain("note");
  assert.equal(isKept("note"), true);
  assert.equal(listeners.has("beforeunload"), false);
  forgetDraft("note");
  assert.equal(readDraft("note", { body: "" }), null);
});

test("a draft keeps its key until it is saved, also when it is thrown away", () => {
  keepDraft("note", "one");
  const { key } = attemptOf("note", "pinned");
  assert.equal(keyOf("note"), key);
  // What was chosen for the first try holds for the second.
  assert.equal(attemptOf("note", "not pinned").choice, "pinned");
  dropDraft("note");
  assert.equal(readDraft("note", ""), null);
  keepDraft("note", "one");
  assert.equal(keyOf("note"), key);
  // A page that is loaded later goes on with it.
  two.readDraft("note", "");
  assert.equal(two.keyOf("note"), key);
  forgetDraft("note");
  assert.notEqual(keyOf("note"), key);
});

test("only what was sent is forgotten", () => {
  keepDraft("note", "one");
  const key = keyOf("note");
  keepDraft("note", "one and two");
  assert.equal(dropSent("note", "one"), "one and two");
  assert.equal(readDraft("note", ""), "one and two");
  assert.notEqual(keyOf("note"), key);
  assert.equal(dropSent("note", "one and two"), null);
  assert.equal(readDraft("note", ""), null);
});

test("two windows have a draft each, and saving one leaves the other", () => {
  one.keepDraft("note", "of one");
  two.keepDraft("note", "of two");
  // The first has the place in the browser, the second knows that it has none.
  assert.equal(one.isKept("note"), true);
  assert.equal(two.isKept("note"), false);
  assert.equal(two.isTaken("note"), true);
  assert.notEqual(one.keyOf("note"), two.keyOf("note"));
  assert.equal(two.dropSent("note", "of two"), null);
  assert.equal(two.hasDraft("note"), false);
  assert.equal(hasDraft("note"), true);
  assert.equal(readDraft("note", ""), "of one");
});

test("the place of a saved draft goes to the one that had none", () => {
  one.keepDraft("note", "of one");
  two.keepDraft("note", "of two");
  one.dropSent("note", "of one");
  two.keepAgain("note");
  assert.equal(two.isKept("note"), true);
  assert.equal(one.readDraft("note", ""), "of two");
});

test("a draft that another window saved is kept again when its form closes", () => {
  one.keepDraft("note", "the same");
  assert.equal(two.readDraft("note", ""), "the same");
  one.forgetDraft("note");
  two.keepAgain("note");
  assert.equal(one.readDraft("note", ""), "the same");
});

test("only looking at a draft does not make it one of this page", () => {
  one.keepDraft("note", "of one");
  assert.equal(two.peekDraft("note", ""), "of one");
  two.keepDraft("note", "of two");
  assert.equal(one.readDraft("note", ""), "of one");
});

const { saveAnswers, clashes } =
  await import("../src/screens/setup/answers.ts");

/** Open a First steps answer with the text the person edited. */
function edit(field, text, was = "") {
  const draft = { text, was, version: 1 };
  keepDraft(field, draft);
  return {
    field,
    key: field,
    draft,
    saved: { text: was, version: 1 },
    shown: false,
    /** Reflect the write as the open question would. */
    confirmed(saved, draft) {
      this.saved = saved;
      this.draft = draft;
    },
  };
}

test("each answer is forgotten as soon as its own write succeeds", async () => {
  const work = edit("work", "cook");
  const out = edit("ruledOut", "No nights");
  const failure = new Error("Changed");
  await assert.rejects(
    saveAnswers(
      [work, out],
      async (field) => {
        if (field === "work") return { text: "cook", version: 2 };
        assert.equal(hasDraft("work"), false);
        throw failure;
      },
      (field, kept) => assert.deepEqual([field, kept], ["ruledOut", "work"]),
    ),
    failure,
  );
  assert.deepEqual(two.readDraft("ruledOut", out.draft), out.draft);
  work.saved = { text: "nurse", version: 3 };
  out.saved.version = 2;
  const sent = [];
  await saveAnswers(
    [work, out],
    async (...args) => {
      sent.push(args);
      return { text: "", version: 3 };
    },
    assert.fail,
  );
  assert.deepEqual(sent, [["ruledOut", "No nights", 2]]);
  assert.equal(hasDraft("ruledOut"), false);
});

test("words typed during a write start from the confirmed value", async () => {
  const name = edit("name", " Ali Example ");
  await saveAnswers(
    [name],
    async () => {
      keepDraft(name.key, { ...name.draft, text: "Alix Example" });
      return { text: "Ali Example", version: 2 };
    },
    assert.fail,
  );
  assert.deepEqual(two.readDraft(name.key, name.draft), {
    text: "Alix Example",
    was: "Ali Example",
    version: 2,
  });
  assert.equal(clashes(name), false);
  name.saved = { text: "Sam Example", version: 3 };
  assert.equal(clashes(name), true);
  await assert.rejects(
    saveAnswers(
      [name],
      async (_, text, version) => {
        assert.equal(version, 2);
        throw new Error("Changed");
      },
      () => {},
    ),
    /Changed/,
  );
  name.shown = true;
  await saveAnswers(
    [name],
    async (_, text, version) => {
      assert.equal(version, 3);
      return { text, version: 4 };
    },
    assert.fail,
  );
  assert.equal(hasDraft(name.key), false);
});

test("a draft already saved elsewhere is retired without a write", async () => {
  const country = edit("country", "", "AT");
  country.saved = { text: "", version: 2 };
  const name = edit("name", " Alex ", "Alex");
  await saveAnswers([country, name], assert.fail, assert.fail);
  assert.equal(hasDraft(name.key), false);
  assert.equal(hasDraft(country.key), false);
});
