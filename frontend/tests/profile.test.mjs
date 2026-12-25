import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of these modules; none of them uses React.
const model = await import("../src/screens/profile/model.ts");

test("the form's dates become stored dates or say how to fix them", () => {
  const draft = (patch) => ({ ...model.dateDraft(null), ...patch });
  assert.deepEqual(model.datesOf(draft({})), { dates: null });
  assert.deepEqual(model.datesOf(draft({ startYear: "2021" })), {
    dates: { kind: "single", start: "2021" },
  });
  assert.deepEqual(
    model.datesOf(
      draft({ startYear: "2021", startMonth: "03", current: true }),
    ),
    { dates: { kind: "period", start: "2021-03", current: true } },
  );
  assert.deepEqual(
    model.datesOf(
      draft({ startYear: "2019", endYear: "2021", endMonth: "06" }),
    ),
    {
      dates: { kind: "period", start: "2019", end: "2021-06", current: false },
    },
  );
  assert.match(
    model.datesOf(draft({ endYear: "2020" })).error,
    /the year it began/,
  );
  assert.match(model.datesOf(draft({ startYear: "21" })).error, /four digits/);
  assert.match(
    model.datesOf(draft({ startYear: "2022", endYear: "2020" })).error,
    /before the day it began/,
  );
  // A month without its year is asked about, not dropped.
  for (const [dates, at] of [
    [{ startMonth: "03" }, "start"],
    [{ startYear: "2021", endMonth: "03" }, "end"],
  ]) {
    const read = model.datesOf(draft(dates));
    assert.match(read.error, /^Add the year it/);
    assert.deepEqual([read.at, read.part], [at, "year"]);
  }
  // Only the control that is wrong is named: the month within one year.
  for (const [end, part] of [
    [{ endYear: "2020" }, "year"],
    [{ endYear: "2022", endMonth: "01" }, "month"],
  ])
    assert.deepEqual(
      (({ at, part }) => ({ at, part }))(
        model.datesOf(draft({ startYear: "2022", startMonth: "03", ...end })),
      ),
      { at: "end", part },
    );
  assert.deepEqual(
    model.dateDraft({ kind: "period", start: "2022-02", current: true }),
    {
      startYear: "2022",
      startMonth: "02",
      endYear: "",
      endMonth: "",
      current: true,
    },
  );
});

test("a new entry goes before the first older one; a full list is spread out", () => {
  const entries = [
    {
      id: "a",
      position: 10,
      dates: { kind: "period", start: "2022", current: true },
    },
    {
      id: "b",
      position: 20,
      dates: { kind: "period", start: "2019", end: "2021" },
    },
    { id: "c", position: 30, dates: null },
  ];
  // Between the current job and the one that ended in 2021.
  assert.deepEqual(
    model.placeNew(entries, { kind: "period", start: "2021", end: "2023" }),
    { position: 15, moves: [] },
  );
  // Newest of all: before the first.
  assert.equal(
    model.placeNew(entries, { kind: "single", start: "9999" }).position,
    9,
  );
  // Without dates: last.
  assert.deepEqual(model.placeNew(entries, null), { position: 31, moves: [] });
  // No room between 1 and 2: the list is spread ten apart.
  const tight = [
    { id: "a", position: 1, dates: { kind: "single", start: "2024" } },
    { id: "b", position: 2, dates: { kind: "single", start: "2020" } },
  ];
  const placed = model.placeNew(tight, { kind: "single", start: "2022" });
  assert.deepEqual(placed, {
    position: 11,
    moves: [{ id: "b", position: 21, dates: tight[1].dates }],
  });
});

test("skills of the record: once each, the most used first", () => {
  assert.deepEqual(
    model.allSkills([
      { skills: ["SQL", "Python"] },
      { skills: ["python", "Go"] },
    ]),
    ["Python", "SQL", "Go"],
  );
  assert.equal(model.linkHref("example.org"), "https://example.org");
  assert.equal(model.linkText({ url: "https://example.org/" }), "example.org");
});

const entry = (patch) => ({
  id: "entry",
  version: 3,
  verified: false,
  visibility: "visible",
  ...patch,
});
const highlight = (patch) => ({
  id: "highlight",
  version: 1,
  approved: true,
  visibility: "visible",
  ...patch,
});

test("a fact needs no language to be checked", () => {
  assert.equal(model.checkOf(entry()), "unverified");
  assert.equal(model.checkOf(entry({ verified: true })), "verified");
  assert.equal(model.checkOf(highlight()), "verified");
  assert.equal(model.checkOf(highlight({ approved: false })), "unverified");
});

test("Undo says again what a fact said before", () => {
  const entry = { id: "a", version: 1, verified: false };
  const asked = { ...entry, visibility: "ask" };
  assert.deepEqual(model.undoReview(asked, { visibility: "hidden" }), {
    visibility: "ask",
  });
  assert.deepEqual(
    model.undoReview(asked, { verified: true, visibility: "ask" }),
    { verified: false, visibility: "ask" },
  );
});

test("the facts to check leave out verified and hidden ones", () => {
  const done = highlight({ id: "done" });
  const hidden = highlight({ id: "hidden", visibility: "hidden" });
  const open = highlight({ id: "open", approved: false });
  const ids = (parent) =>
    model.factsToCheck(parent, [done, hidden, open]).map((fact) => fact.id);
  assert.deepEqual(ids(entry()), ["entry", "open"]);
  assert.deepEqual(ids(entry({ visibility: "ask" })), ["entry", "open"]);
  assert.deepEqual(ids(entry({ verified: true })), ["open"]);
  // Nothing of a hidden entry reaches a CV.
  assert.deepEqual(ids(entry({ visibility: "hidden" })), []);
});

test("verifying leaves existing labels alone", () => {
  assert.deepEqual(model.verifying([entry(), highlight()]), [
    {
      type: "entry",
      id: "entry",
      expected_version: 3,
      verified: true,
    },
    {
      type: "highlight",
      id: "highlight",
      expected_version: 1,
      verified: true,
    },
  ]);
});

test("a review above 200 facts goes out in order and stops at the first failure", async () => {
  const items = model.verifying(
    Array.from({ length: 450 }, (_, at) => entry({ id: `entry-${at}` })),
    () => "de",
  );
  const sent = [];
  await model.sendReview(items, async (batch) => sent.push(batch));
  assert.deepEqual(
    sent.map((batch) => batch.length),
    [200, 200, 50],
  );
  assert.deepEqual(sent.flat(), items);

  const refusal = Object.assign(Error("This record changed."), { status: 409 });
  const failAt = (at, error) => {
    let calls = 0;
    return async () => {
      calls += 1;
      if (calls === at) throw error;
      assert.ok(calls < at, "nothing is sent after a failure");
    };
  };
  await assert.rejects(model.sendReview(items, failAt(2, refusal)), {
    message: "200 of 450 facts are checked. This record changed.",
  });
  await assert.rejects(model.sendReview(items, failAt(1, refusal)), {
    message: "Nothing is checked. This record changed.",
  });
  // One fact alone is refused in the server's own words.
  await assert.rejects(
    model.sendReview(items.slice(0, 1), failAt(1, refusal)),
    { message: "This record changed." },
  );
  // Without an answer of the service, the result is not known.
  const lost = TypeError("Failed to fetch");
  const down = Object.assign(Error("Bad gateway"), { status: 502 });
  await assert.rejects(model.sendReview(items, failAt(3, down)), {
    message:
      "400 of 450 facts are checked. Chai could not confirm the rest. Look at what the page shows now.",
  });
  await assert.rejects(model.sendReview(items.slice(0, 3), failAt(1, lost)), {
    message:
      "Chai could not confirm the answers. Look at what the page shows now.",
  });
  await assert.rejects(model.sendReview(items.slice(0, 1), failAt(1, lost)), {
    message:
      "Chai could not confirm the answer. Look at what the page shows now.",
  });
});

test("a refusal only rules out the step it refused", () => {
  const refused = Object.assign(Error("Invalid value"), { status: 422 });
  assert.equal(model.saveFailureTitle(refused, false), "This was not kept.");
  assert.equal(
    model.saveFailureTitle(refused, true),
    "A part is kept, the rest is not.",
  );
  assert.equal(
    model.saveFailureTitle(TypeError("Failed to fetch"), false),
    "Chai could not confirm that this was kept.",
  );
  assert.equal(
    model.saveFailureTitle(Object.assign(Error(), { status: 503 }), true),
    "A part is kept. Chai could not confirm the rest.",
  );
});
