// What the desk says about an application, without a browser.
import assert from "node:assert/strict";
import { test } from "node:test";
import { ApiError } from "../src/api/client.ts";
import {
  failure,
  interrupted,
  leftOut,
  startRefused,
} from "../src/screens/desk/cvWords.ts";
import { notReady } from "../src/screens/ai/programs.ts";
import { sortFiles } from "../src/screens/desk/files.ts";
import { fileSize } from "../src/ui/files.ts";
import { dayName, nearDay } from "../src/ui/format.ts";
import { leave, openHints } from "../src/screens/desk/hints.ts";
import { past, readBrief } from "../src/screens/desk/history.ts";
import { withoutStamp } from "../src/screens/desk/patches.ts";
import {
  currentOf,
  nextReady,
  queuePlace,
  versionsOf,
} from "../src/screens/desk/queue.ts";
import {
  sendBy,
  shortName,
  since,
  standing,
} from "../src/screens/desk/words.ts";
import { today } from "../src/ui/days.ts";
import {
  reopened,
  sentOn,
  undoOf,
  wasSent,
} from "../src/screens/applications/list.ts";
import {
  interviewWords,
  meetingOf,
  refusal,
} from "../src/screens/applications/words.ts";

const now = new Date(2026, 11, 22, 12);

test("a day is named with its year only when it is far away", () => {
  assert.equal(dayName("2027-01-03", now), "3 January");
  assert.equal(dayName("2026-07-01", now), "1 July");
  assert.match(dayName("2024-01-03", now), /3 January 2024/);
});

test("what to do next follows the last day of the ad", () => {
  assert.equal(sendBy(null, now), "send it. The ad names no last day");
  assert.equal(sendBy("2027-01-03", now), "send it before 3 January");
  assert.equal(sendBy("2026-12-23", now), "send it today. It closes tomorrow");
  assert.equal(sendBy("2026-12-22", now), "send it today. It closes today");
  assert.equal(
    sendBy("2026-12-21", now),
    "see if they still take applications. The last day was 21 December",
  );
});

test("the button Next names a company by its first words", () => {
  assert.equal(shortName("Meridian Insurance Group"), "Meridian");
  assert.equal(shortName("The Tea House"), "Tea House");
  assert.equal(shortName("Blue Harbor Labs"), "Blue Harbor");
  assert.equal(shortName("Dr. Sommer Practice"), "Dr. Sommer");
  assert.equal(shortName("Bank of Example"), "Bank");
  assert.equal(shortName("Voltline"), "Voltline");
});

test("a refusal says what to do about it", () => {
  assert.match(refusal(new TypeError("Failed to fetch")), /did not answer/);
  assert.match(
    refusal(new ApiError({ details: { current_version: 2 } }, 409)),
    /changed somewhere else/,
  );
  assert.equal(refusal(new ApiError({ message: "No." }, 409)), "No.");
  assert.equal(refusal(new ApiError({ message: "No." }, 400)), "No.");
});

test("a day that is near has the name of its weekday", () => {
  assert.equal(nearDay("2026-12-22", now), "today");
  assert.equal(nearDay("2026-12-23", now), "tomorrow");
  assert.equal(nearDay("2026-12-27", now), "Sunday");
  assert.equal(nearDay("2026-12-29", now), "29 December");
  assert.equal(nearDay("2026-12-20", now), "20 December");
  assert.equal(
    interviewWords({ day: "2026-12-24", time: "16:00" }, now, true),
    "Thursday 24 December, 16:00",
  );
  assert.equal(
    interviewWords({ day: "2026-12-24" }, now, true),
    "Thursday 24 December",
  );
});

test("how long ago is said in whole words", () => {
  const at = now.getTime();
  assert.equal(since(at - 20_000, at), "1 minute ago");
  assert.equal(since(at - 12 * 60_000, at), "12 minutes ago");
  assert.equal(since(at - 3 * 3_600_000, at), "3 hours ago");
  assert.equal(since(at - 50 * 3_600_000, at), "on 20 December");
});

test("a new day begins at midnight where the person is", () => {
  assert.equal(today(new Date(2026, 11, 22, 0, 30)), "2026-12-22");
  assert.equal(today(new Date(2026, 11, 21, 23, 30)), "2026-12-21");
});

/** An application as the service answers it, with what a test needs. */
const app = (changes) => ({
  id: "a",
  stage: "applied",
  outcome: null,
  applied_at: new Date(2026, 9, 31, 12).toISOString(),
  closed_on: null,
  concluded_on: null,
  closing_note: null,
  asked_again_on: null,
  snoozed_until: null,
  documents_count: 1,
  missing: [],
  replies: [],
  ...changes,
});
const reply = (kind, changes) => ({
  id: kind,
  kind,
  date: "2026-12-13",
  note: "",
  interview: null,
  answer_by: null,
  created_at: "2026-12-13T09:00:00Z",
  ...changes,
});

test("a later follow-up, a wait or a reminder takes precedence over a message", () => {
  const next = (changes) =>
    standing(
      app({
        last_reply: reply("other"),
        quiet_since: "2026-12-13",
        ask_again_on: "2026-12-27",
        ...changes,
      }),
      undefined,
      now,
    ).next;
  assert.equal(next({}), "open Notes");
  assert.equal(next({ reminder: "ask_again" }), "ask again, or close it");
  assert.equal(next({ snoozed_until: "2026-12-28" }), "wait until 28 December");
  assert.equal(
    next({
      asked_again_on: "2026-12-14",
      quiet_since: "2026-12-14",
      ask_again_on: "2026-12-28",
    }),
    "ask again on 28 December",
  );
});

test("a building says where the application stands and what comes next", () => {
  const says = (changes, waiting) =>
    Object.values(standing(app(changes), waiting, now));
  assert.deepEqual(says({ quiet_days: 52, reminder: "close" }), [
    "Quiet for 52 days",
    "You sent it on 31 October.",
    "ask again, or close it",
  ]);
  assert.deepEqual(says({ quiet_days: 0, ask_again_on: "2027-01-05" }), [
    "Sent",
    "You sent it on 31 October.",
    "ask again on 5 January",
  ]);
  assert.equal(
    says({ quiet_days: 20, snoozed_until: "2027-01-05" })[2],
    "wait until 5 January",
  );
  assert.deepEqual(
    says({
      stage: "shortlisted",
      missing: ["letter", "requirements"],
      open_requirements: 1,
      deadline: "2026-12-27",
    }).filter((_, index) => index !== 1),
    ["Not finished", "finish it by Sunday"],
  );
  assert.deepEqual(
    says({ stage: "shortlisted", missing: [], cv_writing: "review" }),
    ["New version to look at", "", "use it, or throw it away"],
  );
  assert.equal(
    says({ stage: "shortlisted", missing: ["cv", "letter"] })[2],
    "add your CV",
  );
  // Nothing is missing: what comes next is only what is true.
  const ready = { stage: "shortlisted", ready: true };
  assert.deepEqual(says(ready), [
    "Ready to send",
    "",
    "send it. The ad names no last day",
  ]);
  assert.deepEqual(says({ ...ready, cv_writing: "running" }), [
    "In progress",
    "",
    "wait for the new CV",
  ]);
  assert.deepEqual(says({ ...ready, cv_writing: "review" }), [
    "New version to look at",
    "",
    "use it, or throw it away",
  ]);
  // The older CV can still be sent.
  assert.deepEqual(says({ ...ready, cv_writing: "failed" }), [
    "Ready to send",
    "The new CV was not made.",
    "send it. The ad names no last day",
  ]);
  const first = { stage: "shortlisted", missing: ["cv"] };
  assert.deepEqual(says({ ...first, cv_writing: "running" }), [
    "In progress",
    "Missing: CV",
    "wait for the new CV",
  ]);
  assert.deepEqual(says({ ...first, cv_writing: "failed" }), [
    "Not finished",
    "Missing: CV",
    "start again, or add your own PDF",
  ]);
  assert.equal(
    says({ ...ready, cv_writing: "running", deadline: "2026-12-27" })[2],
    "finish it by Sunday",
  );
  const talk = { day: "2026-12-24", time: "16:00" };
  assert.deepEqual(says({ stage: "interview", next_interview: talk }), [
    "Door open",
    "They want to talk.",
    "interview on Thursday 24 December, 16:00",
  ]);
  assert.equal(says({ stage: "interview" })[2], "find a time with them");
  assert.equal(
    says({
      stage: "interview",
      replies: [reply("interview", { interview: talk })],
    })[2],
    "wait for their answer",
  );
  assert.deepEqual(says({ stage: "offer", answer_by: "2026-12-30" }), [
    "Flag up",
    "You have an offer.",
    "answer by 30 December",
  ]);
  const closed = { stage: "closed", closed_on: "2026-12-05" };
  assert.deepEqual(
    says({
      ...closed,
      outcome: "rejected",
      replies: [reply("interview"), reply("rejection")],
    }),
    [
      "Closed",
      "They said no on 5 December, after an interview.",
      "nothing. Your papers are kept",
    ],
  );
  assert.equal(
    says({ ...closed, outcome: "no_response" })[1],
    "No answer came. You closed it on 5 December.",
  );
  assert.equal(
    says({ ...closed, outcome: "not_pursued", applied_at: null })[1],
    "You stopped on 5 December. It was never sent.",
  );
  assert.deepEqual(says({ ...closed, outcome: "accepted" }, 3), [
    "Your door",
    "You took this job.",
    "tell the others who are waiting",
  ]);
  // Nothing is said about the others until they are read.
  assert.equal(says({ ...closed, outcome: "accepted" })[2], null);
  assert.equal(
    says({ ...closed, outcome: "accepted" }, 0)[2],
    "nothing. Your papers are kept",
  );
});

test("taking a stamp off takes its answer with it", () => {
  assert.deepEqual(withoutStamp(app()), { stage: "shortlisted" });
  assert.deepEqual(
    withoutStamp(
      app({ stage: "offer", replies: [reply("offer"), reply("interview")] }),
    ),
    { stage: "interview", reply: { id: "offer", remove: true } },
  );
  assert.deepEqual(
    withoutStamp(app({ stage: "interview", replies: [reply("interview")] })),
    { stage: "applied", reply: { id: "interview", remove: true } },
  );
  // The status was put right by hand: there is no answer to take out.
  assert.deepEqual(withoutStamp(app({ stage: "interview" })), {
    stage: "applied",
  });
  // The newest of two talks goes, the first one stays.
  const two = [
    reply("interview", { id: "first" }),
    reply("interview", { id: "second", created_at: "2026-12-14T09:00:00Z" }),
  ];
  assert.deepEqual(withoutStamp(app({ stage: "interview", replies: two })), {
    stage: "interview",
    reply: { id: "second", remove: true },
  });
});

test("the interview that is shown is the one that is changed", () => {
  const talk = (id, day, created_at) =>
    reply("interview", { id, created_at, interview: day && { day } });
  const early = talk("early", "2026-12-28", "2026-12-13T09:00:00Z");
  const late = talk("late", "2026-12-30", "2026-12-14T09:00:00Z");
  const open = talk("open", null, "2026-12-15T09:00:00Z");
  const shown = (replies, next_interview) =>
    meetingOf(app({ stage: "interview", replies, next_interview }))?.id;
  const next = { reply_id: "early", day: "2026-12-28" };
  assert.equal(shown([late, early], next), "early");
  assert.equal(shown([open, late, early], next), "early");
  // None is to come: the one without a time wants one, else the last one was it.
  assert.equal(shown([open, late, early]), "open");
  const back = talk("back", "2026-12-20", "2026-12-16T09:00:00Z");
  assert.equal(shown([back, late, early]), "late");
  assert.equal(shown([]), undefined);
});

test("opening again leads to what is written down", () => {
  const stage = (changes) =>
    reopened(app({ stage: "closed", ...changes })).stage;
  assert.equal(stage({ applied_at: null }), "shortlisted");
  assert.equal(stage(), "applied");
  assert.equal(stage({ replies: [reply("rejection")] }), "applied");
  assert.equal(stage({ replies: [reply("interview")] }), "interview");
  assert.equal(
    stage({ replies: [reply("interview"), reply("offer")] }),
    "offer",
  );
  // An answer counts, also where nobody wrote down when it was sent.
  assert.equal(stage({ applied_at: null, replies: [reply("offer")] }), "offer");
});

test("Undo restores every field a change can touch", () => {
  const before = app();
  // An answer came: it goes again, with the status it brought.
  const came = app({ stage: "interview", replies: [reply("interview")] });
  assert.deepEqual(undoOf(before, came), {
    stage: "applied",
    outcome: null,
    applied_at: before.applied_at,
    closed_on: null,
    concluded_on: null,
    closing_note: null,
    reply: { id: "interview", remove: true },
  });
  // An answer went: recording it again moves the status by itself.
  const talk = { day: "2026-12-24", time: "16:00", timezone: "Europe/Berlin" };
  const talks = app({
    stage: "interview",
    replies: [reply("interview", { interview: talk, note: "Sam" })],
  });
  assert.deepEqual(undoOf(talks, before), {
    reply: {
      kind: "interview",
      date: "2026-12-13",
      note: "Sam",
      interview: talk,
      answer_by: null,
      remove: false,
    },
  });
  // A pause is taken back, but only where one can be.
  const paused = app({ snoozed_until: "2027-01-05" });
  assert.equal(undoOf(before, paused).snoozed_until, null);
  const open = app({ stage: "shortlisted", applied_at: null });
  assert.ok(!("snoozed_until" in undoOf(open, paused)));
});

test("today is stamped with its hour, an earlier day at noon", () => {
  assert.deepEqual(sentOn(), { stage: "applied" });
  assert.deepEqual(sentOn("2026-12-01"), {
    stage: "applied",
    applied_at: new Date("2026-12-01T12:00:00").toISOString(),
  });
});

const file = (name, size = 1000) => ({ name, size });

test("on the day of a stamp without a time nobody can say what was sent", () => {
  const at = (day, hour) => new Date(2026, 11, day, hour, 5).toISOString();
  const { applied_at: noon } = sentOn("2026-12-20");
  assert.equal(wasSent(at(19, 23), noon), true);
  assert.equal(wasSent(at(20, 9), noon), null);
  assert.equal(wasSent(at(20, 15), noon), null);
  assert.equal(wasSent(at(21, 0), noon), false);
  // A stamp of the moment has its hour.
  assert.equal(wasSent(at(20, 15), at(20, 16)), true);
  assert.equal(wasSent(at(20, 17), at(20, 16)), false);
});

test("a PDF is taken with its source, everything else says what helps", () => {
  const pdf = file("cv.pdf");
  const tex = file("cv.tex");
  assert.deepEqual(sortFiles([pdf]), { pdf, source: null, no: null });
  assert.deepEqual(sortFiles([tex, pdf]), { pdf, source: tex, no: null });
  const refused = (...files) => {
    const { pdf, no } = sortFiles(files);
    assert.equal(pdf, null);
    return `${no.what} ${no.help}`;
  };
  assert.equal(
    refused(file("Letter-final.pages")),
    "Letter-final.pages could not be added. It is not a PDF. In Pages, choose File, Export, PDF, then add that file.",
  );
  assert.match(refused(file("cv.docx")), /In Word/);
  assert.match(refused(file("cv.odt")), /In LibreOffice/);
  assert.equal(
    refused(file("Portfolio.pdf", 38 * 1024 * 1024)),
    "Portfolio.pdf is too big: 38 MB. The limit is 20 MB. Save it with smaller pictures.",
  );
  assert.match(refused(pdf, file("two.pdf")), /Add one at a time/);
  assert.match(refused(tex), /no PDF with it/);
  assert.match(refused(file("empty.pdf", 0)), /is empty/);
  assert.equal(fileSize(1.2 * 1024 * 1024), "1.2 MB");
  assert.equal(fileSize(300), "1 kB");
});

test("a hint that was left stays left for that paper alone", () => {
  const kept = new Map();
  globalThis.localStorage = {
    getItem: (key) => kept.get(key) ?? null,
    setItem: (key, value) => kept.set(key, value),
  };
  try {
    const checks = [
      { code: "a", message: "A", line: null },
      { code: "b", message: "B", line: null },
    ];
    leave("one", checks[0]);
    assert.deepEqual(openHints({ id: "one", checks }), [checks[1]]);
    assert.deepEqual(openHints({ id: "two", checks }), checks);
    leave("one", checks[1]);
    assert.deepEqual(openHints({ id: "one", checks }), []);
    leave("one", null);
    assert.deepEqual(openHints({ id: "one", checks }), checks);
    kept.set("chai-draft:left-hints", "broken");
    assert.deepEqual(openHints({ id: "one", checks }), checks);
  } finally {
    delete globalThis.localStorage;
  }
});

test("the history is told in words, newest first", () => {
  const event = (id, kind, payload, changes) => ({
    id,
    type: "event",
    application_id: "a",
    actor: "owner",
    created_at: `2026-12-${id}T09:00:00Z`,
    event: { kind, payload, subject: { id: payload.reply } },
    ...changes,
  });
  const items = [
    event("20", "document_created", { fields: [] }),
    event("19", "reply_added", { reply: "gone", kind: "offer" }),
    event("18", "reply_added", { reply: "interview", kind: "interview" }),
    {
      id: "15",
      type: "note",
      application_id: "a",
      actor: "agent:Claude Code",
      created_at: "2026-12-15T09:00:00Z",
      note: { body: "Salary basis: the ad.", version: 2 },
    },
    event("14", "application_updated", { from: "shortlisted", to: "applied" }),
    event("10", "application_created", {}),
  ];
  const told = past(
    items,
    app({
      stage: "interview",
      applied_at: "2026-12-11T09:00:00Z",
      replies: [reply("interview", { date: "2026-12-17", note: "By video." })],
    }),
  );
  assert.deepEqual(
    told
      .filter(({ main }) => main)
      .map(({ day, what, more }) => [day, what, more]),
    [
      ["2026-12-17", "They invited you", "By video."],
      ["2026-12-15", "Note by Claude Code", "Salary basis: the ad."],
      ["2026-12-11", "You applied", undefined],
      ["2026-12-10", "You circled this job", undefined],
    ],
  );
  assert.deepEqual(told.find(({ note }) => note).note, {
    id: "15",
    version: 2,
    body: "Salary basis: the ad.",
    by: "Claude Code",
    day: "2026-12-15",
  });
  // What was taken back is only told with every change.
  assert.equal(told.length, items.length);
  assert.ok(told.some(({ what }) => what === "They made an offer. Taken back"));
});

test("every change is told without the names of the service", () => {
  const told = (kind, payload = {}, changes = {}) =>
    past(
      [
        {
          id: "1",
          type: "event",
          application_id: "a",
          actor: "agent:Claude Code",
          created_at: "2026-12-10T09:00:00Z",
          event: { kind, payload, subject: {} },
        },
      ],
      app(changes),
    ).map(({ what, more }) => [what, more])[0];
  const by = "Recorded by Claude Code";
  assert.deepEqual(told("document_created"), ["Paper added", by]);
  assert.deepEqual(
    told("application_updated", { fields: ["deadline", "snoozed_until"] }),
    ["Deadline and day to wait until changed", by],
  );
  for (const other of [
    told("application_updated", { fields: ["concluded_on"] }),
    told("verdict_kept"),
  ])
    assert.deepEqual(other, ["Something was changed", by]);
  // The person ended it, also when a program wrote it down.
  const closed = (outcome, closing_note) =>
    told(
      "application_updated",
      { from: "offer", to: "closed" },
      { stage: "closed", outcome, closing_note },
    );
  assert.deepEqual(closed("accepted"), ["You accepted the offer", by]);
  assert.deepEqual(closed("not_pursued", "Too far away."), [
    "You stopped",
    `${by}: Too far away.`,
  ]);
});

test("a brief is read as its title and parts", () => {
  assert.deepEqual(
    readBrief(
      "Interview brief: Freightwise, technical interview.\n\nWhat they need:\n- APIs\n- Workers\n\nA weak spot\nNo logistics.",
      "Freightwise",
    ),
    {
      title: "Technical interview",
      parts: [
        { heading: "What they need", lines: [], items: ["APIs", "Workers"] },
        { heading: "A weak spot", lines: ["No logistics."], items: [] },
      ],
    },
  );
});

const program = (state, changes) => ({ state, account: null, ...changes });

test("a program without an account shown can still be asked", () => {
  assert.equal(notReady(program("signed_in"), "codex"), null);
  assert.match(notReady(program("signed_out"), "codex").what, /signed out/);
  assert.match(notReady(program("later"), "claude").what, /did not answer/);
});

test("what did not work says the next step", () => {
  const says = (code, reset = null) =>
    Object.values(failure({ code, reset }, "claude")).join(" ");
  assert.match(
    says("pending_quota", "3:45pm"),
    /^The limit of your plan is reached\. Your plan is free again at 3:45pm\. Start again then\.$/,
  );
  assert.match(says("signed_out"), /^Claude Code is signed out\. Sign in/);
  assert.equal(
    says("model_unavailable"),
    "Your account does not have this model. Choose another in Settings.",
  );
  assert.match(says("later_code"), /Your papers are as they were/);
  assert.equal(says("unusable_answer"), says("later_code"));
  assert.match(says("no_heading"), /job, project or degree/);
  assert.match(
    says("pdf_failed"),
    /The text is kept.*small browser.*Start guide/,
  );
  assert.match(says("timeout"), /Nothing was kept/);
  assert.equal(
    failure({ code: "timeout", can_make_pdf: true }, "claude").help,
    "The text is kept.",
  );
  assert.deepEqual(failure({ code: "codex_warning" }, "codex"), {
    what: "Chai stopped because Codex reported a warning.",
    help: "Check your Codex settings before trying again.",
  });
  const refused = (code, status = 409) =>
    startRefused(new ApiError({ code, message: "No." }, status), "codex").what;
  assert.match(refused("changed"), /changed meanwhile/);
  assert.match(refused("choice_changed"), /model or the effort has changed/);
  assert.match(refused("busy"), /another CV/);
  assert.match(refused("no_ad_text"), /no text for this ad/);
  assert.match(refused("no_facts"), /job, project or degree/);
  assert.match(refused("signed_out"), /Codex is signed out/);
  assert.match(
    startRefused(new TypeError("Failed to fetch"), "codex").what,
    /did not answer/,
  );
});

test("a CV that was cut off says what is kept and what to press", () => {
  const says = (canMakePdf) => Object.values(interrupted(canMakePdf)).join(" ");
  assert.match(says(false), /papers are as they were.*Press “Start again”/);
  assert.match(says(true), /The text is kept.*“Make the PDF again”/);
  for (const text of [says(true), says(false)])
    assert.doesNotMatch(text, /fail|did not work|could not/);
});

test("what stays out of a CV is counted with its reason", () => {
  const none = {
    hidden: 0,
    unchecked: 0,
    no_dates: 0,
  };
  const says = (out) => leftOut({ left_out: { ...none, ...out } });
  assert.deepEqual(says({}), []);
  // What is hidden is the person's own choice and named beside it.
  assert.deepEqual(says({ hidden: 2 }), []);
  assert.deepEqual(says({ unchecked: 1 }), [
    "1 fact is not checked yet and stays out.",
  ]);
});

test("what is ready to send: its place, the next one after a stamp, the last one", () => {
  const queue = [{ id: "a" }, { id: "b" }, { id: "c" }];
  assert.deepEqual(queuePlace(queue, "b"), {
    position: 2,
    total: 3,
    previous: { id: "a" },
    next: { id: "c" },
  });
  assert.equal(queuePlace(queue, "x"), null);
  assert.equal(nextReady(queue, "b").id, "c");
  assert.equal(nextReady(queue, "c").id, "a");
  assert.equal(nextReady(queue, "x").id, "a");
  assert.equal(nextReady([{ id: "a" }], "a"), null);
});

test("the current revision of a kind is the one nothing replaces", () => {
  const revisions = [
    { id: "1", kind: "cv", created_at: "2026-11-01" },
    { id: "2", kind: "cv", created_at: "2026-11-02", previous_id: "1" },
    { id: "3", kind: "letter", created_at: "2026-11-03" },
  ];
  assert.equal(currentOf(revisions, "cv").id, "2");
  assert.equal(currentOf(revisions, "letter").id, "3");
  assert.equal(currentOf(revisions, "other"), null);
});

test("the version in use comes first, also when a later one was added", () => {
  // chai's version waited, a PDF was added, then chai's was used over it.
  const revisions = [
    { id: "own", kind: "cv", created_at: "2026-11-03", previous_id: "old" },
    { id: "chai", kind: "cv", created_at: "2026-11-02", previous_id: "own" },
    { id: "old", kind: "cv", created_at: "2026-11-01" },
    { id: "letter", kind: "letter", created_at: "2026-11-04" },
  ];
  assert.deepEqual(
    versionsOf(revisions, "cv").map(({ id }) => id),
    ["chai", "own", "old"],
  );
  assert.deepEqual(versionsOf(revisions, "other"), []);
});
