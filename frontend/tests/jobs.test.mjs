import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of these modules; they use no React.
const choices = await import("../src/screens/jobs/filterChoices.ts");
const model = await import("../src/screens/jobs/model.ts");
const facts = await import("../src/screens/jobs/facts.ts");
const stated = await import("../src/screens/jobs/stated.ts");
const { marksOf, pointsOf } = await import("../src/screens/jobs/marks.ts");
const history = await import("../src/screens/jobs/history.ts");
const summary = await import("../src/screens/jobs/summary.ts");

const now = new Date(2026, 10, 13, 10, 0);
const signals = (fields = {}) => ({
  computed: true,
  language: "en",
  languages: ["en"],
  required: [],
  duplicate_checked: true,
  duplicate: null,
  no_longer_listed: false,
  unlisted_at: null,
  ...fields,
});
/** The group the server gives a new job with these fields. */
const groupOf = ({ triage, verdict }) =>
  triage === "new"
    ? {
        name: !verdict
          ? "unchecked"
          : verdict.verdict === "no_fit" && !verdict.kept_at
            ? "hidden"
            : "relevant",
        why: !verdict ? "waiting" : verdict.kept_at ? "kept" : verdict.verdict,
        kept_at: verdict?.kept_at ?? null,
      }
    : null;
const withGroup = (job) => ({ ...job, group: groupOf(job) });
const job = (fields = {}) =>
  withGroup({
    id: "j1",
    version: 1,
    title: "Data Engineer",
    company: "Northstar Labs",
    location: "Zurich",
    url: "",
    triage: "new",
    metadata: {},
    source: "linkedin",
    complete: true,
    application: null,
    application_count: 0,
    created_at: "2026-11-13T08:00:00",
    signals: signals(),
    dismissal: null,
    ...fields,
  });
const view = (query = "") => model.readView(new URLSearchParams(query));
/** The same address once a new job has a verdict. */
const grouped = (query = "") =>
  model.readView(new URLSearchParams(query), true);
const verdict = (value, fields = {}) => ({
  verdict: value,
  reason: "Day shifts in Bonn.",
  outdated: false,
  kept_at: null,
  judged_at: "2026-11-13T09:00:00Z",
  ...fields,
});
const kept = verdict("no_fit", { kept_at: "2026-11-13T10:00:00Z" });

test("the address gives the tab, the order and the filters, and only differences are written back", () => {
  const plain = view();
  assert.equal(plain.section, "new");
  assert.equal(plain.sort, "best");
  assert.deepEqual(model.viewQuery(plain), {
    section: undefined,
    verdict: undefined,
    q: undefined,
    sort: undefined,
    page: undefined,
    job: undefined,
    source: undefined,
    company: undefined,
    circle: undefined,
    location: undefined,
    posting_language: undefined,
    requires: undefined,
    signal: undefined,
    created_since: undefined,
    hide_unspoken: undefined,
    work_mode: undefined,
    employment: undefined,
    only_with_pay: undefined,
  });
  const dismissed = view("section=dismissed&dismissed_by=agent&job=j9");
  assert.equal(dismissed.sort, "dismissed");
  assert.equal(model.viewQuery(dismissed).dismissed_by, "agent");
  assert.equal(model.viewQuery(dismissed).sort, undefined);
  // Who put a job aside filters only the list Put aside.
  const elsewhere = { ...dismissed, section: "all" };
  assert.equal(model.viewQuery(elsewhere).dismissed_by, undefined);
  assert.equal(model.narrowed(elsewhere), false);
  // An unknown tab is New.
  assert.equal(view("section=shortlisted").section, "new");
});

test("a link to a job opens the tab that lists it", () => {
  const cases = [
    ["new", "new"],
    ["shortlisted", "all"],
    ["dismissed", "dismissed"],
    [undefined, "all"],
  ];
  for (const [triage, section] of cases) {
    const link = model.jobLink("j7", triage);
    const query = new URLSearchParams(
      Object.entries(link).filter(([, value]) => value),
    );
    const read = model.readView(query);
    assert.equal(read.section, section, triage);
    assert.equal(read.job, "j7");
    // Written back, the address is the same link.
    const written = Object.fromEntries(
      Object.entries(model.viewQuery(read)).filter(([, value]) => value),
    );
    assert.deepEqual(written, link);
  }
});

test("the list request names the tab, the filters and always the languages switch", () => {
  const fresh = model.listQuery(view("q=rust&source=linkedin"));
  assert.equal(fresh.triage, "new");
  assert.equal(fresh.q, "rust");
  assert.equal(fresh.source, "linkedin");
  assert.equal(fresh.hide_unspoken_required, false);
  assert.equal(fresh.include_counts, true);
  const all = model.listQuery(view("section=all&signal=incomplete"));
  assert.equal(all.triage, undefined);
  assert.equal(all.complete, false);
  assert.equal(all.signal, undefined);
  const dismissed = model.listQuery(
    view("section=dismissed&dismissed_by=agent&hide_unspoken=true"),
  );
  assert.equal(dismissed.sort, "dismissed");
  assert.equal(dismissed.dismissed_by, "agent");
  assert.equal(dismissed.hide_unspoken_required, true);
  // Chosen for good, it holds for new jobs until the address says otherwise.
  const chosen = (query) =>
    model.readView(new URLSearchParams(query), false, true);
  for (const [query, hides] of [
    ["", true],
    ["hide_unspoken=no", false],
    ["section=all", false],
  ])
    assert.equal(
      model.listQuery(chosen(query)).hide_unspoken_required,
      hides,
      query,
    );
  assert.equal(model.narrowed(chosen("")), true);
  assert.equal(model.narrowed(chosen("hide_unspoken=no")), false);
  const narrow = model.listQuery(
    view("work_mode=onsite&employment=part_time&only_with_pay=true"),
  );
  assert.equal(narrow.work_mode, "onsite");
  assert.equal(narrow.employment, "part_time");
  assert.equal(narrow.only_with_pay, true);
  // A value nobody offers is not sent, so it cannot fail the whole list.
  const unknown = model.listQuery(view("work_mode=moon&employment=king"));
  assert.equal(unknown.work_mode, undefined);
  assert.equal(unknown.employment, undefined);
});

test("a long list is read as far as its page needs, and a wrong page is the first", () => {
  const limit = (hash) => model.listQuery(view(hash)).limit;
  assert.equal(limit(""), 1000);
  assert.equal(limit("page=26"), 1000);
  assert.equal(limit("page=27"), 2000);
  for (const page of ["0", "-4", "two"])
    assert.equal(view(`page=${page}`).page, 1);
  assert.equal(model.viewQuery(view("page=3")).page, "3");
});

test("saved language filters use the preferred tags offered by Jobs", () => {
  const codes = JSON.parse(
    readFileSync(
      new URL("../../backend/chai/language_codes.json", import.meta.url),
      "utf8",
    ),
  );
  for (const [tag, preferred] of Object.entries(codes)) {
    assert.equal(view(`requires=${tag}`).filters.requires, preferred, tag);
  }
  const saved = view("posting_language=eng-US&requires=tl");
  assert.equal(saved.filters.posting_language, "en");
  assert.equal(saved.filters.requires, "fil");
  assert.deepEqual(
    model.chipsOf(saved).map((chip) => chip.words),
    ["In English", "Needs Filipino"],
  );
  assert.equal(view("requires=de-").filters.requires, "de-");
});

test("active filters read as chips, in words", () => {
  const chips = model.chipsOf(
    view(
      "section=dismissed&source=linkedin&requires=de&signal=likely_duplicate&dismissed_by=owner&hide_unspoken=true",
    ),
    now,
  );
  assert.deepEqual(
    chips.map((chip) => chip.words),
    [
      "From LinkedIn",
      "Needs German",
      "Possible duplicate",
      "Only languages I speak",
    ],
  );
  // One agent is a filter; you, AI and a source are groups of the page.
  assert.deepEqual(
    model.chipsOf(view("section=dismissed&dismissed_by=agent:Claude Code")),
    [{ key: "dismissed_by", words: "By Claude Code" }],
  );
  assert.deepEqual(model.chipsOf(view("q=night shift&location=Bonn")), [
    { key: "q", words: "\u201cnight shift\u201d" },
    { key: "location", words: "Bonn" },
  ]);
  const since = model.foundChoices(now)[0];
  assert.equal(since.label, "In the last 7 days");
  assert.equal(
    model.chipsOf(view(`created_since=${since.value}`), now)[0].words,
    "Last 7 days",
  );
  assert.equal(model.foundSince("2026-10-03", now), "Since 3 October");
});

test("a typed company is the one it can only mean", () => {
  const known = ["Kiln Data", "Lumen & Lark", "Lumen Bakery"];
  assert.equal(choices.companyOf(" kiln data ", known), "Kiln Data");
  assert.equal(choices.companyOf("lark", known), "Lumen & Lark");
  assert.equal(choices.companyOf("lumen", known), null);
  assert.equal(choices.companyOf("Nobody", known), null);
  assert.equal(choices.companyOf("  ", known), "");
});

test("job sources keep brand names and show unfamiliar IDs as words", () => {
  assert.equal(model.sourceLabel({ source: "zip_recruiter" }), "ZipRecruiter");
  assert.equal(model.sourceLabel({ source: "dvinci" }), "d.vinci");
  assert.equal(model.sourceLabel({ source: "greenhouse" }), "Greenhouse");
  assert.equal(
    model.sourceLabel({ source: "", metadata: { ats: "city_job_board" } }),
    "City job board",
  );
});

test("an ad's age names its date and the person's own day, never an hour", () => {
  const { adDates, adDateText } = summary;
  const zone = process.env.TZ;
  const found = "2026-12-20T12:00:00+00:00";
  const midnight = "2026-12-21T23:30:00Z"; // 00:30 in Berlin, 18:30 in New York
  const table = [
    ["Europe/Berlin", midnight, "posted", "2026-12-22", "Posted today"],
    ["Europe/Berlin", midnight, "posted", "2026-12-21", "Posted yesterday"],
    ["America/New_York", midnight, "posted", "2026-12-21", "Posted today"],
    [
      "Europe/Berlin",
      midnight,
      "posted",
      "2026-12-21T23:10:00Z",
      "Posted today",
    ],
    [
      "America/New_York",
      midnight,
      "posted",
      "2026-12-21T04:30:00Z",
      "Posted yesterday",
    ],
    [
      "Europe/Berlin",
      "2026-10-25T23:15:00Z",
      "posted",
      "2026-10-23",
      "Posted 3 days ago",
    ],
    [
      "America/New_York",
      "2026-11-02T05:15:00Z",
      "posted",
      "2026-10-31",
      "Posted 2 days ago",
    ],
    [
      "Europe/Berlin",
      midnight,
      "posted",
      "2025-11-30",
      "Posted on 30 November 2025",
    ],
    [
      "Europe/Berlin",
      midnight,
      "first_look",
      found,
      "Online since 20 December or earlier",
    ],
    ["Europe/Berlin", midnight, "new_since", found, "New since 20 December"],
    [
      "America/New_York",
      midnight,
      "found",
      found,
      "Found on 20 December. No date given",
    ],
    [
      "America/New_York",
      midnight,
      "found",
      midnight,
      "Found on 21 December. No date given",
    ],
    [
      "Europe/Berlin",
      midnight,
      "found",
      "2026-11-10T12:00:00Z",
      "Found on 10 November. No date given",
    ],
    // A site named a day after chai had found the ad.
    ["Europe/Berlin", midnight, "found", found, "Found on 20 December", false],
  ];
  try {
    for (const [tz, now, kind, at, said, undated = true] of table) {
      process.env.TZ = tz;
      const [age] = adDates({ ad_age: { kind, at, found_at: found, undated } });
      assert.equal(adDateText(age, new Date(now)), said, `${tz} ${at}`);
    }
  } finally {
    if (zone === undefined) delete process.env.TZ;
    else process.env.TZ = zone;
  }
  const [age, seen] = adDates({
    ad_age: {
      kind: "posted",
      at: "2026-12-18",
      renewed_at: "2026-12-20",
      found_at: found,
    },
  });
  assert.equal(
    adDateText(age, new Date(found)),
    "Posted 2 days ago. Date renewed on 20 December",
  );
  assert.equal(adDateText(seen, new Date(found)), "Found today");
});

test("a check without an opinion stands apart from waiting and from Maybe", () => {
  const ad = job({ ad_age: { kind: "found", at: "2026-12-10" } });
  const failed = {
    ...ad,
    group: { ...ad.group, why: "failed", refusal: "validation" },
  };
  assert.equal(
    summary.ageOf(failed).words,
    summary.ageOf(ad).words + ". No opinion",
  );
  assert.notEqual(model.stateOf(failed), model.stateOf(ad));
  assert.equal(history.eventTitle({ kind: "job_check_refused" }), "No opinion");
});

test("after a decision the next job is shown, or the previous one at the end", () => {
  assert.equal(model.neighbor(["a", "b", "c"], "a"), "b");
  assert.equal(model.neighbor(["a", "b", "c"], "c"), "b");
  assert.equal(model.neighbor(["a"], "a"), "");
  assert.equal(model.neighbor(["a", "b"], "x"), "a");
  assert.equal(model.leaves(view(), "dismissed"), true);
  assert.equal(model.leaves(view(), "new"), false);
  assert.equal(model.leaves(view("section=dismissed"), "new"), true);
  assert.equal(model.leaves(view("section=all"), "dismissed"), false);
  // Kept, a job leaves only Hidden.
  assert.equal(model.leaves(grouped("verdict=hidden"), "keep"), true);
  assert.equal(model.leaves(grouped("verdict=all"), "keep"), false);
  assert.equal(model.leaves(view("section=all"), "keep"), false);
});

test("the new jobs open on Worth a look once one has a verdict, and an address keeps its group", () => {
  const written = (read) =>
    Object.fromEntries(
      Object.entries(model.viewQuery(read)).filter(([, value]) => value),
    );
  const relevant = grouped();
  assert.equal(relevant.group, "relevant");
  assert.deepEqual(written(relevant), {});
  for (const group of ["unchecked", "hidden", "unlisted", "all"]) {
    const read = grouped(`verdict=${group}&q=pflege`);
    assert.equal(read.group, group);
    assert.deepEqual(written(read), { verdict: group, q: "pflege" });
  }
  assert.equal(grouped("verdict=nonsense").group, "relevant");
  assert.equal(grouped("section=all&verdict=hidden").group, "");
  // Without a verdict New is one list, whatever the address asks for.
  assert.equal(view("verdict=hidden").group, "");
});

test("the new jobs have two orders, and an address with an old one opens the first", () => {
  const written = (read) => model.viewQuery(read).sort;
  assert.equal(grouped("sort=found").sort, "found");
  assert.equal(written(grouped("sort=found")), "found");
  assert.equal(written(grouped("sort=best")), undefined);
  for (const old of ["oldest", "newest", "company", "title", "verdict"]) {
    assert.equal(grouped(`sort=${old}`).sort, "best");
    assert.equal(written(grouped(`sort=${old}`)), undefined);
  }
  for (const [section, sort] of [
    ["all", "found"],
    ["dismissed", "dismissed"],
  ]) {
    assert.equal(view(`section=${section}&sort=best`).sort, sort);
    assert.equal(written(view(`section=${section}&sort=found`)), undefined);
  }
  const labels = (read) => model.sortsOf(read)?.map(({ label }) => label);
  // Without a verdict nothing says what fits best.
  for (const read of [view(), grouped("verdict=unchecked")])
    assert.deepEqual(labels(read), ["Your titles", "Date found"]);
  for (const address of ["", "verdict=unlisted", "verdict=all"])
    assert.deepEqual(labels(grouped(address)), ["Best match", "Date found"]);
  for (const read of [grouped("verdict=hidden"), view("section=all")])
    assert.equal(labels(read), undefined);
});

test("the list request names the group, and no group while the new jobs are one list", () => {
  const request = (read) => {
    const { triage, verdict, sort, q } = model.listQuery(read, 200);
    return { triage, verdict, sort, q };
  };
  assert.deepEqual(request(view()), {
    triage: "new",
    verdict: undefined,
    sort: "best",
    q: undefined,
  });
  assert.deepEqual(request(grouped("q=nurse")), {
    triage: "new",
    verdict: "relevant",
    sort: "best",
    q: "nurse",
  });
  assert.equal(request(grouped("verdict=hidden")).verdict, "hidden");
  assert.equal(request(grouped("verdict=all")).verdict, undefined);
});

test("the paper counts only listed fresh ads as waiting", () => {
  const counts = {
    unchecked: 5,
    unchecked_failed: 1,
    unchecked_old: 2,
    unchecked_unlisted_fresh: 1,
  };
  const older = "2 ads over 14\u00a0days old stay unchecked.";
  assert.equal(
    summary.uncheckedLine(counts),
    `1 ad is waiting for a first check. ${older}`,
  );
  assert.equal(summary.uncheckedLine({ ...counts, unchecked: 4 }), older);
  assert.equal(
    summary.uncheckedLine({ ...counts, unchecked: 2, unchecked_old: 0 }),
    "",
  );
});

test("the counts of the groups follow a decision before the server's do", () => {
  const counts = {
    new: 10,
    close: 2,
    verdicts: {
      relevant: 3,
      hidden: 4,
      unchecked: 3,
      unchecked_old: 1,
      unchecked_unlisted_fresh: 1,
      unlisted: 1,
      hidden_outdated: 2,
    },
  };
  assert.equal(model.groupCounts(counts).all, 10);
  const old = job({
    signals: signals({ no_longer_listed: true }),
    verdict: verdict("no_fit", { outdated: true }),
  });
  assert.equal(model.isHidden(old), true);
  assert.equal(model.isHidden(job({ verdict: kept })), false);
  assert.equal(model.isHidden(job({ ...old, triage: "dismissed" })), false);
  // Kept, it moves to Worth a look; put aside, it leaves the new jobs.
  assert.deepEqual(model.groupCounts(counts, [{ job: old, action: "keep" }]), {
    relevant: 4,
    hidden: 3,
    unchecked: 3,
    unchecked_old: 1,
    unchecked_unlisted_fresh: 1,
    unlisted: 1,
    hidden_outdated: 1,
    close: 2,
    all: 10,
  });
  assert.equal(
    model.groupCounts(counts, [{ job: old, action: "dismissed" }]).unlisted,
    0,
  );
  const gone = signals({ no_longer_listed: true });
  const failed = {
    ...job({ signals: gone }),
    group: { name: "unchecked", why: "failed" },
  };
  const after = model.groupCounts(
    { ...counts, verdicts: { ...counts.verdicts, unchecked_failed: 1 } },
    [{ job: failed, action: "dismissed" }],
  );
  assert.equal(after.unchecked_failed, 0);
  assert.equal(after.unchecked_unlisted_fresh, 1);
  const left = [
    { job: job({ verdict: kept }), action: "dismissed" },
    {
      job: { ...job(), group: { name: "unchecked", why: "old" } },
      action: "shortlisted",
    },
    { job: job({ signals: gone }), action: "forget" },
  ];
  assert.deepEqual(model.groupCounts(counts, left), {
    relevant: 2,
    hidden: 4,
    unchecked: 1,
    unchecked_old: 0,
    unchecked_unlisted_fresh: 0,
    unlisted: 0,
    hidden_outdated: 2,
    close: 2,
    all: 7,
  });
});

test("an empty group names the others, and Hidden what was checked before a change", () => {
  const counts = { relevant: 0, unchecked: 5, hidden: 2, unlisted: 1 };
  assert.equal(
    model.othersLine(counts, ["unchecked", "hidden"]),
    "Other new jobs that match: 5 not checked, 2 hidden. Of these, 1 is no longer listed.",
  );
  assert.equal(
    model.othersLine({ ...counts, unlisted: 0 }, ["hidden"]),
    "Other new jobs that match: 2 hidden.",
  );
  // One job is named once.
  assert.equal(
    model.othersLine({ unchecked: 1, unlisted: 1 }, ["unchecked"]),
    "Other new jobs that match: 1 not checked. Of these, 1 is no longer listed.",
  );
  assert.equal(
    model.outdatedLine(1),
    "1 was checked before the ad, your search, your profile or chai changed",
  );
  assert.equal(
    model.outdatedLine(3),
    "3 were checked before the ad, your search, your profile or chai changed",
  );
});

test("the list says how many answers are from before a change, and when that ends", async () => {
  const { againLine } = await import("../src/screens/jobs/again.ts");
  const noon = new Date(2026, 11, 22, 12);
  const at = (hours) =>
    new Date(noon.getTime() + hours * 3_600_000).toISOString();
  const checks = (again, more) => ({
    again: {
      jobs: 150,
      now: 150,
      next_at: null,
      settling: false,
      ...again,
    },
    enabled: true,
    harness: "claude",
    plan: null,
    resume_at: null,
    state: "judging",
    ...more,
  });
  const says = (again, more) => {
    const line = againLine(checks(again, more), noon);
    return [line.says, line.hold?.act];
  };
  const before = "150 jobs have an answer from before a change.";
  assert.deepEqual(says(), [
    `${before} Claude checks them again, those worth a look first.`,
    undefined,
  ]);
  assert.equal(
    says({ jobs: 1, now: 1 }, { harness: "codex" })[0],
    "1 job has an answer from before a change. Codex checks it again.",
  );
  for (const [again, line] of [
    [
      { now: 0, next_at: at(0.1), settling: true },
      "Claude waits at least until 12:06, in case you change more.",
    ],
    [
      { now: 90, next_at: at(21) },
      "Claude can check 90 of them again now, the other 60 not before tomorrow at 09:00.",
    ],
    [
      { now: 149, next_at: at(2) },
      "Claude can check 149 of them again now, the other one not before 14:00.",
    ],
    [
      { now: 0, next_at: at(2) },
      "Claude does not check them again before 14:00.",
    ],
    [{ now: 0 }, "No check runs now."],
  ])
    assert.equal(says(again)[0], `${before} ${line}`);
  assert.deepEqual(says({}, { enabled: false, state: "off" }), [
    `${before} Claude is off for new jobs.`,
    "Turn it on",
  ]);
  assert.deepEqual(says({}, { state: "pending_login" }), [
    `${before} Claude does not check new jobs now. It is signed out.`,
    "See how to sign in",
  ]);
});

test("a job that left the list elsewhere keeps its place for the next key", () => {
  const order = ["a", "b", "c", "d"];
  assert.deepEqual(model.around(["a", "c", "d"], order, "b"), order);
  assert.deepEqual(model.around(["a", "d"], order, "b"), ["a", "b", "d"]);
  // The rows moved before it left: its last place counts, not its first.
  assert.deepEqual(model.around(["a", "c"], ["b", "a", "c"], "b"), [
    "b",
    "a",
    "c",
  ]);
  assert.deepEqual(model.around(["a", "b"], order, "d"), ["a", "b", "d"]);
  // In the list, or never in it: the list as it is.
  assert.deepEqual(model.around(["a", "c"], order, "c"), ["a", "c"]);
  assert.deepEqual(model.around(["a", "c"], order, "x"), ["a", "c"]);
});

test("a decision holds only while the job stands where it was seen", () => {
  const hidden = job({ verdict: verdict("no_fit") });
  assert.equal(model.unmoved(hidden, job({ ...hidden, version: 2 })), true);
  assert.equal(model.unmoved(hidden, undefined), false);
  assert.equal(model.unmoved(hidden, job({ verdict: kept })), false);
  assert.equal(model.unmoved(hidden, job({ verdict: verdict("fits") })), false);
  assert.equal(
    model.unmoved(hidden, job({ ...hidden, triage: "dismissed" })),
    false,
  );
  // In the same group, but no longer what the person decided on.
  const maybe = job({ verdict: verdict("maybe") });
  assert.equal(model.unmoved(maybe, job({ verdict: verdict("fits") })), false);
  // An ad nobody checked went off its list. A verdict stands whether it did or not.
  const gone = { signals: signals({ no_longer_listed: true }) };
  assert.equal(model.unmoved(job(), job(gone)), false);
  assert.equal(model.unmoved(job(gone), job(gone)), true);
  assert.equal(model.unmoved(maybe, job({ ...maybe, ...gone })), true);
  // Outside New a verdict changes nothing about what a decision does.
  const dismissed = job({ triage: "dismissed" });
  assert.equal(
    model.unmoved(dismissed, job({ ...dismissed, verdict: kept })),
    true,
  );
});

test("a changed verdict, listing, Keep or stage is a change of the job", () => {
  const seen = model.stateOf(job({ verdict: verdict("no_fit") }));
  assert.equal(seen, model.stateOf(job({ verdict: verdict("no_fit") })));
  for (const fields of [
    { version: 2, verdict: verdict("no_fit") },
    {
      signals: signals({ no_longer_listed: true }),
      verdict: verdict("no_fit"),
    },
    { verdict: kept },
    { verdict: verdict("no_fit", { outdated: true }) },
    { verdict: verdict("no_fit", { judged_at: "2026-11-13T09:30:00Z" }) },
    { triage: "shortlisted", verdict: verdict("no_fit") },
  ])
    assert.notEqual(seen, model.stateOf(job(fields)));
  // A day later the same ad can be too old for a check.
  const old = { ...job(), group: { ...job().group, why: "old" } };
  assert.notEqual(model.stateOf(job()), model.stateOf(old));
});

test("a row carries one signal, most telling first", () => {
  assert.equal(model.rowSignal(job()), null);
  assert.equal(model.rowSignal(job({ complete: false })), "incomplete");
  assert.equal(
    model.rowSignal(
      job({
        complete: false,
        signals: signals({ duplicate: { job_id: "x" } }),
      }),
    ),
    "duplicate",
  );
  assert.equal(
    model.rowSignal(job({ signals: signals({ no_longer_listed: true }) })),
    "unlisted",
  );
});

test("salary, work style and who dismissed read in words", () => {
  assert.equal(
    model.salaryText({
      min_amount: 115000,
      max_amount: 135000,
      currency: "CHF",
      interval: "yearly",
    }),
    "CHF 115–135k a year",
  );
  assert.equal(
    model.salaryText({ min_amount: 9500, max_amount: 78333 }),
    "9,500–78.3k",
  );
  assert.equal(model.salaryText("Competitive"), "Competitive");
  assert.equal(model.salaryText({}), "");
  assert.equal(stated.jobTypeText("fulltime"), "Full time");
  assert.equal(summary.actorPhrase("owner"), "by you");
  assert.equal(summary.actorPhrase("agent:Claude laptop"), "by Claude laptop");
  assert.equal(summary.actorPhrase("system"), "by a source");
  assert.equal(
    model.sourceLabel({ source: "", metadata: {} }),
    "Added one by one",
  );
  assert.equal(model.deadlineOf({ deadline: "2026-11-18" }), "2026-11-18");
  assert.equal(model.deadlinePassed("2026-11-13", now), false);
  assert.equal(model.deadlinePassed("2025-01-01", now), true);
});

test("a duplicate is explained without a score", () => {
  assert.equal(
    facts.reasonsLine({
      matched: ["company", "posting_text"],
      conflicts: ["location"],
    }),
    "Both have the same company and text, but a different place.",
  );
  assert.equal(
    facts.reasonsLine({ conflicts: ["posting_date", "ambiguous"] }),
    "They were posted months apart. One of them also looks like a third job.",
  );
  assert.equal(facts.reasonsLine(null), "");
});

test("history entries are named in words", () => {
  assert.equal(
    history.eventTitle({
      kind: "triage_changed",
      payload: { to: "dismissed" },
    }),
    "Put aside",
  );
  assert.equal(
    history.eventTitle({
      kind: "triage_changed",
      payload: { from: "dismissed", to: "new" },
    }),
    "Taken back",
  );
  assert.equal(history.eventTitle({ kind: "job_added" }), "Found");
  assert.equal(
    history.eventTitle({ kind: "job_judged", payload: { verdict: "no_fit" } }),
    "Checked: doesn't fit",
  );
  for (const payload of [{}, { verdict: "perfect" }])
    assert.equal(
      history.eventTitle({ kind: "job_judged", payload }),
      "Checked",
    );
  assert.equal(history.eventTitle({ kind: "verdict_kept" }), "Kept");
  for (const [kind, actor, line] of [
    ["verdict_kept", "owner", "Kept by you"],
    ["verdict_unkept", "owner", "Hidden again, by you"],
    ["job_refreshed", "system", "Its source changed the ad"],
    ["job_edited", "agent:", "Details corrected by an agent or script"],
    [
      "duplicate_cleared",
      "owner",
      "You kept it apart from a job that looks the same",
    ],
  ])
    assert.equal(history.eventLine({ kind }, actor), line);
});

test("the languages switch says what it does", () => {
  assert.equal(
    choices.unspokenLine({ count: 3, hidden: false }),
    "would hide 3",
  );
  assert.equal(choices.unspokenLine({ count: 3, hidden: true }), "hides 3");
  assert.equal(choices.unspokenLine(null), "");
});

test("an agent's words keep their accents and lose a stack of marks", () => {
  const plain =
    "Ca đêm ở cảng".normalize("NFD") + " \u05e9\u05c1\u05b8\u05bc\u05ab";
  assert.equal(model.capMarks(plain), plain);
  assert.equal(
    model.capMarks(`N${"\u0301".repeat(60)}ight`),
    `N${"\u0301".repeat(4)}ight`,
  );
});

const rowsOf = (...ids) => ids.map((id) => ({ id }));
const idsOf = (list) => list.map((row) => row.id);
const many = (name, count) =>
  Array.from({ length: count }, (_, index) => ({ id: `${name}${index}` }));
/** One read after another, as the page keeps them. */
const readOn = (reads, options) =>
  reads.reduce(
    ({ screen }, items) =>
      model.keepStill(screen, { items, total: items.length }, options),
    { screen: null },
  );

test("the page stays still: arrivals above the ads on it wait for Show", () => {
  const { screen, held } = readOn([
    rowsOf("a", "b"),
    rowsOf("n1", "n2", "a", "n3", "b", "z"),
  ]);
  assert.deepEqual(idsOf(screen.rows), ["a", "b", "z"]);
  assert.deepEqual(idsOf(held), ["n1", "n2", "n3"]);
  // The opened job (one just undone) takes its place at once.
  const undone = readOn([rowsOf("a"), rowsOf("n1", "u", "a")], {
    selected: "u",
  });
  assert.deepEqual(idsOf(undone.screen.rows), ["u", "a"]);
  assert.deepEqual(idsOf(undone.held), ["n1"]);
});

test("an ad that is no longer in the list keeps its place", () => {
  const first = readOn([rowsOf("a", "b", "c")]).screen;
  const read = { items: rowsOf("a", "c"), total: 2 };
  const { screen } = model.keepStill(first, read);
  assert.deepEqual(idsOf(screen.rows), ["a", "b", "c"]);
  // Nothing new gives the same screen, or the page would draw itself for ever.
  assert.equal(model.keepStill(screen, read).screen, screen);
  // All of them left: what came is not known to belong below.
  const other = readOn([rowsOf("a", "b"), rowsOf("n1")]);
  assert.deepEqual(idsOf(other.screen.rows), ["a", "b"]);
  assert.deepEqual(idsOf(other.held), ["n1"]);
  // With every ad decided on, there is nothing to hold still.
  const done = model.keepStill(
    first,
    { items: rowsOf("n1", "b"), total: 1 },
    { out: new Set(["a", "b", "c"]) },
  );
  assert.ok(idsOf(done.screen.rows).includes("n1"));
  assert.deepEqual(done.held, []);
});

test("a list that grows past a page cuts no ad that is shown", () => {
  for (const [before, more] of [
    [60, 80],
    [100, 1],
    [150, 70],
  ]) {
    const shown = many("a", before);
    const first = readOn([shown]).screen;
    const { screen } = model.keepStill(first, {
      items: [...many("n", more), ...shown],
      total: before + more,
    });
    assert.deepEqual(screen.rows, first.rows, `${before} and ${more} more`);
    assert.equal(screen.paged, before > 100);
  }
});

/** Whoever reads a long list to its end while `change` alters it on page 1. */
function readAll(list, change, turned = {}) {
  const read = (screen, page) => {
    const { limit } = model.listQuery({ ...view(""), page });
    return model.keepStill(
      screen,
      { items: list.slice(0, limit), total: list.length },
      { page },
    );
  };
  let now = read(null, 1);
  const met = [];
  for (let page = 1; ; page++) {
    now = read(now.screen, page);
    const rows = model.onPage(now.screen, page);
    if (!rows.length) return { met, ...now };
    met.push(...idsOf(rows));
    if (page === 1) {
      list = change(list);
      const { screen, held } = read(now.screen, 1);
      assert.deepEqual(idsOf(model.onPage(screen, 1)), met);
      turned.held = held.length;
    }
  }
}

test("a long list is read to its end without losing or repeating an ad", () => {
  // The last one is longer than what is read at once.
  for (const count of [101, 110, 144, 350, 1300]) {
    const list = many("a", count);
    const all = idsOf(list);
    const without = (...ids) => list.filter(({ id }) => !ids.includes(id));
    const changes = {
      "becomes a fit": () => [list[50], ...without("a50")],
      "becomes a fit from far below": () => [
        list[count - 1],
        ...without(all[count - 1]),
      ],
      "comes in": () => [{ id: "new" }, ...list],
      "leaves the group": () => without("a0"),
      "all at once": () => [{ id: "new" }, list[50], ...without("a0", "a50")],
      "is checked, one of many": () => list.slice(60),
    };
    for (const [what, change] of Object.entries(changes)) {
      const { met } = readAll(list, change);
      const said = `${count}: one ${what}`;
      assert.equal(new Set(met).size, met.length, said);
      assert.deepEqual(
        met.filter((id) => id !== "new").sort(),
        all.toSorted(),
        said,
      );
    }
  }
});

test("every job that came in is counted, however many", () => {
  const list = many("a", 110);
  const count = (change) => {
    const turned = {};
    readAll(list, change, turned);
    return turned.held;
  };
  assert.equal(
    count(() => list.slice(1)),
    0,
  );
  for (const came of [1, 99, 120, 443])
    assert.equal(
      count(() => [...many("new", came), ...list]),
      came,
    );
  // One that a verdict brought up was here before.
  assert.equal(
    count(() => [{ id: "new" }, list[109], ...list.slice(0, 109)]),
    1,
  );
});

test("another order is news only for an ad that went up", () => {
  const [a, b, c] = ["a", "b", "c"].map((id) =>
    withGroup({ id, triage: "new", signals: {} }),
  );
  const judged = (job, verdict) => withGroup({ ...job, verdict: { verdict } });
  const list = [a, b, c];
  assert.equal(model.reordered(list, list), false);
  assert.equal(model.reordered(list, [judged(c, "fits"), a, b]), true);
  assert.equal(model.reordered(list, [b, c, judged(a, "no_fit")]), false);
  // What came in or left moves no other one.
  assert.equal(model.reordered(list, [{ id: "new" }, a, c]), false);
});

test("an ad that left a list says where it is", () => {
  const job = (fields) => withGroup({ triage: "new", signals: {}, ...fields });
  const to = (address, item) => model.whereTo(grouped(address), item);
  const no = job({ verdict: { verdict: "no_fit" } });
  assert.equal(to("", null), "No longer here");
  assert.equal(to("verdict=unchecked", no), "Now in Hidden");
  assert.equal(to("verdict=hidden", no), "");
  assert.equal(to("verdict=all", no), "");
  assert.equal(to("", job({})), "Now in Not checked");
  assert.equal(to("", job({ triage: "shortlisted" })), "Circled");
  assert.equal(to("section=dismissed", job({})), "Taken back");
  assert.equal(to("section=all", job({ triage: "shortlisted" })), "");
  assert.equal(model.arrivals("new", 1), "1 new job came in");
  assert.equal(model.arrivals("new", 443), "443 new jobs came in");
  assert.equal(model.arrivals("new", 1000), "1,000 or more new jobs came in");
  assert.equal(model.arrivals("dismissed", 2), "2 more jobs were put aside");
});

test("the line beside the name says the day, or how much the page holds", () => {
  const line = (view, counts) =>
    model.mastLine(view, { grouped: true, ...counts }, now);
  assert.equal(line(grouped(), {}), "Friday 13 November");
  assert.deepEqual(line(grouped(), { fresh: 8 }), [
    "Friday 13 November.",
    "8 new since yesterday.",
  ]);
  assert.equal(
    line(grouped("q=python"), { total: 2, all: 44 }),
    "2 of 44 new jobs",
  );
  assert.equal(line(grouped(), { total: 2000, all: 2000 }), "2,000 new jobs");
  assert.equal(
    line(view("section=dismissed"), { total: 31, all: 31 }),
    "31 put aside. Nothing here is deleted.",
  );
  assert.equal(
    line(view("section=all&q=nurse"), { total: 3, all: 84 }),
    "3 of 84 jobs, last found first",
  );
  // One list: the job titles order it once there is an ad like them.
  const one = (address, close) =>
    line(view(address), { grouped: false, total: 857, close });
  assert.equal(one("", 38), "857 jobs, your job titles first");
  for (const close of [undefined, null, 0])
    assert.equal(one("", close), "857 jobs, last found first");
  assert.equal(one("sort=found", 38), "857 jobs, last found first");
});

test("the line above unchecked ads says how many have a title like the person's", () => {
  const { says, act } = model.titlesLine(38, 1857);
  assert.equal(says, "38 of 1,857 have a title like yours. They stand first.");
  assert.equal(act, "Change your job titles");
  const said = (close, total) => model.titlesLine(close, total).says;
  assert.equal(
    said(1, 857),
    "1 of 857 has a title like yours. It stands first.",
  );
  assert.equal(
    said(0, 857),
    "None of these has a title like yours. The last found stand first.",
  );
  // A decided job can still be in one of the two numbers.
  for (const close of [12, 13])
    assert.equal(
      said(close, 12),
      "All of these have a title like yours. The last found stand first.",
    );
  assert.deepEqual(model.titlesLine(null, 857), {
    says: "Name your job titles, and ads like them stand first.",
    act: "Name them",
  });
});

test("the next check is said by its time, and by its day when it is not today", () => {
  const at = (day) => new Date(2026, 10, day, 21, 8).toISOString();
  assert.equal(model.nextCheck(at(13), now), "at 21:08");
  assert.equal(model.nextCheck(at(14), now), "tomorrow at 21:08");
  assert.equal(model.nextCheck(at(16), now), "on 16 November at 21:08");
});

test("an ad notes when it closes, its one signal, that it was kept or is too old", () => {
  const notes = (fields) => model.adNotes(job(fields), true, now);
  assert.deepEqual(notes({ metadata: {} }), []);
  assert.deepEqual(notes({ metadata: { deadline: "2026-11-18" } }), [
    "Closes 18 November",
  ]);
  assert.deepEqual(notes({ metadata: { deadline: "2026-11-12" } }), []);
  assert.deepEqual(
    notes({
      metadata: { deadline: "2026-11-18" },
      signals: signals({ no_longer_listed: true }),
    }),
    ["No longer listed"],
  );
  assert.deepEqual(
    notes({ metadata: {}, verdict: { kept_at: "2026-11-13T08:00:00Z" } }),
    ["Kept by you"],
  );
  const old = {
    ...job(),
    group: { name: "unchecked", why: "old", kept_at: null },
  };
  assert.deepEqual(model.adNotes(old, true, now), [
    "Older than 14 days, not checked by itself",
  ]);
  // Nothing is checked before the first verdict, whatever its age.
  assert.deepEqual(model.adNotes(old, false, now), []);
});

test("an ad is marked by what the person has, and never by what nobody knows", () => {
  const row = (quote, person, more) => ({
    quote,
    person,
    found: true,
    line: "",
    note: "",
    ...more,
  });
  const marks = (rows, rules_out = [], outdated = false) =>
    marksOf({ rows, rules_out, outdated }).map(({ quote, kind, note }) => [
      quote,
      kind,
      note,
    ]);
  assert.deepEqual(
    marks([
      row("Python", "yes", { line: "Python, 4 years" }),
      row("Go", "partly", { note: "One project" }),
      row("Rust", "no"),
      row("C1", "unknown"),
      row("", "no", { found: false }),
    ]),
    [
      ["Go", "partly", "You have a part of it"],
      ["Rust", "no", "You do not have it"],
      ["C1", "unknown", "Not known"],
      ["Python", "yes", "You have it"],
    ],
  );
  const java = row("Java", "no");
  const rule = { line: "No Java", quote: "Java" };
  const broken = ["Java", "no", "Against what you look for"];
  assert.deepEqual(marks([java], [rule]), [broken, broken]);
  assert.deepEqual(marks([java], [], true), [["Java", "unknown", "Not known"]]);
  assert.deepEqual(marks([row("SQL", "yes")], [], true), [
    ["SQL", "unknown", "Not known"],
  ]);
});

test("the note beside an ad says who checked it, when, and if that still holds", () => {
  const at = (hours) =>
    new Date(now.getTime() - hours * 3_600_000).toISOString();
  const line = (fields) =>
    facts.checkedLine(
      verdict("fits", { judged_by: "agent:Claude Code", ...fields }),
      now,
    );
  assert.equal(
    line({ judged_at: at(0) }),
    "Checked by Claude Code, just now. You decide.",
  );
  assert.equal(
    line({ judged_at: at(2), judged_by: "" }),
    "Checked by AI, 2 hours ago. You decide.",
  );
  assert.equal(
    line({ judged_at: "2026-11-05T09:00:00Z", outdated: true }),
    "Checked by Claude Code on 5 November, before the ad, your search, your profile or chai changed.",
  );
});

test("the line under a name says whether the source still has the ad", () => {
  const line = (fields) => facts.listedLine(job(fields), now);
  const seen = (last_seen_at) => ({
    postings: [
      { source_id: "s", last_seen_at },
      // Added by hand: no source watches it.
      { source_id: null, last_seen_at: "2026-11-13T09:00:00Z" },
    ],
  });
  assert.equal(line(seen("2026-11-13T08:00:00Z")), "Still listed today");
  assert.equal(line(seen("2026-11-08T08:00:00Z")), "Last seen 5 days ago");
  assert.equal(line({ postings: [] }), "");
  assert.equal(
    line({
      signals: signals({
        no_longer_listed: true,
        unlisted_at: "2026-11-12T08:00:00Z",
      }),
    }),
    "No longer listed since yesterday",
  );
});

test("what someone looks for reads as sentences, however it was written", () => {
  assert.equal(
    model.inSentences([
      "Backend work, mid to senior",
      " Remote in Europe. ",
      "",
      "Who says “no nights”?",
      "A team that talks to its customers",
    ]),
    "Backend work, mid to senior. Remote in Europe. Who says “no nights”? A team that talks to its customers.",
  );
  assert.equal(model.inSentences([]), "");
});

test("the facts of a job are what its source states", () => {
  const said = (fields) =>
    Object.fromEntries(
      stated
        .factsOf(
          job({ location: "Bonn (hybrid)", metadata: {}, ...fields }),
          now,
        )
        .map(({ label, value }) => [label, value]),
    );
  assert.equal(
    said({ signals: signals({ evidence: [{ fact: "salary" }] }) }).Pay,
    "Not given",
  );
  assert.deepEqual(said({ signals: signals({ languages: [] }) }), {
    Pay: "Not given",
    Closes: "Not given",
    "Work place": "Bonn (hybrid)",
  });
  assert.deepEqual(
    said({
      job_type: "parttime",
      metadata: { application_deadline: "2026-11-12" },
      signals: signals({
        languages: ["de"],
        required: [["de"], ["fr", "en"]],
      }),
    }),
    {
      Pay: "Not given",
      Closes: "The date passed on 12 November",
      "Work place": "Bonn (hybrid)",
      "Job type": "Part time",
      Languages: "The ad is in German",
    },
  );
  const openTo = (location, eligible_countries) =>
    said({ location, metadata: { eligible_countries } })["Open to"];
  const field = "(a field of the site, can be a default)";
  assert.equal(openTo("Remote", ["AT", "DE"]), `AT and DE ${field}`);
  assert.equal(
    openTo(
      "Remote",
      Array.from({ length: 36 }, (_, index) => `C${index}`),
    ),
    `C0, C1, C2, C3 and 32 more ${field}`,
  );
  assert.equal(openTo("Berlin · No remote"), undefined);
  assert.equal(openTo("Remote, CET"), undefined);
  assert.equal(
    said({
      signals: signals({ evidence: [{ fact: "work_mode", value: "remote" }] }),
    })["Open to"],
    "Not given",
  );
  assert.equal(
    said({ signals: signals({ languages: ["de", "en"] }) }).Languages,
    "The ad is in German and English",
  );
});

test("the list and the open job keep each pay bound from the site", () => {
  for (const [amount, words] of [
    [{ min_amount: 60000 }, "from"],
    [{ max_amount: 60000 }, "up to"],
  ]) {
    const row = job({
      site_salary: { ...amount, currency: "EUR", interval: "yearly" },
    });
    assert.equal(model.payOf(row), `${words} EUR 60k a year`);
    assert.equal(
      stated.factsOf(row, now).find(({ label }) => label === "Pay").value,
      `${words} EUR 60,000 a year`,
    );
  }
});

test("the check says what the site does not state, and nothing it did not read", () => {
  const nothing = { value: "not_said", quote: "" };
  const unpaid = { from: null, to: null, per: null, currency: null, quote: "" };
  const said = (ad, fields) => {
    const checked = {
      home_office: nothing,
      contract: nothing,
      agency: nothing,
      pay: unpaid,
      languages: [],
      ...ad,
    };
    const verdict = { ad: checked, pay: ad.pay };
    return Object.fromEntries(
      stated
        .factsOf(job({ location: "Bonn", metadata: {}, verdict, ...fields }))
        .map(({ label, value }) => [label, value]),
    );
  };
  assert.deepEqual(said({}), {
    Pay: "Not given",
    Closes: "Not given",
    "Work place": "Bonn",
    Languages: "The ad is in English",
  });
  const pay = {
    from: 16.5,
    to: null,
    per: "hour",
    currency: "EUR",
    quote: "16,50 €/Std.",
  };
  const read = {
    home_office: { value: "some_days", quote: "zwei Tage zu Hause" },
    contract: { value: "fixed_term", quote: "" },
    pay,
    languages: [
      {
        language: "German",
        need: "required",
        level: "B2",
        quote: "Deutsch B2",
      },
      { language: "French", need: "welcome", level: null, quote: "" },
    ],
  };
  assert.deepEqual(said(read), {
    Pay: "from EUR 16.5 an hour (says the ad)",
    Closes: "Not given",
    "Work place": "Bonn, some days from home (says the ad)",
    "Job type": "Fixed term (says the check)",
    Languages:
      "German B2 required (says the ad) and French welcome (says the check). The ad is in English",
  });
  const { Pay, ...rest } = said(read, {
    location: "Bonn",
    signals: signals({ evidence: [{ fact: "work_mode", value: "onsite" }] }),
    job_type: "parttime",
    site_salary: { min_amount: 3000, currency: "EUR" },
  });
  assert.equal(Pay, "from EUR 3,000");
  assert.equal(rest["Work place"], "On site, Bonn");
  assert.equal(
    said(read, {
      location: "Berlin · No remote",
      metadata: { is_remote: true, workplace_type: "remote" },
    })["Work place"],
    "Berlin · No remote, some days from home (says the ad)",
  );
  assert.equal(rest["Job type"], "Part time, Fixed term (says the check)");
  assert.equal(
    said(read, { job_type: "full_or_part_time" })["Job type"],
    "Full or part time, Fixed term (says the check)",
  );
  const site = {
    job_type: "fulltime",
    site_contract: "permanent",
    site_salary: {
      min_amount: 50000,
      max_amount: 60000,
      currency: "EUR",
      interval: "yearly",
    },
  };
  assert.equal(said(read, site)["Job type"], "Full time, Permanent");
  const withHours = {
    ...read,
    hours: { value: "part_time", quote: "30 Stunden" },
  };
  assert.equal(
    said(withHours)["Job type"],
    "Part time (says the ad), Fixed term (says the check)",
  );
  assert.equal(said(withHours, site)["Job type"], "Full time, Permanent");
  assert.equal(said(read, site).Pay, "EUR 50,000–60,000 a year");
  assert.equal(model.payOf({ ...site, verdict: { pay } }), "EUR 50–60k a year");
  const row = {
    metadata: {},
    verdict: { pay: { ...pay, from: null, to: 90000, per: "year" } },
  };
  assert.equal(model.payOf(row), "up to EUR 90k a year");
  row.verdict.pay.from = 78000;
  assert.equal(model.payOf(row), "EUR 78–90k a year");
});

test("an ad in two languages has no `lang`, one in a single language has it", () => {
  const langOf = (languages) =>
    summary.langOf({ signals: signals({ languages }) });
  assert.equal(langOf(["de"]), "de");
  assert.equal(langOf(["de", "en"]), undefined);
  assert.equal(langOf([]), undefined);
});

test("failing sources are named with what went wrong", () => {
  assert.equal(model.failedLine([]), "");
  assert.equal(
    model.failedLine([
      { name: "Data roles, Europe", reason: "blocked" },
      { name: "Example Ltd", reason: "no_response" },
    ]),
    "Data roles, Europe was blocked by the site. Example Ltd did not answer.",
  );
});

test("what goes with a forgotten job is counted, and nothing is said of nothing", async () => {
  const { belongings } = await import("../src/screens/jobs/belongings.ts");
  const has = (application_count, document_count, note_count) =>
    belongings({ application_count, document_count, note_count });
  assert.equal(has(1, 2, 3), "Its application, 2 papers and 3 notes");
  assert.equal(has(2, 0, 1), "Its 2 applications and 1 note");
  assert.equal(has(0, 0, 0), false);
});

test("the page of a job says what becomes of the check the person asked for", async () => {
  const { askedLine, refusedLine } =
    await import("../src/screens/jobs/check.ts");
  const now = new Date(2026, 11, 22, 12);
  const six = new Date(2026, 11, 22, 18).toISOString();
  const checks = (state, more) => ({
    asked: [],
    enabled: false,
    harness: "claude",
    resume_at: null,
    state,
    ...more,
  });
  const line = (asked, state, more) => {
    const own = { job_id: "own", state: asked };
    const { text, hold } = askedLine(
      checks(state, { asked: [own], ...more }),
      own,
      now,
    );
    return [text, hold?.act];
  };
  const then = "This ad is next then, unless that takes more than a day.";
  for (const state of ["starting", "judging", "retry_later"])
    assert.deepEqual(line("waiting", state), [
      "Claude reads this ad next.",
      undefined,
    ]);
  assert.equal(
    line("waiting", "judging", { harness: "codex" })[0],
    "Codex reads this ad next.",
  );
  assert.deepEqual(line("waiting", "pending_login"), [
    `Claude cannot read this ad yet. It is signed out. ${then}`,
    "See how to sign in",
  ]);
  assert.equal(
    line("waiting", "pending_quota", { resume_at: six })[0],
    `Claude has reached its limit. It tries again at 18:00. ${then}`,
  );
  const friday = new Date(2026, 11, 25, 9).toISOString();
  assert.equal(
    line("waiting", "pending_quota", { resume_at: friday })[0],
    "Claude has reached its limit. It tries again on Friday. That is more than a day away, so ask again then.",
  );
  // Of several only the first that waits is next.
  const after = (first, state, more) =>
    line("waiting", state, {
      asked: [
        { job_id: "failed", state: "failed" },
        { job_id: "first", state: first },
        { job_id: "own", state: "waiting" },
      ],
      ...more,
    })[0];
  assert.equal(after("running", "retry_later"), "Claude reads this ad next.");
  assert.equal(
    after("waiting", "judging"),
    "Claude reads this ad after another one you asked for.",
  );
  assert.equal(
    after("waiting", "pending_quota", { resume_at: six }),
    "Claude has reached its limit. It tries again at 18:00. This ad comes after another one then, unless that takes more than a day.",
  );
  assert.equal(
    line("waiting", "failed", { resume_at: six })[0],
    `Claude did not answer. It tries again at 18:00. ${then}`,
  );
  assert.equal(
    line("waiting", "helper_busy")[0],
    `Another chai is using Claude. ${then}`,
  );
  assert.equal(line("running", "retry_later")[0], "Claude is reading this ad.");
  assert.equal(
    line("failed", "off")[0],
    "The check gave no opinion. Nothing has changed here.",
  );

  const refused = (code, details, message = "") => {
    const error = Object.assign(new Error(message), { code, details });
    const { text, hold } = refusedLine(checks("off"), error, now);
    return [text, hold?.act];
  };
  assert.deepEqual(refused("pending_quota", { resume_at: six }), [
    "Claude has reached its limit. It tries again at 18:00.",
    undefined,
  ]);
  assert.deepEqual(refused("automation_paused", null), [
    "Claude cannot read this ad now. Chai is paused.",
    "See the sources",
  ]);
  assert.deepEqual(refused("job_kept", null, "The owner kept this job."), [
    "The owner kept this job.",
    undefined,
  ]);
});

test("a check by chai names the program that read this ad", () => {
  const line = (model, judged_by = "agent:chai") =>
    facts.checkedLine(verdict("fits", { judged_by, model }), now);
  assert.match(line("codex default"), /^Checked by Codex,/);
  assert.match(
    line("antigravity gemini-helium-medium"),
    /^Checked by Antigravity,/,
  );
  assert.match(line("claude sonnet"), /^Checked by Claude Code,/);
  assert.match(line("codex default", "agent:Reader"), /^Checked by Reader,/);
  assert.match(line(""), /^Checked by chai,/);
});

test("the list names the most frequent checker of the visible answers, first in a tie", () => {
  const codex = {
    verdict: { judged_by: "agent:chai", model: "codex default" },
  };
  const reader = {
    verdict: { judged_by: "agent:Reader", model: "codex default" },
  };
  assert.deepEqual(summary.checksOf([{}, { verdict: null }]), {
    by: "",
    mixed: false,
  });
  assert.deepEqual(summary.checksOf([{}, codex, reader]), {
    by: "Codex",
    mixed: true,
  });
  assert.deepEqual(summary.checksOf([codex, reader, reader]), {
    by: "Reader",
    mixed: true,
  });
  assert.deepEqual(summary.checksOf([reader, {}]), {
    by: "Reader",
    mixed: false,
  });
});

test("the travel rule marks the customer visits, and the company car as something to know", () => {
  const visits =
    "Vorführung unserer Greifer bei Kunden, an drei bis vier Tagen pro Woche";
  const car =
    "Wir bieten Fixum und Provision, Firmenwagen auch zur privaten Nutzung.";
  const travel =
    "No jobs with a lot of travel. A few days a quarter at a customer is my limit.";
  const marks = marksOf({
    against: travel,
    rules_out: [{ line: travel, quote: visits }],
    highlights: [car],
    quotes: [visits, visits, car],
    rows: [
      {
        quote: visits,
        found: true,
        person: "partly",
        line: "I helped commission two customer sites.",
      },
    ],
    outdated: false,
  });
  assert.deepEqual(
    marks.map(({ quote, note }) => [quote, note]),
    [
      [visits, "You have a part of it"],
      [visits, "Against what you look for"],
      [car, "Good to know"],
    ],
  );
});

test("a removed wish leaves the point and its mark neutral", () => {
  const quote = "Night shifts";
  const answer = {
    outdated: true,
    against: "",
    rules_out: [],
    rows: [{ quote, found: true, person: "no", line: "", note: "" }],
  };
  assert.equal(pointsOf(answer)[0].says, "Not known");
  assert.deepEqual(marksOf(answer), [
    { quote, kind: "unknown", note: "Not known" },
  ]);
});

test("job links retain a city and return page without changing old place searches", () => {
  const saved = view("circle=2867714,0&unclear=3");
  const query = model.listQuery(saved);
  assert.equal(query.city_id, 2867714);
  assert.equal(query.km, 0);
  assert.equal(query.unclear, true);
  assert.equal(model.viewQuery(saved).unclear, "3");
  assert.equal(model.viewQuery(saved).circle, "2867714,0");
  assert.equal(model.listQuery(view("location=Bonn")).location, "Bonn");
});
