import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of these modules; none of them uses React.
const model = await import("../src/screens/profile/display.ts");
const { KINDS } = await import("../src/screens/profile/model.ts");
const form = await import("../src/screens/profile/entry.ts");
const { questionsOf } = await import("../src/screens/profile/check.ts");
const { foundByAi, fromUnused, newAboutMe, notTwice, toStore } =
  await import("../src/screens/profile/found.ts");
const { fileGaps, fileRefused, readRefused } =
  await import("../src/screens/profile/importWords.ts");
const { carryOver } = await import("../src/screens/profile/leftOut.ts");
const { notReady } = await import("../src/screens/ai/programs.ts");

test("days read as a person says them", () => {
  const cases = [
    [{ kind: "period", start: "2021-03", current: true }, "March 2021 to now"],
    [
      { kind: "period", start: "2018-06", end: "2021-02" },
      "June 2018 to February 2021",
    ],
    [{ kind: "period", start: "2016", end: "2018" }, "2016 to 2018"],
    [{ kind: "period", start: "2016" }, "2016"],
    [{ kind: "single", start: "2025-11" }, "November 2025"],
    [{}, ""],
    [null, ""],
  ];
  for (const [dates, words] of cases)
    assert.equal(model.periodOf(dates), words);
});

test("every kind of entry has exactly one part of the CV", () => {
  const ids = model.PARTS.map((part) => part.id);
  assert.equal(new Set(ids).size, ids.length);
  for (const kind of Object.keys(KINDS))
    assert.ok(ids.includes(model.partOf(kind)), kind);
  assert.equal(model.partOf("course"), "education");
  assert.equal(model.partOf("language"), "languages");
  assert.equal(model.partOf("skill"), "skills");
  // A kind that a later version adds is not lost.
  assert.equal(model.partOf("volunteering"), "other");
});

test("beside a fact stands what is left to do, and hidden before all", () => {
  const fact = { verified: true, visibility: "visible" };
  const words = (change) => model.stateOf({ ...fact, ...change }).words;
  assert.equal(words({}), "Checked");
  assert.equal(words({ visibility: "ask" }), "Ask first");
  assert.equal(words({ verified: false, visibility: "ask" }), "Not checked");
  assert.equal(words({ verified: false, visibility: "hidden" }), "Hidden");
  // A line is approved, an entry verified.
  assert.equal(words({ approved: false }), "Not checked");
});

test("the time to check is a round number of minutes", () => {
  assert.equal(model.timeFor(1), "About a minute");
  assert.equal(model.timeFor(4), "About 2 minutes");
  assert.equal(model.timeFor(15), "About 5 minutes");
});

const stored = (patch = {}) => ({
  id: "job",
  version: 1,
  kind: "experience",
  title: "Backend engineer",
  organization: "Zahlwerk GmbH",
  narrative: "",
  skills: ["Python"],
  dates: { kind: "period", start: "2021-03", current: true },
  metadata: {},
  verified: true,
  visibility: "visible",
  ...patch,
});
const lineOf = (id, text, position, patch = {}) => ({
  id,
  version: 1,
  text,
  position,
  approved: true,
  always_include: false,
  visibility: "visible",
  ...patch,
});
const twoLines = () => [
  lineOf("a", "Built the first API.", 0),
  lineOf("b", "Wrote the guide.", 1),
];

test("changes are counted as a person sees them", () => {
  const draft = form.draftOf(stored(), twoLines());
  assert.equal(form.changesOf(draft), 0);
  const [a, b] = draft.now.lines;
  const now = (lines, about = {}) => ({
    ...draft,
    now: { about: { ...draft.now.about, ...about }, lines },
  });
  assert.equal(form.changesOf(now([a, b], { title: "Engineer" })), 1);
  assert.equal(form.changesOf(now([b, a])), 1);
  assert.equal(form.changesOf(now([a])), 1);
  // An empty new line is nothing yet, and an emptied one is taken out.
  assert.equal(form.changesOf(now([a, b, form.newLine()])), 0);
  assert.deepEqual(
    form.takenOut(now([a, { ...b, text: " " }])).map(({ key }) => key),
    ["b"],
  );
  assert.equal(form.changesOf(form.newDraft("project")), 0);
});

test("a change from another window goes below what was typed here", () => {
  const draft = form.draftOf(stored(), twoLines());
  const mine = {
    ...draft,
    now: {
      about: { ...draft.now.about, title: "Lead engineer" },
      lines: draft.now.lines,
    },
  };
  // Another field changed there: both hold, and nothing is asked.
  const place = form.draftOf(
    stored({ version: 2, metadata: { location: "Munich" } }),
    twoLines(),
  );
  const both = form.rebase(mine, place);
  assert.deepEqual(both.clashes, []);
  assert.equal(both.draft.now.about.title, "Lead engineer");
  assert.equal(both.draft.now.about.place, "Munich");
  assert.equal(both.draft.versions.job, 2);
  // The same field changed twice: mine stays, and both are shown.
  const same = form.rebase(
    mine,
    form.draftOf(stored({ version: 2, title: "Senior engineer" }), twoLines()),
  );
  assert.equal(same.draft.now.about.title, "Lead engineer");
  assert.deepEqual(same.clashes, [
    { what: "Name", mine: "Lead engineer", theirs: "Senior engineer" },
  ]);
});

test("a yes does not go to words that were written meanwhile", () => {
  const draft = form.draftOf(
    stored({ verified: false }),
    twoLines().map((line) => ({ ...line, approved: false })),
  );
  const [a, b] = draft.now.lines;
  const yes = {
    ...draft,
    now: {
      about: { ...draft.now.about, checked: true },
      lines: [{ ...a, checked: true }, b],
    },
  };
  /** The yes on top of an entry with these fields, and lines with this text. */
  const over = (fields, text = a.text, approved = false) =>
    form.rebase(
      yes,
      form.draftOf(stored({ verified: false, version: 2, ...fields }), [
        lineOf("a", text, 0, { approved }),
        lineOf("b", "Other words.", 1, { approved: false }),
      ]),
    );
  // Every word that a yes confirms is shown twice, and what was read stays.
  for (const [fields, what] of [
    [{ title: "Chief engineer" }, "Name"],
    [{ organization: "Example Labs" }, "Where"],
    [{ metadata: { location: "Munich" } }, "Place"],
    [{ metadata: { employment_kind: "internship" } }, "What it was"],
    [{ metadata: { job_level: "mid" } }, "Level"],
    [{ dates: { kind: "period", start: "2019-01", current: true } }, "Dates"],
    [{ narrative: "Led forty people." }, "In short"],
    [{ skills: ["Python", "Rust"] }, "Skills"],
  ]) {
    const { draft: next, clashes } = over(fields);
    assert.deepEqual(
      clashes.map((clash) => clash.what),
      [what],
    );
    assert.deepEqual(next.now.about, { ...draft.now.about, checked: true });
  }
  const line = over({}, "Built ten APIs.");
  assert.deepEqual(line.clashes, [
    {
      what: "What you did",
      mine: "Built the first API.",
      theirs: "Built ten APIs. Not checked.",
    },
  ]);
  assert.equal(line.draft.now.lines[0].text, "Built the first API.");
  // Nothing is asked about words without a yes, and of a yes given there.
  assert.equal(line.draft.now.lines[1].text, "Other words.");
  assert.deepEqual(
    over({ title: "Chief engineer", verified: true }, "Built ten APIs.", true)
      .clashes,
    [],
  );
});

test("lines added or taken out in another window are not lost", () => {
  const draft = form.draftOf(stored(), twoLines());
  const [a, b] = draft.now.lines;
  const now = (lines) => ({ ...draft, now: { ...draft.now, lines } });
  const texts = ({ draft }) => draft.now.lines.map(({ text }) => text);
  const more = [...twoLines(), lineOf("c", "Ran the workshop.", 2)];
  assert.deepEqual(texts(form.rebase(now([a]), form.draftOf(stored(), more))), [
    "Built the first API.",
    "Ran the workshop.",
  ]);
  // Taken out there and changed here: it stays, as a new line.
  const kept = form.rebase(
    now([a, { ...b, text: "Wrote the whole guide." }]),
    form.draftOf(stored(), twoLines().slice(0, 1)),
  );
  assert.deepEqual(texts(kept), [
    "Built the first API.",
    "Wrote the whole guide.",
  ]);
  assert.equal(kept.draft.now.lines[1].stored, false);
  assert.equal(kept.clashes[0].theirs, "It is taken out.");
  // Its answer was lost, but it is stored: it is not created twice.
  const typed = { ...form.newLine(), text: "Ran the workshop." };
  const again = form.rebase(now([a, b, typed]), form.draftOf(stored(), more))
    .draft.now.lines;
  assert.deepEqual(
    again.map(({ key }) => key),
    ["a", "b", "c"],
  );
});

test("a new order moves as few lines as it can", () => {
  const at = (...positions) =>
    form
      .placed(positions.map((position) => ({ position })))
      .map(({ position }) => position);
  assert.deepEqual(at(0, 1, 2), [0, 1, 2]);
  assert.deepEqual(at(5, 1, 9), [5, 6, 9]);
  assert.deepEqual(at(0, -1, -1), [0, 1, 2]);
});

test("the facts to check keep the order of the CV; put off ones are last", () => {
  const entry = stored({ verified: false });
  const [a, b] = twoLines();
  const lines = [
    { ...a, approved: false, text: "Führte ein Team." },
    { ...b, text: "Kubernetes" },
  ];
  const record = { entry, lines, checks: [entry, ...lines] };
  const all = questionsOf([record], ["job"]);
  assert.deepEqual(
    all.map(({ fact }) => fact.id),
    ["a", "b", "job"],
  );
  assert.equal(all[0].where, "Zahlwerk GmbH, March 2021 to now");
});

const answer = (entries, unused = {}) => ({
  language: "en",
  profile: { values: { name: "Deniz Kaya" }, lines: [1], marks: [] },
  entries,
  lines: { 1: "Deniz Kaya", 2: "Engineer", 3: "Python, SQL", 4: "Go" },
  unused,
});

test("what an AI found: a doubt takes the tick away, skills are one entry", () => {
  const found = foundByAi(
    answer(
      [
        {
          values: {
            kind: "experience",
            title: "Engineer",
            organization: "Zahlwerk",
          },
          lines: [2],
          marks: ["missing_lines"],
        },
        {
          values: { kind: "skill", title: "Code", skills: ["Python", "SQL"] },
          lines: [3],
          marks: [],
        },
        {
          values: { kind: "skill", title: "Go", skills: ["python", "Go"] },
          lines: [4],
          marks: [],
        },
      ],
      { 5: "Hobbies" },
    ),
    [],
  );
  const [job, skills] = found.entries;
  assert.equal(found.entries.length, 2);
  assert.equal(job.take, false);
  assert.deepEqual(job.asks, ["a line is missing from the copy you shared."]);
  assert.deepEqual(job.source, ["Engineer"]);
  assert.deepEqual(skills.skills, ["Python", "SQL", "Go"]);
  assert.deepEqual(skills.skillOptions, { Python: "", SQL: "", Go: "" });
  assert.deepEqual(found.unused, ["Hobbies"]);
  assert.deepEqual(fromUnused(["Hobbies"]).title, "Hobbies");
});

test("a list with just a title can be kept as text, even beside another list", () => {
  const title = {
    values: { kind: "skill", title: "Python" },
    lines: [3],
    marks: [],
  };
  const names = {
    values: { kind: "skill", title: "Go", skills: ["Go"] },
    lines: [4],
    marks: [],
  };
  for (const lists of [[], [names]]) {
    const found = foundByAi(answer([title, ...lists], { 3: "SQL" }), []);
    assert.deepEqual(found.unused, ["Python, SQL"]);
    assert.equal(found.entries.length, lists.length);
    assert.deepEqual(
      found.entries.flatMap((entry) => entry.skills),
      lists.length ? ["Go"] : [],
    );
    const kept = toStore(fromUnused(found.unused), 1);
    assert.equal(kept.title, "Python, SQL");
    assert.deepEqual(kept.skills, []);
  }
});

test("joined skills keep their own lines and a rejected skill never returns as a title", () => {
  const [list] = foundByAi(
    answer([
      {
        values: { kind: "skill", title: "Code", skills: ["SQL"] },
        lines: [3],
        marks: [],
      },
      {
        values: {
          kind: "skill",
          title: "Tools",
          skills: ["Golang"],
          skill_lines: { Golang: [4] },
        },
        lines: [4],
        marks: [],
      },
      {
        values: { kind: "skill", title: "Rejected" },
        lines: [3],
        marks: ["invalid_skills"],
      },
    ]),
    [],
  ).entries;
  assert.deepEqual(list.skillOptions, { SQL: "", Golang: "Go" });
  assert.deepEqual(toStore(list, 1).skills, ["SQL", "Golang"]);
  assert.equal(list.take, false);
});

test("a resumed import keeps a tick on a possible duplicate", () => {
  const entry = {
    ...stored(),
    asks: ["this may be in your profile already."],
    take: true,
  };
  const [resumed] = notTwice([entry], [stored()]);
  assert.equal(resumed, entry);
  assert.equal(resumed.take, true);
  assert.deepEqual(resumed.asks, ["this may be in your profile already."]);
});

test("nothing is brought in twice or written over", () => {
  const values = {
    kind: "experience",
    title: "backend engineer",
    organization: "Zahlwerk GmbH",
  };
  const [job] = foundByAi(answer([{ values, lines: [2], marks: [] }]), [
    stored(),
  ]).entries;
  assert.equal(job.take, false);
  assert.match(job.asks[0], /already/);
  assert.deepEqual(
    newAboutMe(
      { name: "D. Kaya", email: "deniz@example.org" },
      { name: "Deniz Kaya", email: "" },
    ),
    { values: { email: "deniz@example.org" }, kept: ["name"] },
  );
});

test("only ticked lines are stored; the ones above the limit stay as text", () => {
  const lines = Array.from({ length: 102 }, (_, at) => ({
    text: ` Line ${at} `,
    take: at > 0,
  }));
  const [found] = foundByAi(
    answer([
      {
        values: { kind: "project", title: " Tool ", location: "Munich" },
        lines: [2],
        marks: [],
      },
    ]),
    [],
  ).entries;
  const linked = toStore({ ...found, lines }, 7);
  assert.equal(linked.highlights.length, 101);
  assert.equal(linked.cv_sources.length, 101);
  assert.equal(linked.narrative, "");
  const body = toStore({ ...found, reading: false, lines }, 7);
  assert.equal(body.title, "Tool");
  assert.equal(body.highlights.length, 100);
  assert.equal(body.highlights[0], "Line 1");
  assert.equal(body.narrative, "Line 101");
  assert.deepEqual(body.metadata, { location: "Munich" });
  assert.equal(body.position, 7);
});

test("every refusal of the reader is said in its own words", () => {
  const said = (code, details) => readRefused({ code, details }, "codex");
  for (const code of [
    "interrupted",
    "timeout",
    "pending_quota",
    "codex_warning",
    "model_unavailable",
    "signed_out",
    "account_changed",
    "choice_changed",
    "not_installed",
    "update_required",
    "login_check_failed",
    "automation_paused",
    "already_reading",
    "unusable_answer",
    "unavailable",
  ]) {
    assert.notEqual(said(code).what, "Chai did not get an answer.", code);
    assert.ok(said(code).help, code);
  }
  // Only an effort that can be lower is a way to be faster.
  const late = (effort) =>
    readRefused({ code: "timeout" }, "codex", effort).help;
  assert.match(late("high"), /^A lower effort is faster\. /);
  for (const effort of ["low", null])
    assert.equal(late(effort), said("timeout").help);
  assert.equal(
    said("pending_quota", { reset: "3:45pm" }).help,
    "It works again at 3:45pm.",
  );
  assert.equal(said("something_new").what, "Chai did not get an answer.");
  assert.equal(notReady({ state: "signed_in" }, "claude"), null);
  assert.match(notReady({ state: "signed_out" }, "claude").what, /Claude Code/);
});

test("a file says what is missing in its text", () => {
  const file = (patch) =>
    fileGaps({ text: "Deniz", empty_pages: [], cut: false, ...patch });
  assert.equal(file({}), null);
  assert.match(file({ text: " " }), /found no text/);
  assert.match(file({ empty_pages: [2] }), /^Page 2 has no text/);
  assert.match(file({ empty_pages: [1, 2, 4] }), /^Pages 1, 2 and 4 have/);
  assert.match(file({ cut: true }), /The end is missing/);
  assert.match(fileRefused({ code: "cv_protected", message: "" }), /password/);
  assert.equal(fileRefused({ code: "odd", message: "As it is." }), "As it is.");
});

test("what was left out of an old CV stays out when its text changes", () => {
  const start = { name: null, proposed: null, omitted: [], again: false };
  const before = "Someone Else\nWard nurse\nPrivate note\nFern Clinic";
  /** The name, the lines that stay out, and whether to look again. */
  const after = (text) => {
    const left = { ...start, name: "Someone Else", omitted: [2] };
    const next = carryOver(left, before, text);
    const lines = text.split("\n");
    return [next.name, next.omitted.map((i) => lines[i]), next.again];
  };
  const kept = (...lines) => ["Someone Else", lines, false];
  const change = (from, to) => after(before.replace(from, to));
  // Another line changes, comes before it, or goes.
  assert.deepEqual(change("nurse", "sister"), kept("Private note"));
  assert.deepEqual(change("Ward", "2020\nWard"), kept("Private note"));
  assert.deepEqual(change("Ward nurse\n", ""), kept("Private note"));
  assert.deepEqual(change("Fern", "\nFern"), kept("Private note"));
  // The line itself changes: what stands there stays out, and because the old
  // words could come back elsewhere, the person looks again.
  const asked = (...lines) => ["Someone Else", lines, true];
  assert.deepEqual(change("note", "matter"), asked("Private matter"));
  assert.deepEqual(change(" note", "\nnote"), asked("Private", "note"));
  assert.deepEqual(change("\nPriv", "Priv"), asked("Ward nursePrivate note"));
  assert.deepEqual(change("Private note", ""), asked(""));
  assert.deepEqual(change("Private note\n", ""), asked());
  // Another CV, or none.
  const other = "Mira Fen\nCook, Oak House\nBuilt the menu\n2020 to now";
  for (const text of [other, "", " "])
    assert.deepEqual(after(text), [null, [], true]);
  // Nothing was decided about this one.
  assert.deepEqual(carryOver(start, before, other), start);
  assert.deepEqual(carryOver(start, "", before), start);
  // The text field makes one line end of two, and a page break ends a line.
  assert.deepEqual(
    carryOver({ ...start, omitted: [2] }, "a\r\nb\fc\r\nd", "ab\nb\fc\nd"),
    { ...start, omitted: [2] },
  );
});

test("the words of a line that was left out do not come back unseen", () => {
  const left = { name: null, proposed: null, omitted: [1], again: false };
  const before = "Ward nurse\nPrivate note\nFern Clinic";
  // Cut without its line end and pasted at another place.
  const cut = "Ward nurse\n\nFern Clinic";
  const moved = "Ward nurse\n\nFern Clinic\nPrivate note";
  assert.equal(carryOver(carryOver(left, before, cut), cut, moved).again, true);
  // Pasted in a second time.
  assert.deepEqual(carryOver(left, before, before + "\n Private note "), {
    ...left,
    omitted: [1, 3],
  });
});

test("a name typed or proposed that goes from its line is asked about again", () => {
  const before = "Zoë Else\nWard nurse\nBuilt the rota\nSigned by Zoe Else";
  const again = (from, to, name = "Zoe Else", proposed = null) =>
    carryOver(
      { name, proposed, omitted: [], again: false },
      before,
      before.replace(from, to),
    );
  // Another name stands there now, although the old one is still at the end.
  for (const [from, to] of [
    ["Zoë Else", "Mira Fen"],
    ["Zoë Else", "Zoë Meadow"],
    ["Zoë Else\n", ""],
  ])
    for (const shown of [again(from, to), again(from, to, null, "Zoe Else")])
      assert.deepEqual(shown, {
        name: "Zoe Else",
        proposed: null,
        omitted: [],
        again: true,
      });
  // It still stands in its line, or another line changed.
  assert.equal(again("Zoë Else", "ZOE ELSE, Berlin").again, false);
  assert.equal(again("Ward", "Night").again, false);
  // What they typed counts, also that there is no name.
  assert.equal(again("Ward", "Night", "", "Zoe Else").name, "");
  // No name was shown yet: chai proposes one from the text as it is now.
  assert.equal(again("Zoë Else", "Mira Fen", null).again, false);
});
