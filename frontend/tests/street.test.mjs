import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of these modules; none of them uses React.
const street = await import("../src/screens/street/model.ts");
const words = await import("../src/screens/applications/words.ts");

const now = new Date(2026, 11, 22, 10, 0); // Tuesday 22 December
const row = (id, fields = {}) => ({
  id,
  stage: "shortlisted",
  ready: false,
  empty: false,
  building: "bakery",
  missing: [],
  open_requirements: 0,
  job: { title: `Role ${id}`, company: `Company ${id}` },
  ...fields,
});
const applied = (id, quiet_days, fields = {}) =>
  row(id, {
    stage: "applied",
    quiet_days,
    quiet_since: isoAgo(quiet_days),
    ...fields,
  });
/** The ISO day `days` before street. */
function isoAgo(days) {
  const day = new Date(2026, 11, 22 - days);
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
}
const things = (rows) => street.thingsToday(rows, 30, now);

test("a day reads as people say it, with its year only when it is far away", () => {
  const due = (day) => words.dueWords(day, now);
  assert.equal(due("2026-12-18"), "was due on 18 December");
  assert.equal(due("2026-12-21"), "was due yesterday");
  assert.equal(due("2026-12-22"), "due today");
  assert.equal(due("2026-12-23"), "due tomorrow");
  assert.equal(due("2026-12-27"), "due on Sunday");
  assert.equal(due("2026-12-29"), "due 29 December");
  assert.equal(due("2027-01-03"), "due 3 January");
  assert.equal(due("2028-01-03"), "due 3 January 2028");
});

test("an interview names its time, and the place of another time zone", () => {
  const { timeZone } = Intl.DateTimeFormat().resolvedOptions();
  const at = (interview) => words.interviewWords(interview, now);
  assert.equal(at({ day: "2026-12-24" }), "Thursday");
  assert.equal(
    at({ day: "2026-12-24", time: "16:00", timezone: timeZone }),
    "Thursday, 16:00",
  );
  assert.equal(
    at({ day: "2027-01-14", time: "09:30", timezone: "Asia/Ho_Chi_Minh" }),
    "14 January, 09:30 in Ho Chi Minh",
  );
});

/** Run something where it is another time than here. */
function inZone(zone, run) {
  const before = process.env.TZ;
  process.env.TZ = zone;
  try {
    run();
  } finally {
    if (before === undefined) delete process.env.TZ;
    else process.env.TZ = before;
  }
}

test("the day of an interview is named where it takes place", () => {
  const talk = {
    day: "2026-12-22",
    time: "23:55",
    timezone: "Pacific/Pago_Pago",
    offset: "-11:00",
  };
  // It is the 23rd here and still the 22nd there, an hour before it begins.
  const at = new Date("2026-12-23T09:42:00Z");
  inZone("Pacific/Kiritimati", () => {
    assert.equal(words.interviewWords(talk, at), "Today, 23:55 in Pago Pago");
    assert.equal(
      words.interviewWords(talk, at, true),
      "Tuesday 22 December, 23:55 in Pago Pago",
    );
    const app = row("A", { stage: "interview", next_interview: talk });
    assert.equal(
      street.thingsToday([app], 30, at)[0].text,
      "Today, 23:55 in Pago Pago",
    );
    // The clock on the wall says earlier, the moment is later.
    const here = row("B", {
      stage: "interview",
      next_interview: {
        day: "2026-12-23",
        time: "23:50",
        timezone: "Pacific/Kiritimati",
        offset: "+14:00",
      },
    });
    assert.deepEqual(
      street.standing([app, here]).map(({ id }) => id),
      ["A", "B"],
    );
  });
  // A zone that this browser has never heard of keeps nobody out.
  assert.equal(
    words.interviewWords({ ...talk, timezone: "Example/New_Town" }, at, true),
    "Tuesday 22 December, 23:55 in New Town",
  );
});

test("what comes next for an application, in every stage", () => {
  const next = (fields) => words.nextWords(row("A", fields), now);
  assert.equal(next({}), "No deadline");
  assert.equal(next({ missing: ["cv", "letter"] }), "Missing: CV, letter");
  assert.equal(next({ ready: true, deadline: "2027-01-03" }), "Due 3 January");
  assert.equal(
    next({ stage: "offer", answer_by: "2026-12-30" }),
    "Answer by 30 December",
  );
  assert.equal(
    next({ stage: "offer", last_reply: { date: "2026-12-19" } }),
    "Since 19 December",
  );
  // An interview that is over leaves the day of the invitation.
  assert.equal(
    next({ stage: "interview", last_reply: { date: "2026-12-13" } }),
    "Invited on 13 December",
  );
  assert.equal(
    next({ stage: "interview", last_reply: { date: "2026-12-22" } }),
    "Invited today",
  );
  const sent = { stage: "applied", quiet_since: "2026-12-22", quiet_days: 0 };
  assert.equal(next(sent), "Sent today");
  assert.equal(
    next({ ...sent, asked_again_on: "2026-12-22" }),
    "Asked again today",
  );
  assert.equal(
    next({ ...sent, last_reply: { date: "2026-12-22" } }),
    "They wrote today",
  );
  assert.equal(next({ ...sent, quiet_days: 1 }), "Quiet for 1 day");
  assert.equal(next({ ...sent, quiet_days: 12 }), "Quiet for 12 days");
});

test("today: send, finish and decide are one thing each, however many there are", () => {
  const ready = (id, fields) => row(id, { ready: true, ...fields });
  const one = things([
    ready("A", { deadline: "2027-01-03", priority: 1 }),
    ready("B", { deadline: "2026-12-31", priority: 2 }),
    row("C", { deadline: "2026-12-27", missing: ["letter", "requirement:r"] }),
    row("D", { deadline: "2027-02-01", missing: ["cv"] }),
    applied("E", 52, { reminder: "close" }),
    applied("F", 6),
  ]);
  assert.deepEqual(
    one.map(({ title, text, action }) => [title, text, action]),
    [
      // The first one due, not the one with the highest priority.
      [
        "Send 2 finished applications",
        "Start with Company B, due 31 December",
        "Open the first",
      ],
      ["Finish the letter for Company C", "Due on Sunday", "Open"],
      ["Make the CV for Company D", "Role D", "Open"],
      ["Company E, quiet for 52 days", "Ask again, or close it", "Decide"],
    ],
  );
  assert.deepEqual(
    one.map(({ href }) => href),
    [
      "#applications/B",
      "#applications/C",
      "#applications/D",
      "#applications/E",
    ],
  );

  const many = things([
    ready("A"),
    row("B", { deadline: "2026-12-27", missing: ["cv", "letter"] }),
    row("C", { deadline: "2026-12-29", missing: ["cv"] }),
    applied("D", 31, { reminder: "close" }),
    applied("E", 40, { reminder: "close" }),
  ]);
  assert.deepEqual(
    many.map(({ title, text }) => [title, text]),
    [
      ["Send the application to Company A", "It is ready"],
      ["Finish 2 applications due this week", "The first is due on Sunday"],
      ["2 are quiet for 30 days or more", "Close them together, or ask again"],
    ],
  );
  assert.equal(many[2].href, "#applications?stage=applied&waiting=1");

  const writing = (cv_writing, fields) => ({
    cv_writing,
    missing: ["cv"],
    ...fields,
  });
  const made = things([
    ready("A", writing("review", { missing: [] })),
    ready("B", { cv_writing: "failed" }),
    // Due soon, or with an older CV: a new one is made, so nothing is asked.
    row("C", writing("running", { deadline: "2026-12-23" })),
    ready("D", {
      cv_writing: "running",
      deadline: "2026-12-22",
      open_requirements: 1,
    }),
  ]);
  // The older CV that is still there is not the one to send.
  assert.deepEqual(
    made.map(({ title, text, action, href }) => [title, text, action, href]),
    [
      [
        "Look at the new CV for Company A",
        "Use it, or throw it away",
        "Look at it",
        "#applications/A?look=writing",
      ],
      [
        "The new CV for Company B was not made",
        "See why, and start again",
        "See why",
        "#applications/B?look=writing",
      ],
    ],
  );
  const [several] = things([
    row("A", writing("review")),
    row("B", writing("review", { deadline: "2026-12-27" })),
  ]);
  assert.equal(several.title, "Look at 2 new CVs");
  assert.equal(several.text, "Start with Company B, due on Sunday");

  const late = things([
    row("A", { deadline: "2026-12-18", missing: ["cv"] }),
    row("B", { deadline: "2026-12-27", missing: ["requirement:r"] }),
    applied("C", 15, { reminder: "ask_again" }),
    applied("D", 35, { reminder: "close" }),
    applied("E", 20, { reminder: "ask_again" }),
  ]);
  assert.deepEqual(
    late.map(({ title, text }) => [title, text]),
    [
      ["Finish 2 applications", "The first was due on 18 December"],
      // Those to close and those to ask about are two decisions.
      ["Company D, quiet for 35 days", "Ask again, or close it"],
      ["2 are quiet for 15 days or more", "Ask again, or wait"],
    ],
  );
  assert.equal(
    things([
      row("A", { deadline: "2026-12-23", missing: ["requirement:r"] }),
    ])[0].title,
    "Finish the application for Company A",
  );
});

test("a CV in progress stands beside the street with its deadline, whatever else is there", () => {
  const making = row("Z", {
    ready: true,
    cv_writing: "running",
    deadline: "2026-12-23",
  });
  const rows = [
    row("O", { stage: "offer" }),
    row("I", { stage: "interview" }),
    row("R", { ready: true }),
    applied("S", 3),
    row("N", { deadline: "2026-12-22" }),
    making,
  ];
  const shown = street.standing(rows);
  assert.equal(shown.length, rows.length);
  assert.ok(shown.includes(making));
  assert.equal(
    words.nextWords(making, now),
    "Chai is putting the CV together. Due tomorrow",
  );
  assert.equal(street.buildingState(making), "draft");
  assert.match(street.buildingWords(making, now), /, not finished\. Chai is/);
  // One that failed leaves the older CV, which can be sent.
  const failed = { ...making, cv_writing: "failed" };
  assert.equal(street.buildingState(failed), "ready");
  assert.match(
    street.buildingWords(failed, now),
    /, ready to send\. The new CV was not made\. Due tomorrow/,
  );
});

test("an undated request cannot displace an application due today", () => {
  const request = row("A", { ready: true, open_requirements: 1 });
  for (const ready of [true, false]) {
    const due = row("B", { ready, deadline: isoAgo(0) });
    assert.equal(things([request, due])[0].href, "#applications/B");
  }
  const first = things([
    { ...request, deadline: isoAgo(0) },
    row("B", { ready: true }),
  ]);
  assert.equal(first[0].title, "Look at Company A once more");
  assert.equal(first[0].href, "#applications/A");
});

test("today: an interview by tomorrow and an offer to answer this week come first", () => {
  const rows = [
    row("A", { ready: true, open_requirements: 1 }),
    row("B", { stage: "interview", next_interview: { day: "2026-12-23" } }),
    row("C", { stage: "offer", answer_by: "2026-12-29" }),
    // Later than that they stand in the list only.
    row("D", { stage: "interview", next_interview: { day: "2026-12-24" } }),
    row("E", { stage: "offer", answer_by: "2026-12-30" }),
    row("F", { stage: "offer", answer_by: "2026-12-20" }),
  ];
  assert.deepEqual(
    things(rows).map(({ title, text }) => [title, text]),
    [
      ["Interview with Company B", "Tomorrow"],
      [
        "Answer 2 offers",
        "Company C, Answer by 29 December · Company F, Answer by 20 December",
      ],
      ["Look at Company A once more", "One thing they ask for is still open"],
    ],
  );
  const open = things([
    row("A", { ready: true, open_requirements: 1 }),
    row("B", { ready: true, open_requirements: 2, deadline: "2026-12-30" }),
  ])[0];
  assert.equal(open.title, "Look at 2 applications once more");
  assert.equal(open.text, "3 things they ask for are still open");
  assert.equal(open.href, "#applications/B");
  assert.equal(
    things([rows[5]])[0].text,
    "They asked for an answer by 20 December",
  );
  assert.equal(street.thingsSign([], now), "Nothing scheduled today");
  assert.equal(street.thingsSign(things(rows), now), "Left to do");
  const due = things([row("A", { deadline: isoAgo(0) })])[0];
  assert.equal(street.thingsSign([due], now), "One thing today");
  assert.equal(
    street.thingsSign(Array(3).fill(due), now),
    "Three things today",
  );
  assert.equal(street.thingsSign(Array(12).fill(due), now), "12 things today");
});

test("undated CVs, interviews and weekly questions each take one row", () => {
  const rows = [
    row("A", { missing: ["cv"] }),
    row("B", { missing: ["cv"] }),
    ...["C", "D"].map((id) =>
      row(id, { stage: "interview", next_interview: { day: isoAgo(0) } }),
    ),
    applied("E", 7, { news_due: true }),
    applied("F", 9, { news_due: true }),
  ];
  const list = things(rows);
  assert.deepEqual(
    list.map((t) => t.title),
    ["2 interviews", "2 jobs still need a CV", "Any news from Company E?"],
  );
  assert.deepEqual(
    list.flatMap((t) => t.apps.map((a) => a.id)),
    ["C", "D", "A", "B", "E", "F"],
  );
  assert.equal(list[2].news.id, "E");
  assert.equal(street.thingsSign(list, now), "Three things today");
});

test("the weekly question shares the quiet reminder and never repeats an interview", () => {
  for (const [days, reminder] of [
    [14, "ask_again"],
    [30, "close"],
  ]) {
    const app = applied("A", days, { reminder, news_due: true });
    const list = things([app]);
    assert.equal(list.length, 1);
    assert.equal(list[0].news, app);
    assert.equal(list[0].action, "Decide");
    assert.equal(things([{ ...app, news_due: false }])[0].news, undefined);
    const talk = things([{ ...app, next_interview: { day: isoAgo(0) } }]);
    assert.equal(talk.length, 1);
    assert.equal(talk[0].title, "Interview with Company A");
  }
});

test("the first ten open applications follow their buildings, across stages", () => {
  const rows = Array.from({ length: 12 }, (_, i) =>
    row(String(i), { on_street: true }),
  );
  rows[1].stage = "closed";
  rows[3].stage = "offer";
  assert.deepEqual(
    street.standing(rows).map((app) => app.id),
    ["0", "2", "3", "4", "5", "6", "7", "8", "9", "10"],
  );
  assert.deepEqual(street.streetOf(rows).shown, rows);
});

test("a building shows the state, and says it in one sentence", () => {
  const state = (fields) => street.buildingState(row("A", fields));
  assert.equal(state({ empty: true }), null);
  assert.equal(state({}), "draft");
  assert.equal(state({ ready: true, empty: true }), "ready");
  assert.equal(state({ stage: "applied" }), "applied");
  assert.equal(state({ stage: "closed", outcome: "accepted" }), "accepted");
  assert.equal(state({ stage: "closed", outcome: "rejected" }), "closed");
  assert.equal(
    street.buildingWords(applied("A", 52), now),
    "Role A - Company A, applied. Quiet for 52 days",
  );
  assert.equal(
    street.buildingWords(
      row("B", {
        stage: "closed",
        outcome: "accepted",
        closed_on: "2026-12-20",
      }),
      now,
    ),
    "Role B - Company B, you took this job. Closed on 20 December",
  );
  assert.equal(
    words.nameOf({ job: { title: "Data engineer" } }),
    "Data engineer",
  );
  assert.equal(words.nameOf({ job: {} }), "A job without a title");
});

test("what one sees at a building, for every state", () => {
  const says = (fields) => street.standsWords(row("A", fields));
  assert.equal(says({ empty: true }), "An empty plot. Nothing is written yet.");
  assert.equal(says({ stage: "offer" }), "Flag up. You have an offer.");
  assert.equal(
    says({ stage: "closed", outcome: "rejected" }),
    "Shutters down. The street goes on.",
  );
  assert.equal(
    says({ stage: "closed", outcome: "accepted" }),
    "Your door. The flag stays up.",
  );
});

test("a street is long from thirteen buildings on; who left it stands round the corner", () => {
  const open = (count) =>
    Array.from({ length: count }, (_, index) =>
      row(String(index), { on_street: true }),
    );
  const closed = (on_street) => row("X", { stage: "closed", on_street });
  assert.equal(street.streetOf(open(12)).long, false);
  const { shown, long, corner } = street.streetOf([
    ...open(12),
    closed(true),
    closed(false),
  ]);
  assert.deepEqual([shown.length, long, corner], [13, true, 1]);
});

test("no new job: it says whether chai looked, and only then that nothing is new", () => {
  const why = (fields, before = true) =>
    street.whyNothing(
      {
        enabled: true,
        source_count: 3,
        enabled_sources: 3,
        sources_failing: 0,
        running_tasks: 0,
        queued_tasks: 0,
        ...fields,
      },
      before,
    );
  assert.deepEqual(why({}), { text: "Nothing new. That is all for today." });
  assert.equal(
    why({ source_count: 0, enabled_sources: 0 }, false).text,
    "No jobs yet. They arrive as soon as chai knows where to look.",
  );
  assert.equal(
    why({ source_count: 1, enabled_sources: 1, sources_failing: 1 }).text,
    "Nothing new so far, but chai could not read your one source.",
  );
  assert.equal(
    why({ enabled_sources: 1 }).text,
    "Nothing new. You paused 2 of your 3 sources.",
  );
  // Paused altogether comes first, whatever failed before.
  assert.equal(
    why({ enabled_sources: 0, sources_failing: 2 }).text,
    "Chai is not looking for new jobs. You paused it.",
  );
  assert.equal(
    why({ queued_tasks: 1 }).text,
    "Nothing new so far. Chai is looking right now.",
  );
});

test("equal deadlines and priorities keep activity order in each group", () => {
  for (const fields of [
    { ready: true },
    { cv_writing: "review" },
    { deadline: isoAgo(0) },
    { ready: true, open_requirements: 1 },
  ]) {
    const [group] = things([
      row("Newer", { ...fields, created_at: "2026-12-20" }),
      row("Older", { ...fields, created_at: "2026-11-30" }),
    ]);
    assert.deepEqual(
      group.apps.map((a) => a.id),
      ["Newer", "Older"],
    );
    assert.match(group.href, /^#applications\/Newer(\?|$)/);
  }
});
