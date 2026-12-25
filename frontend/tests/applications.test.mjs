import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of these modules; none of them uses React.
const filters = await import("../src/screens/applications/filters.ts");
const list = await import("../src/screens/applications/list.ts");
const words = await import("../src/screens/applications/words.ts");

// Friday 13 November 2026, 10:00 local time.
const now = new Date(2026, 10, 13, 10, 0);
const app = (fields) => ({
  id: "a1",
  stage: "shortlisted",
  ready: false,
  missing: [],
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-01T10:00:00Z",
  required_documents: ["cv", "letter"],
  requirements: [],
  ...fields,
});

test("an application is ready when it is shortlisted and nothing is missing", () => {
  assert.equal(words.stageOf(app({})), "shortlisted");
  assert.equal(words.stageOf(app({ ready: true })), "ready");
  assert.equal(words.stageOf(app({ stage: "offer" })), "offer");
  assert.equal(words.stageOf(app({ stage: "closed", ready: true })), "closed");
});

test("the most urgent first: a day to keep, to send, to finish, quiet for long, everything else", () => {
  const rows = [
    app({ id: "closed-old", stage: "closed", closed_on: "2026-10-01" }),
    app({ id: "closed-new", stage: "closed", closed_on: "2026-11-01" }),
    app({ id: "sent", stage: "applied", quiet_since: "2026-11-02" }),
    app({ id: "sent-later", stage: "applied", quiet_since: "2026-11-09" }),
    app({
      id: "talk",
      stage: "interview",
      next_interview: { day: "2026-11-16" },
    }),
    app({ id: "offer", stage: "offer", answer_by: "2026-11-20" }),
    app({
      id: "quiet",
      stage: "applied",
      quiet_since: "2026-10-01",
      reminder: "close",
    }),
    app({
      id: "quietest",
      stage: "applied",
      quiet_since: "2026-08-01",
      reminder: "close",
    }),
    app({ id: "undated" }),
    app({ id: "dated", deadline: "2026-11-20" }),
    app({ id: "ready", ready: true }),
  ];
  assert.deepEqual(
    list.sortRows(rows, "needs").map((row) => row.id),
    [
      "talk",
      "offer",
      "ready",
      "dated",
      "undated",
      "quietest",
      "quiet",
      "sent-later",
      "sent",
      "closed-new",
      "closed-old",
    ],
  );
  assert.deepEqual(
    ["talk", "offer", "ready", "dated", "quiet", "sent"].map((id) =>
      list.groupOf(rows.find((row) => row.id === id)),
    ),
    [0, 0, 1, 2, 3, 4],
  );
  const first = (sort, ...rows) => list.sortRows(rows, sort)[0].id;
  assert.equal(
    first(
      "updated",
      app({ id: "old" }),
      app({ id: "new", updated_at: "2026-11-12T00:00Z" }),
    ),
    "new",
  );
  assert.equal(
    first(
      "deadline",
      app({ id: "none" }),
      app({ id: "day", deadline: "2026-11-20" }),
    ),
    "day",
  );
  assert.equal(
    first(
      "applied",
      app({ id: "unsent" }),
      app({ id: "before", applied_at: "2026-10-01T09:00Z" }),
      app({ id: "last", applied_at: "2026-11-01T09:00Z" }),
    ),
    "last",
  );
});

test("interviews and answers due go by the moment, not by the day in their zone", () => {
  const talk = (id, day, time, offset) =>
    app({ id, stage: "interview", next_interview: { day, time, offset } });
  const rows = [
    talk("berlin", "2026-11-16", "09:00", "+01:00"),
    talk("tokyo", "2026-11-16", "14:00", "+09:00"),
    talk("pago", "2026-11-15", "23:00", "-11:00"),
  ];
  assert.deepEqual(
    list.sortRows(rows, "needs").map((row) => row.id),
    ["tokyo", "berlin", "pago"],
  );
});

test("the next deadline goes first, then the priority, then the oldest", () => {
  const rows = [
    app({ id: "undated-first", priority: 1 }),
    app({ id: "soon", deadline: "2026-11-14" }),
    app({ id: "later", priority: 1, deadline: "2026-12-20" }),
    app({
      id: "same-day-new",
      priority: 2,
      deadline: "2026-11-20",
      created_at: "2026-11-12T00:00Z",
    }),
    app({ id: "same-day-old", priority: 2, deadline: "2026-11-20" }),
    app({ id: "same-day-first", priority: 1, deadline: "2026-11-20" }),
    app({ id: "undated" }),
  ];
  const order = [
    "soon",
    "same-day-first",
    "same-day-old",
    "same-day-new",
    "later",
    "undated-first",
    "undated",
  ];
  const ready = rows.map((row) => ({ ...row, ready: true }));
  for (const [sort, some] of [
    ["needs", ready],
    ["needs", rows],
    ["deadline", rows],
  ])
    assert.deepEqual(
      list.sortRows(some, sort).map((row) => row.id),
      order,
    );
});

test("several together: only what can be done with every one of them", () => {
  const sent = app({ stage: "applied", applied_at: "2026-10-01T00:00Z" });
  const draft = app({});
  const closed = app({ stage: "closed", outcome: "rejected" });
  const can = (...picked) =>
    ["no_reply", "close", "reopen", "priority"].filter((what) =>
      list.canAll(picked, what),
    );
  assert.deepEqual(can(sent), ["no_reply", "close", "priority"]);
  assert.deepEqual(can(sent, draft), ["close", "priority"]);
  assert.deepEqual(can(closed), ["reopen"]);
  assert.deepEqual(can(closed, sent), []);
  assert.deepEqual(list.canEnd([sent, draft]), {
    no_response: false,
    accepted: false,
  });
  assert.deepEqual(list.canEnd([{ ...sent, stage: "offer" }]), {
    no_response: true,
    accepted: true,
  });
});

test("an answer can be kept for what was sent, and for what closed without one", () => {
  const can = (stage, outcome) => list.canAnswer(app({ stage, outcome }));
  assert.deepEqual(
    [
      can("shortlisted"),
      can("applied"),
      can("offer"),
      can("closed", "no_response"),
      can("closed", "rejected"),
    ],
    [false, true, true, true, false],
  );
});

test("Undo sends back what was there before, and nothing else", () => {
  const status = {
    outcome: null,
    applied_at: "2026-10-01T09:00:00Z",
    closed_on: null,
    concluded_on: null,
    closing_note: null,
  };
  const before = app({
    ...status,
    stage: "applied",
    snoozed_until: "2026-12-01",
    asked_again_on: "2026-11-01",
    replies: [{ id: "r1" }],
    deadline: "2026-10-05",
    priority: 2,
  });
  // An invitation moved it, ended the pause and is not the newest answer.
  assert.deepEqual(
    list.undoOf(before, {
      ...before,
      stage: "interview",
      snoozed_until: null,
      replies: [{ id: "r2" }, { id: "r1" }],
    }),
    {
      ...status,
      stage: "applied",
      snoozed_until: "2026-12-01",
      reply: { id: "r2", remove: true },
    },
  );
  assert.deepEqual(
    list.undoOf(before, { ...before, priority: 1, deadline: null }),
    { deadline: "2026-10-05", priority: 2 },
  );
  const closed = {
    ...before,
    stage: "closed",
    outcome: "rejected",
    closed_on: "2026-11-03",
    closing_note: "They chose someone else.",
  };
  assert.deepEqual(list.undoOf(closed, { ...before, snoozed_until: null }), {
    stage: "closed",
    outcome: "rejected",
    applied_at: "2026-10-01T09:00:00Z",
    closed_on: "2026-11-03",
    concluded_on: null,
    closing_note: "They chose someone else.",
  });
});

test("what comes next, in full, for the list", () => {
  const says = (fields) => words.nextInFull(app(fields), now);
  assert.equal(
    says({ ready: true, deadline: "2026-12-03" }),
    "Send it. Due 3 December",
  );
  assert.equal(says({ ready: true }), "Send it");
  assert.equal(
    says({ ready: true, open_requirements: 1, deadline: "2026-12-03" }),
    "Check what they ask for. Due 3 December",
  );
  assert.equal(
    says({ missing: ["letter", "requirement:r1"], deadline: "2026-11-15" }),
    "Missing: letter, 1 requirement. Due on Sunday",
  );
  const made = { cv_writing: "review", missing: ["cv", "letter"] };
  assert.equal(says(made), "Look at the new CV. Missing: letter");
  assert.equal(words.statusWords(app(made)), "New CV");
  assert.equal(
    says({ ...made, ready: true, missing: [] }),
    "Look at the new CV",
  );
  // The first CV, or a new one while the older one is there.
  for (const cv of [{ missing: ["cv"] }, { ready: true }]) {
    const due = { ...cv, deadline: "2026-11-15" };
    const failed = app({ ...due, cv_writing: "failed" });
    assert.equal(
      words.nextInFull(failed, now),
      "The new CV was not made. Due on Sunday",
    );
    // The older CV can still be sent.
    const stands = cv.ready ? "Ready to send" : "Not finished";
    assert.equal(words.standOf(failed), cv.ready ? "ready" : "shortlisted");
    assert.equal(list.GROUPS[list.groupOf(failed)], stands);
    assert.equal(words.lineHref(failed), "#applications/a1?look=writing");
    const running = app({ ...due, cv_writing: "running" });
    assert.equal(
      words.nextInFull(running, now),
      "Chai is putting the CV together. Due on Sunday",
    );
    assert.equal(words.statusWords(running), "In progress");
    assert.equal(words.lineHref(running), "#applications/a1");
    const review = app({ ...due, cv_writing: "review" });
    for (const one of [running, review])
      assert.equal(list.GROUPS[list.groupOf(one)], "Not finished");
  }
  const sent = { stage: "applied", quiet_since: "2026-10-01", quiet_days: 43 };
  assert.equal(
    says({ ...sent, reminder: "close" }),
    "Quiet for 43 days. Ask again, or close it",
  );
  assert.equal(
    says({ ...sent, reminder: "ask_again" }),
    "Quiet for 43 days. Time to ask again",
  );
  assert.equal(says(sent), "Sent 1 October. Quiet for 43 days");
  assert.equal(
    says({
      ...sent,
      asked_again_on: "2026-10-01",
      snoozed_until: "2026-12-01",
    }),
    "Asked again 1 October. Quiet for 43 days. You wait until 1 December",
  );
  assert.equal(
    says({ ...sent, last_reply: { kind: "other", date: "2026-10-01" } }),
    "They wrote 1 October. Quiet for 43 days",
  );
  assert.equal(
    says({
      stage: "interview",
      next_interview: { day: "2026-11-19", time: "16:00" },
    }),
    "Thursday 19 November, 16:00",
  );
  const closed = (outcome) =>
    says({ stage: "closed", outcome, closed_on: "2026-11-05" });
  assert.deepEqual(
    ["rejected", "no_response", "not_pursued", "accepted"].map(closed),
    [
      "They said no on 5 November",
      "No reply. Closed on 5 November",
      "You stopped on 5 November",
      "You took this job on 5 November",
    ],
  );
});

test("a time as people type it", () => {
  assert.deepEqual(
    [
      "9:30",
      "09.30",
      " 0930 ",
      "16:00",
      "9",
      "",
      "24:00",
      "9:60",
      "9:3",
      "noon",
    ].map(words.readTime),
    ["09:30", "09:30", "09:30", "16:00", "09:00", "", null, null, null, null],
  );
});

test("the list's filters live in its address, defaults left out", () => {
  const read = (query) => filters.readFilters(new URLSearchParams(query));
  const value = read("stage=applied&waiting=1&priority=2&sort=bogus");
  assert.equal(value.stage, "applied");
  assert.equal(value.waiting, "close");
  assert.equal(read("waiting=ask").waiting, "ask_again");
  assert.equal(read("waiting=constructor").waiting, "");
  assert.equal(value.sort, "needs");
  assert.deepEqual(filters.writeFilters(value), {
    stage: "applied",
    priority: "2",
    waiting: "1",
  });
  assert.equal(read("section=stats").stats, true);
  assert.equal(read("stage=draft").stage, "all");
  assert.equal(filters.filterCount(value), 1);
  assert.deepEqual(filters.writeFilters({ ...value, ...filters.unfiltered }), {
    stage: "applied",
    waiting: "1",
  });
  assert.deepEqual(
    filters.writeFilters({ ...value, ...filters.everything }),
    {},
  );
  assert.deepEqual(filters.deadlineQuery("week", new Date(2026, 10, 14)), {
    deadline_since: "2026-11-14",
    deadline_until: "2026-11-21",
  });
  assert.deepEqual(filters.deadlineQuery("overdue", new Date(2026, 10, 1)), {
    deadline_until: "2026-10-31",
  });
  assert.deepEqual(filters.deadlineQuery("none"), { has_deadline: false });
  assert.deepEqual(filters.deadlineQuery(""), {});
});

test("the pace of the answers is told only for those with a day", () => {
  assert.equal(list.pace(1, 9), " after 9 days");
  assert.equal(list.pace(1, 0), " the same day");
  assert.equal(list.pace(1, null), "");
  assert.equal(
    list.pace(12, 8.5),
    ". Where chai knows the day, half of the answers came within 9 days",
  );
  assert.equal(
    list.pace(12, 0),
    ". Where chai knows the day, half of the answers came the same day",
  );
  assert.equal(list.pace(12, null), "");
});
