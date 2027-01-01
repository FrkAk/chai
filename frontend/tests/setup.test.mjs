import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of these modules; none of them uses React.
const checklist = await import("../src/screens/setup/checklist.ts");
const fromCv = await import("../src/screens/setup/fromCv.ts");
const model = await import("../src/screens/setup/model.ts");
const preferences = await import("../src/screens/preferences/model.ts");
const { thisComputer } = await import("../src/ui/computer.ts");
const { goesOnAlone } = await import("../src/screens/settings/ai.ts");
const sources = await import("../src/screens/sources/model.ts");

const empty = { name: "", preferences: 0, sources: 0, jobs: 0, cv: 0 };

test("the setup checklist reads three server facts, nothing else", () => {
  const start = checklist.progress(empty);
  assert.equal(start.done, 0);
  assert.equal(start.total, 3);
  assert.equal(start.empty, true);
  assert.deepEqual(
    start.items.map((item) => [item.step, item.title]),
    [
      ["cv", "Add your CV"],
      ["about", "Tell us what you're looking for"],
      ["jobs", "Add a job source or a job"],
    ],
  );
  // A name alone is not enough: what you look for is needed too.
  const named = checklist.progress({ ...empty, name: "Alex" });
  assert.equal(named.done, 0);
  assert.equal(named.empty, false);
  assert.equal(
    checklist.progress({ ...empty, name: "Alex", preferences: 1 }).done,
    1,
  );
  // A source or a job; a career entry, a highlight or a template.
  for (const facts of [{ sources: 1 }, { jobs: 3 }])
    assert.equal(checklist.checklist({ ...empty, ...facts })[2].done, true);
  assert.equal(checklist.checklist({ ...empty, cv: 1 })[0].done, true);
  const all = checklist.progress({
    name: "Alex",
    preferences: 2,
    sources: 0,
    jobs: 1,
    cv: 4,
  });
  assert.equal(all.done, 3);
});

const sections = (items) => [
  { section: "looking_for", version: 4, items },
  { section: "ruled_out", version: 1, items: [] },
];
const workspace = (items, spoken = []) => ({
  sections: sections(items),
  settings: { spoken_languages: spoken, version: 7 },
});

test("the first steps read what chai knows already", () => {
  const known = workspace(
    [
      { text: "Small teams" },
      { text: "Roles: data engineer" },
      { text: "Where: Zurich or remote" },
    ],
    ["en", "de"],
  );
  assert.deepEqual(model.aboutFrom({ name: " Alex Example " }, known), {
    name: "Alex Example",
    work: "data engineer",
    place: "Zurich or remote",
    languages: ["en", "de"],
  });
  assert.equal(model.otherSentences(known), 1);
  assert.equal(model.stepOf("ai"), "ai");
  assert.equal(model.stepOf("cv"), "cv");
  assert.equal(model.stepOf("record"), "about");
  assert.equal(model.stepOf(null), "about");
});

test("the first step opens at the question that has no answer yet", () => {
  const about = { name: "Alex", work: "", place: "Zurich", languages: [] };
  assert.equal(fromCv.questionOf(null, about), "work");
  assert.equal(fromCv.questionOf("nothing", about), "work");
  assert.equal(fromCv.questionOf("place", about), "place");
  const all = { ...about, work: "nurse", languages: ["de"] };
  assert.equal(fromCv.questionOf(null, all), "name");
});

test("an answer replaces its own sentence and keeps the others", () => {
  const [before] = workspace(
    [{ text: "Small teams" }, { text: "Roles: analyst", scope: "all" }],
    ["en"],
  ).sections;
  assert.deepEqual(model.answered(before, "work", "data\nengineer"), {
    expected_version: 4,
    items: [
      { text: "Small teams" },
      { text: "Roles: data\nengineer", scope: "all" },
    ],
  });
  assert.deepEqual(model.answered(before, "place", "Zurich").items.at(-1), {
    text: "Where: Zurich",
  });
  // Nothing changed: nothing is written.
  assert.equal(model.answered(before, "work", "analyst"), null);
  assert.equal(model.answered(before, "place", ""), null);
  // An emptied answer takes its sentence out.
  assert.deepEqual(model.answered(before, "work", "").items, [
    { text: "Small teams" },
  ]);
});

test("what a person rules out is added once", () => {
  const out = {
    section: "ruled_out",
    version: 2,
    items: [{ text: "No gambling" }],
  };
  assert.equal(model.alsoRuledOut(out, " "), null);
  assert.equal(model.alsoRuledOut(out, "No gambling "), null);
  assert.deepEqual(model.alsoRuledOut(out, "Jobs that need fluent French"), {
    expected_version: 2,
    items: [{ text: "No gambling" }, { text: "Jobs that need fluent French" }],
  });
});

test("a no-reply period is a whole number of days from 1 to 365", () => {
  assert.equal(preferences.wholeDays(" 45 "), 45);
  assert.equal(preferences.wholeDays("365"), 365);
  for (const text of ["0", "366", "4.5", "", "forty"])
    assert.equal(preferences.wholeDays(text), null);
});

test("a section of sentences is saved whole: in place or added", () => {
  const items = [{ text: "a" }, { text: "b" }, { text: "c" }];
  // An edit replaces the statement where it now is, found by its text.
  assert.deepEqual(
    preferences
      .saved([{ text: "z" }, ...items], { text: "B" }, 1, "b")
      .map((item) => item.text),
    ["z", "a", "B", "c"],
  );
  // A statement removed elsewhere, or a new one, is added at the end.
  assert.deepEqual(
    preferences.saved(items, { text: "x" }, 1, "gone").map((item) => item.text),
    ["a", "b", "c", "x"],
  );
  assert.deepEqual(
    preferences.saved(items, { text: "d" }, -1, null).map((item) => item.text),
    ["a", "b", "c", "d"],
  );
  // One that is there already, after an answer that was lost, is not added.
  const rule = { text: "a", scope: "cv" };
  assert.equal(preferences.saved(items, { text: "a" }, -1, null), items);
  assert.equal(preferences.saved(items, rule, -1, null).length, 4);
  // Only a writing rule carries a scope; it defaults to every document.
  assert.deepEqual(preferences.itemsBody("writing", [{ text: "a" }]), [
    { text: "a", scope: "all" },
  ]);
  assert.deepEqual(
    preferences.itemsBody("facts", [{ text: "a", scope: "cv" }]),
    [{ text: "a" }],
  );
  assert.equal(preferences.itemName("x".repeat(50), 10), "xxxxxxxxx…");
});

test("the guide resumes at the first step not done, or starts again", () => {
  const resume = (facts) =>
    checklist.resumeStep(checklist.progress({ ...empty, ...facts }).items);
  assert.equal(resume({}), "about");
  assert.equal(resume({ cv: 1 }), "about");
  assert.equal(resume({ name: "Alex", preferences: 1 }), "jobs");
  assert.equal(resume({ name: "Alex", preferences: 1, sources: 1 }), "cv");
  assert.equal(
    resume({ name: "Alex", preferences: 1, jobs: 2, cv: 1 }),
    "about",
  );
});

test("a page on a phone does not call the computer of chai this one", () => {
  for (const host of ["chai.localhost", "localhost", "127.0.0.1", "[::1]"])
    assert.equal(thisComputer(host), "this computer");
  for (const host of [
    "192.168.1.20",
    "chai.example.org",
    "localhost.example.org",
    "other.localhost",
  ])
    assert.equal(thisComputer(host), "the computer chai runs on");
});

test("checks that wait for the person do not count as going on", () => {
  const on = (state, more) =>
    goesOnAlone({ state, checking: false, resume_at: null, ...more });
  for (const state of ["judging", "daily_limit", "nothing_waiting"])
    assert.equal(on(state), true);
  for (const state of ["pending_login", "cli_missing", "no_runner", "failed"])
    assert.equal(on(state), false);
  assert.equal(on("failed", { resume_at: "2026-12-22T19:00:00Z" }), true);
  assert.equal(on("pending_login", { checking: true }), true);
});

test("Profile offers languages, past jobs and the town", () => {
  // The service sends jobs newest first, even when they were saved in reverse.
  let position = 50;
  const entry = (kind, title, dates = null, visibility = "visible") => ({
    kind,
    title,
    dates,
    visibility,
    position: position--,
  });
  const period = (start, end) => ({
    kind: "period",
    start,
    end,
    current: !end,
  });
  assert.equal(fromCv.fromCv([], "Munich"), null);
  assert.equal(
    fromCv.fromCv([entry("experience", "Nurse", null, "hidden")], "Munich"),
    null,
  );
  const found = fromCv.fromCv(
    [
      {
        ...entry("experience", "Tutor", period("2025")),
        employment: "volunteer",
      },
      entry("experience", "Secret agent", period("2023"), "ask"),
      entry("experience", "Backend engineer", period("2021")),
      entry("experience", "Nurse, night shift", period("2018-03", "2021")),
      entry("experience", "Support technician", period("2014", "2016-05")),
      entry("experience", "backend  Engineer", period("2012", "2013")),
      entry("experience", "Cook", period("2010", "2011")),
      entry("experience", "Baker", period("2008", "2009")),
      entry("experience", "Without a date"),
      entry("education", "Nursing", period("2005", "2008")),
      entry("language", "Deutsch"),
      entry("language", "German (native)"),
      entry("language", "German C2"),
      entry("language", "Mother tongue: Turkish"),
      entry("language", "Englisch und Klingon"),
      entry("language", "French", null, "hidden"),
    ],
    "80331 Munich, Germany",
  );
  assert.deepEqual(found, {
    languages: [
      { code: "de", says: "Deutsch, German (native), German C2" },
      { code: "tr", says: "Mother tongue: Turkish" },
      { code: "en", says: "Englisch und Klingon" },
    ],
    unread: [],
    jobs: [
      { title: "Backend engineer", dates: "2021 to now" },
      { title: "Nurse, night shift", dates: "March 2018 to 2021" },
      { title: "Support technician", dates: "2014 to May 2016" },
      { title: "Cook", dates: "2010 to 2011" },
      { title: "Baker", dates: "2008 to 2009" },
    ],
    town: "Munich",
  });
  for (const [address, town] of [
    ["", ""],
    ["Munich, Germany", "Munich"],
    ["Frankfurt am Main", "Frankfurt am Main"],
    ["Musterstraße 5, D-10115 Berlin", "Berlin"],
    ["80331 München (Altstadt)", "München"],
    // Which part is the town is not sure, so nothing is offered.
    ["221B Baker Street, Marylebone, London", ""],
    ["12 High Street, London SW1A 1AA", ""],
    ["Am Stadtweg, Graz", ""],
    ["Am Markt, Köln", ""],
    ["Schwabing, Munich", ""],
    ["Schwabing, Munich, Germany", ""],
    ["Köln, Deutschland", "Köln"],
    ["Leeds, UK", "Leeds"],
    ["Singapore, Singapore", "Singapore"],
    ["Germany", ""],
    ["Remote", ""],
  ])
    assert.equal(
      fromCv.fromCv([entry("experience", "Nurse")], address).town,
      town,
      address,
    );
});

test("the languages a CV names are offered in its own words, not judged", () => {
  /** What is offered for the language entries with these titles. */
  const read = (titles, more = {}, kind = "language") => {
    const entries = titles.map((title, position) => ({
      kind,
      title,
      visibility: "visible",
      position,
      ...more,
    }));
    return fromCv
      .fromCv(entries, "")
      .languages.map(({ code, says }) => `${code} ${says}`.trim());
  };
  for (const [titles, offered] of [
    [["German"], ["de"]],
    [["German (A2)"], ["de German (A2)"]],
    [["German, A2"], ["de German, A2"]],
    [["German (B1 in progress)"], ["de German (B1 in progress)"]],
    [["survival German"], ["de survival German"]],
    [["No German"], ["de No German"]],
    [
      ["German A2 English C1"],
      ["de German A2 English C1", "en German A2 English C1"],
    ],
    [["Englisch und Klingon"], ["en Englisch und Klingon"]],
    // Each once, with all that is said about it.
    [
      ["German (native)", "Deutsch", "German (native)"],
      ["de German (native), Deutsch"],
    ],
    // A level on its own names no language.
    [["German", "Elementary proficiency", "A2"], ["de"]],
    [["Germanic studies", "Deutschkenntnisse"], ["de Deutschkenntnisse"]],
    [
      ["Mandarin (native)", "Türkisch".normalize("NFD")],
      ["zh Mandarin (native)", "tr " + "Türkisch".normalize("NFD")],
    ],
  ])
    assert.deepEqual(read(titles), offered, titles.join(" | "));
  // Where chai knows no name, the words of the entry are there to look at.
  const unread = (...entries) =>
    fromCv.fromCv(
      entries.map((entry, position) => ({
        kind: "language",
        visibility: "visible",
        position,
        ...entry,
      })),
      "",
    ).unread;
  assert.deepEqual(
    unread(
      { title: "Klingon", narrative: "fluent" },
      { title: "German (A2)" },
      { title: "A2" },
      { title: "A2" },
      { title: " " },
      { title: "Elvish", visibility: "ask" },
    ),
    ["Klingon, fluent", "A2"],
  );
  // An AI may put the words beside the title.
  assert.deepEqual(read(["German"], { narrative: "A2, still learning" }), [
    "de A2, still learning",
  ]);
  assert.deepEqual(read(["Languages"], { skills: ["German A2"] }), [
    "de Languages, German A2",
  ]);
  for (const kind of ["experience", "education", "skill"])
    assert.deepEqual(read(["German Teacher"], {}, kind), []);
});

test("a past job in the kept sentence is a tick, and stands there once", async () => {
  const { apart, together } = await import("../src/screens/setup/work.ts");
  const titles = ["Nurse", "Nurse, night shift", "Head of C++ (R&D)"];
  for (const [work, again, other] of [
    ["", [], ""],
    ["cook\nnurse\nbaker", ["Nurse"], "cook, baker"],
    ["Baker, ", [], "Baker, "],
    ["nurse", ["Nurse"], ""],
    ["Nurse, night shift, Baker", ["Nurse, night shift"], "Baker"],
    ["Baker; NURSE; Cook", ["Nurse"], "Baker; Cook"],
    ["Baker or nurse", ["Nurse"], "Baker"],
    ["Nurse, Nurse, night shift", ["Nurse", "Nurse, night shift"], ""],
    ["Head of C++ (R&D), Baker", ["Head of C++ (R&D)"], "Baker"],
    // Something else than the job itself.
    ["Nurse manager, no nurse", [], "Nurse manager, no nurse"],
  ])
    assert.deepEqual(apart(work, titles), { again, other }, work);
  assert.equal(together(["Nurse"], " Baker, nurse "), "Nurse, Baker");
  assert.equal(together(["Nurse"], ""), "Nurse");
  assert.equal(together([], "Baker"), "Baker");
});

test("with a CV the languages are looked over beside the name", () => {
  const about = { name: "Alex", work: "", place: "", languages: [] };
  assert.equal(fromCv.questionOf(null, about), "work");
  assert.equal(fromCv.questionOf(null, about, true), "name");
  assert.equal(fromCv.questionOf("languages", about, true), "name");
  assert.equal(fromCv.questionOf("place", about, true), "place");
  const spoken = { ...about, languages: ["de"] };
  assert.equal(fromCv.questionOf(null, spoken, true), "work");
});
