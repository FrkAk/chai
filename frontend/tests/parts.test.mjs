import { afterEach, beforeEach, test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of these modules.
const { dayWords, readDay, today } = await import("../src/ui/days.ts");
const { refusal } = await import("../src/ui/files.ts");
const { endDrafts, forgetDraft, keepDraft, ownDrafts, readDraft } =
  await import("../src/ui/drafts.ts");

const NOW = new Date(2026, 11, 22, 15, 0);

test("a day reads and is read back in words", () => {
  assert.equal(today(NOW), "2026-12-22");
  assert.equal(dayWords("2027-01-03"), "3 January 2027");
  assert.equal(dayWords(""), "");
  for (const typed of [
    "3 January 2027",
    " 3 jan 2027 ",
    "3. January 2027",
    "January 3, 2027",
    "Jan 3 2027",
    "3.1.2027",
    "03.01.2027",
    "2027-01-03",
  ])
    assert.equal(readDay(typed, NOW), "2027-01-03", typed);
});

test("a day without a year is the nearest one", () => {
  assert.equal(readDay("3 January", NOW), "2027-01-03");
  assert.equal(readDay("20 December", NOW), "2026-12-20");
  assert.equal(readDay("3.1.", NOW), "2027-01-03");
  assert.equal(readDay("today", NOW), "2026-12-22");
  assert.equal(readDay("Tomorrow", NOW), "2026-12-23");
  assert.equal(readDay("yesterday", NOW), "2026-12-21");
});

test("what means two days, or none, is not read", () => {
  assert.equal(readDay("", NOW), "");
  for (const typed of [
    "3/1/2027",
    "31 February 2027",
    "31 February",
    "3 Ju 2027",
    "3 Foo 2027",
    "0 May 2027",
    "13.13.2027",
    "soon",
    "2027",
  ])
    assert.equal(readDay(typed, NOW), null, typed);
});

test("a file is refused for its kind, its size and when it is empty", () => {
  const rule = { kinds: [".pdf"], limit: 20 };
  const MB = 1024 * 1024;
  assert.equal(refusal({ name: "CV.PDF", size: 20 * MB }, rule), null);
  assert.deepEqual(refusal({ name: "Portfolio.pdf", size: 38 * MB }, rule), {
    what: "Portfolio.pdf is too big: 38 MB.",
    help: "The limit is 20 MB.",
  });
  assert.equal(
    refusal({ name: "CV.docx", size: 5 }, rule).what,
    "CV.docx is not a PDF.",
  );
  assert.equal(
    refusal({ name: "CV.pdf", size: 0 }, rule).what,
    "CV.pdf is empty.",
  );
  // Just over the limit does not read as the limit itself.
  assert.match(refusal({ name: "a.pdf", size: 20 * MB + 1 }, rule).what, /21/);
});

/** A storage of the browser, as Object.keys sees it. */
beforeEach(() => {
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: Object.create({
      getItem(key) {
        return this[key] ?? null;
      },
      setItem(key, value) {
        this[key] = value;
      },
      removeItem(key) {
        delete this[key];
      },
    }),
  });
});
afterEach(() => delete globalThis.localStorage);

test("a draft comes back until it is forgotten", () => {
  const start = { title: "", tags: [] };
  assert.equal(readDraft("ad", start), null);
  keepDraft("ad", { title: "Engineer", tags: ["Python"] });
  keepDraft("note", "Ask about the team");
  assert.deepEqual(readDraft("ad", start), {
    title: "Engineer",
    tags: ["Python"],
  });
  forgetDraft("ad");
  assert.equal(readDraft("ad", start), null);
  assert.equal(readDraft("note", ""), "Ask about the team");
});

test("a draft of another form of the page is not used", () => {
  keepDraft("ad", { title: "Engineer" });
  assert.equal(readDraft("ad", { title: "", place: "" }), null);
  assert.equal(readDraft("ad", ""), null);
  assert.equal(readDraft("ad", []), null);
  localStorage.setItem("chai-draft:ad", "{");
  assert.equal(readDraft("ad", { title: "" }), null);
});

test("drafts are found again only in their own workspace", () => {
  assert.equal(ownDrafts("a"), false);
  keepDraft("ad", "one");
  assert.equal(ownDrafts("a"), false);
  assert.equal(readDraft("ad", ""), "one");
  assert.equal(ownDrafts("b"), true);
  assert.equal(readDraft("ad", ""), null);
});

// Last: after it this page keeps no draft any more.
test("signing out forgets all drafts and nothing else", () => {
  localStorage.setItem("chai-look", "dark");
  keepDraft("ad", "one");
  keepDraft("note", "two");
  endDrafts();
  // What still ran when the person left.
  keepDraft("late", "three");
  assert.deepEqual(Object.keys(localStorage), ["chai-look"]);
});
