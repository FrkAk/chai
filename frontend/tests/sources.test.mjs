import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of the source files; these modules have no React.
const sources = await import("../src/screens/sources/model.ts");
const waiting = await import("../src/screens/sources/waiting.ts");
const directory = await import("../src/screens/sources/directory.ts");
const { ApiError } = await import("../src/api/client.ts");
const { ago } = await import("../src/ui/format.ts");
const settings = await import("../src/screens/settings/model.ts");
const sourceForm = await import("../src/screens/sources/form.ts");
const { checkWords, fitWords, readWords, standing, testWords } =
  await import("../src/screens/sources/words.ts");

const NOW = new Date(2026, 10, 14, 12, 0);
const hoursAgo = (hours) => new Date(NOW.getTime() - hours * 3600_000);
const source = (overrides = {}) => ({
  id: "S-1",
  name: "Data engineer Zurich",
  kind: "sites",
  url: "",
  enabled: true,
  automatic_collection: true,
  version: 1,
  config: {},
  filters: {},
  schedule: {},
  ...overrides,
});

test("Google's first-page advice stays with the saved source and its check", () => {
  const check = {
    state: "succeeded",
    partial: true,
    counts: { received: 20, created: 4, first_page_limit: 20, skipped_ads: 1 },
    finished_at: hoursAgo(1).toISOString(),
  };
  const notice =
    "Chai reads the first 20 ads. Narrow the search on Google Careers by title or city.";
  assert.ok(checkWords(check).includes(notice));
  assert.ok(
    standing(
      source({ kind: "google_careers", last_run: check }),
      {},
      NOW,
    ).line.includes(notice),
  );
});

test("one interval for every source, or none when they differ", () => {
  assert.equal(sources.commonInterval([source(), source()]), 1440);
  assert.equal(
    sources.commonInterval([
      source({ schedule: { kind: "interval", minutes: 360 } }),
      source({ schedule: { kind: "interval", minutes: 360 } }),
    ]),
    360,
  );
  assert.equal(
    sources.commonInterval([
      source(),
      source({ schedule: { kind: "daily", times: ["07:00"] } }),
    ]),
    null,
  );
});

test("moments read as people say them", () => {
  assert.equal(ago(hoursAgo(3), NOW), "3h ago");
  assert.equal(ago(new Date(2026, 10, 1), NOW), "on 1 Nov");
  assert.equal(waiting.clock(new Date(2026, 10, 14, 14, 0), NOW), "14:00");
  assert.equal(
    waiting.clock(new Date(2026, 10, 15, 3, 30), NOW),
    "tomorrow 03:30",
  );
});

test("a careers page names its job board before the server is asked", () => {
  const detect = sourceForm.detectBoard;
  assert.deepEqual(detect("https://boards.greenhouse.io/northstar"), {
    kind: "greenhouse",
    board: "northstar",
  });
  assert.deepEqual(detect("https://jobs.lever.co/fjord/abc"), {
    kind: "lever",
    board: "fjord",
  });
  assert.deepEqual(detect("https://example.recruitee.com/"), {
    kind: "recruitee",
    board: "example",
  });
  const url = "https://example.dvinci-hr.com/de/jobs";
  assert.deepEqual(detect(url), { kind: "dvinci", board: "example" });
  assert.equal(sourceForm.opensFirst({ kind: "auto", url }), true);
  assert.equal(detect("https://www.dvinci.de/"), null);
  assert.deepEqual(detect("https://example.teamtailor.com/jobs/1-engineer"), {
    kind: "teamtailor",
    board: "example",
  });
  assert.equal(detect("https://example.test/careers"), null);
  assert.equal(detect("not an address"), null);
});

test("the sites in use, the usual country and what failed", () => {
  const list = [
    source({
      config: { providers: ["linkedin", "indeed"], country: "switzerland" },
    }),
    source({ kind: "greenhouse", config: { board: "x" } }),
    source({ config: { country: "switzerland" } }),
  ];
  assert.deepEqual([...sources.sitesInUse(list)].sort(), [
    "greenhouse",
    "indeed",
    "linkedin",
  ]);
  assert.equal(sources.usualCountry(list), "switzerland");
  assert.deepEqual(
    sources.failedTasks({
      tasks: [
        { id: "T-1", state: "failed" },
        { id: "T-2", state: "succeeded" },
      ],
    }),
    ["T-1"],
  );
  assert.deepEqual(sourceForm.terms(" a, ,b ,"), ["a", "b"]);
});

test("a Test's postings take their text one at a time", () => {
  const listing = {
    items: [
      { source_key: "greenhouse:example:1", title: "A", posting: "" },
      { source_key: "greenhouse:example:2", title: "B", posting: "" },
    ],
    total: 2,
    listed: 254,
    where: ["Kiel"],
    diagnostics: [],
  };
  const one = sources.withText(listing, {
    items: [
      { source_key: "greenhouse:example:1", title: "A", posting: "Text" },
      { source_key: "greenhouse:example:2", title: "B", posting: "" },
    ],
    total: 2,
    listed: 254,
    diagnostics: [{ state: "ok" }],
  });
  assert.deepEqual(
    one.items.map((item) => item.posting),
    ["Text", ""],
  );
  // A refusal answers with nothing: the titles stay, with the reason.
  const refused = sources.withText(one, {
    items: [],
    total: 0,
    listed: null,
    diagnostics: [{ state: "deferred", message: "Wait" }],
  });
  assert.deepEqual(
    refused.items.map((item) => item.title),
    ["A", "B"],
  );
  assert.equal(refused.total, 2);
  assert.equal(refused.listed, 254);
  assert.deepEqual(refused.where, ["Kiel"]);
  assert.equal(refused.diagnostics[0].message, "Wait");
});

/** An answer about a company whose list has these places. */
const answer = (places, more = {}) => ({
  whole_list: true,
  places: places.map(([name, jobs, chosen = null, yours = false]) => ({
    ...{ name, jobs, chosen, yours },
  })),
  ...more,
});
/** A place as it is shown: its name, its number and its text in the filter. */
const shown = (places) =>
  places.map(({ name, jobs, text, chosen }) => [name, jobs, text, chosen]);

test("a place keeps the words of the person, and stays once it was chosen", () => {
  const first = sources.placesOf(
    answer([
      ["München", 30, "Munich"],
      ["Garching bei München", 6],
      ["Gilching", 0, "Gilching"],
    ]),
  );
  assert.deepEqual(shown(first), [
    ["München", 30, "Munich", true],
    ["Garching bei München", 6, "Garching bei München", false],
    ["Gilching", 0, "Gilching", true],
  ]);
  // Both ticks are taken away: "Munich" is still what its tick means.
  const next = sources.placesOf(
    answer([
      ["München", 30],
      ["Garching bei München", 6],
    ]),
    first,
  );
  assert.deepEqual(shown(next), shown(first));
  // The answer can find that a typed place is one of the list.
  const typed = [
    { name: "kiel", jobs: 4, yours: false, text: "kiel", chosen: true },
  ];
  assert.deepEqual(
    shown(sources.placesOf(answer([["Kiel", 4, "kiel"]]), typed)),
    [["Kiel", 4, "kiel", true]],
  );
});

test("two names of one city that are both saved keep a tick each", () => {
  const both = sources.placesOf(
    answer([
      ["München", 30, "München"],
      ["Munich", 36, "Munich"],
    ]),
  );
  // "München" is not ticked any more. Its tick does not take over "Munich".
  const one = sources.placesOf(answer([["München", 30, "Munich"]]), both);
  assert.deepEqual(shown(one), shown(both));
});

test("a place has a number only where chai knows it", () => {
  // No ad says where it is, so nobody knows whether one is in Berlin.
  assert.deepEqual(shown(sources.placesOf(answer([["Berlin", 0, "Berlin"]]))), [
    ["Berlin", undefined, "Berlin", true],
  ]);
  assert.deepEqual(
    shown(
      sources.placesOf(
        answer([
          ["Berlin", 0, "Berlin"],
          ["Kiel", 4],
        ]),
      ),
    )[0],
    ["Berlin", 0, "Berlin", true],
  );
  // Only a part of the list was read: a typed place may be on the rest of it.
  const part = { whole_list: false };
  const read = sources.placesOf(
    answer(
      [
        ["München", 14],
        ["Kiel", 6],
      ],
      part,
    ),
  );
  const typed = sources.placesOf(
    answer(
      [
        ["München", 14, "München"],
        ["Kiel", 6],
        ["Gilching", 0, "Gilching"],
      ],
      part,
    ),
    read,
  );
  assert.deepEqual(shown(typed), [
    ["München", 14, "München", true],
    ["Kiel", 6, "Kiel", false],
    ["Gilching", undefined, "Gilching", true],
  ]);
});

test("the heading says how many jobs fit, and of how many", () => {
  const words = (listed, filters, more = {}) =>
    fitWords({
      ...{ listed, on_list: 920, read: 920, whole_list: true, filters },
      ...more,
    });
  const one = { locations: ["München"] };
  const two = { locations: ["München", "Gilching"] };
  assert.equal(words(920, {}), "");
  assert.equal(words(920, one), "");
  assert.equal(words(350, one), "350 of 920 jobs fit");
  assert.equal(words(1, one), "1 of 920 jobs fits");
  assert.equal(words(0, one), "None of the 920 jobs is in this place");
  assert.equal(words(0, two), "None of the 920 jobs is in these places");
  // The place may be right and the title not.
  assert.equal(
    words(0, { ...one, titles: ["nurse"] }),
    "None of the 920 jobs fits",
  );
  assert.equal(
    words(0, one, { on_list: 1 }),
    "The only job there does not fit",
  );
  const part = { read: 20, whole_list: false };
  assert.equal(words(20, {}, part), "");
  assert.equal(words(14, one, part), "14 of the first 20 jobs fit");
  assert.equal(
    words(0, one, { ...part, on_list: null }),
    "None of the first 20 jobs is in this place",
  );
  // Only a company has such a list.
  assert.equal(
    words(12, one, { on_list: null, read: null, whole_list: null }),
    "",
  );
});

test("a skipped ad can come before any of the jobs that fit", () => {
  /** One unreadable ad and the jobs chai could read after it. */
  const heading = (read, listed, filters) =>
    testWords({
      phase: "done",
      error: "",
      uncounted: false,
      result: {
        read,
        listed,
        filters,
        on_list: read + 1,
        whole_list: false,
        diagnostics: [{ skipped_ads: 1 }],
      },
    });
  assert.equal(
    heading(1, 0, { titles: ["Driver"] }),
    "The job chai could read does not fit",
  );
  assert.equal(
    heading(3, 3, { locations: ["Bonn"] }),
    "3 of 3 readable jobs fit",
  );
  assert.equal(
    heading(3, 1, { titles: ["Cook"] }),
    "1 of 3 readable jobs fits",
  );
  assert.equal(
    heading(3, 0, { locations: ["Aachen"] }),
    "None of the 3 readable jobs fits",
  );
});

test("the places note names the first ads only for a capped list", () => {
  const skipped = { whole_list: false, diagnostics: [{ skipped_ads: 1 }] };
  assert.equal(readWords({ ...skipped, read: 3, on_list: 4 }), "3 of 4 ads");
  // An unreadable translation can share a job number with a readable one.
  assert.equal(readWords({ ...skipped, read: 1, on_list: 1 }), "1 ad");
  assert.equal(
    readWords({ whole_list: false, read: 20, on_list: 920, diagnostics: [] }),
    "the first 20 of 920 ads",
  );
});

test("without a count for the ticks, the heading has the number of the whole list", () => {
  /** The heading of a test that found 14 of the jobs before the last tick. */
  const words = (uncounted, more = {}, titles = ["engineer"]) =>
    testWords({
      phase: "done",
      error: "",
      uncounted,
      result: {
        ...{ listed: 14, on_list: 31, read: 31, whole_list: true },
        filters: { locations: ["München"], titles },
        ...more,
      },
    });
  assert.equal(words(false), "14 of 31 jobs fit");
  assert.equal(words(true), "31 jobs found");
  assert.equal(words(true, {}, []), "31 jobs found");
  // Not every site says how many jobs there are.
  const part = { on_list: null, read: 20, whole_list: false };
  assert.equal(words(true, part), "20 jobs found");
});

test("a place that is typed and not added yet is saved with the ticks", () => {
  const draft = { ...sourceForm.draftOf(undefined), places: ["München"] };
  const { withTyped, MOST_PLACES, PLACE_CHARS } = sourceForm;
  assert.deepEqual(withTyped(draft, " Ulm ").places, ["München", "Ulm"]);
  assert.deepEqual(withTyped({ ...draft, places: null }, "Ulm").places, [
    "Ulm",
  ]);
  assert.equal(withTyped(draft, "  "), draft);
  assert.equal(withTyped(draft, "münchen"), draft);
  const full = { ...draft, places: Array(MOST_PLACES).fill("Kiel") };
  assert.equal(withTyped(full, "Ulm"), full);
  // The service would cut it, and another place would be kept than was typed.
  assert.equal(withTyped(draft, "U".repeat(PLACE_CHARS + 1)), draft);
});

test("the places of a company are sent as they were ticked", () => {
  const start = sourceForm.draftOf(undefined);
  const company = { ...start, url: "https://careers.example.org/jobs" };
  const sent = (draft, from) =>
    sourceForm.bodyOf(draft, from, !!from).filters.locations;
  assert.equal(sent(company), undefined);
  const chosen = { ...company, places: ["München"] };
  assert.deepEqual(sent(chosen), ["München"]);
  // They are not seen in another kind of source, so they do not go along.
  assert.equal(sent({ ...chosen, kind: "feed" }), undefined);
  const saved = source({
    kind: "greenhouse",
    filters: { locations: ["Munich", "Gilching"] },
  });
  const kept = sourceForm.draftOf(saved);
  assert.deepEqual(sent(kept, saved), ["Munich", "Gilching"]);
  const none = { ...kept, places: [] };
  assert.deepEqual(sent(none, saved), []);
  assert.deepEqual(sourceForm.differences(none, kept), [
    { mine: "Places: every place", other: "Places: Munich, Gilching" },
  ]);
  assert.deepEqual(sourceForm.differences(none, { ...none, places: null }), []);
});

test("bulk source controls require complete, unique versioned sources", () => {
  const valid = sources.completeSources;
  assert.equal(valid([source()], 1), true);
  assert.equal(valid([], 0), true);
  assert.equal(valid([], 1), false);
  assert.equal(valid([source()]), false);
  assert.equal(valid([source(), source({ version: 2 })], 2), false);
  for (const id of ["", " ", null, 2])
    assert.equal(valid([source({ id })], 1), false);
  for (const version of [undefined, 0, 1.5, 2 ** 53])
    assert.equal(valid([source({ version })], 1), false);
});

/** A versioned selection in request order. */
function selection(count) {
  return Array.from({ length: count }, (_, index) => ({
    id: `S-${index + 1}`,
    expected_version: index + 1,
  }));
}

/** Number outcomes from zero on each request, including refusals. */
function batch(items, refused = []) {
  const results = items.map(({ id }, index) =>
    refused.includes(id)
      ? { id, index, ok: false, error: { message: `${id} changed.` } }
      : { id, index, ok: true },
  );
  const failed = results.filter((item) => !item.ok).length;
  return {
    items: results,
    total: items.length,
    succeeded: items.length - failed,
    failed,
  };
}

test("bulk source updates continue past first and last refusals in groups of 200", async () => {
  for (const [count, sizes] of [
    [200, [200]],
    [201, [200, 1]],
    [401, [200, 200, 1]],
  ]) {
    const items = selection(count);
    const requests = [];
    const result = await sources.applySources(
      { items, minutes: 60 },
      async (body) => {
        requests.push(body);
        return batch(body.items, ["S-1", `S-${count}`]);
      },
    );
    assert.deepEqual(
      requests.map(({ items }) => items.length),
      sizes,
    );
    assert.deepEqual(
      requests.flatMap(({ items }) => items),
      items,
    );
    for (const request of requests) {
      assert.equal(request.action, "configure");
      assert.deepEqual(request.patch, {
        schedule: { kind: "interval", minutes: 60 },
      });
    }
    assert.deepEqual(result, {
      tone: "error",
      message: `Changed ${count - 2} sources. Could not change 2 sources. S-1 changed.`,
    });
  }
});

test("bulk source checks report all refusals without claiming any started", async () => {
  const items = selection(2);
  const result = await sources.applySources({ items }, async () =>
    batch(items, ["S-1", "S-2"]),
  );
  assert.deepEqual(result, {
    tone: "error",
    message: "Could not check 2 sources. S-1 changed.",
  });
});

test("bulk source checks stop at a lost or inconsistent second response", async () => {
  for (const corrupt of [
    () => {
      throw Error("Nothing was saved");
    },
    (reply) => reply.items.pop(),
    (reply) => (reply.items[0].id = "S-1"),
    (reply) => (reply.items[0].index = 1),
    (reply) => (reply.items[0].ok = 1),
    (reply) => reply.succeeded--,
    (reply) => reply.failed++,
    (reply) => reply.total++,
  ]) {
    let calls = 0;
    const result = await sources.applySources(
      { items: selection(401) },
      async ({ items }) => {
        calls++;
        if (calls === 1) return batch(items, ["S-1"]);
        const reply = batch(items);
        corrupt(reply);
        return reply;
      },
    );
    assert.equal(calls, 2);
    assert.deepEqual(result, {
      tone: "error",
      message:
        "Checking 199 sources now. Could not check 1 source. No answer for 200 sources. Nothing sent for 1 source. Look at the list before you try again. S-1 changed.",
    });
  }
});

// An invented release: one nationwide board and two employers in a city.
const entry = (key, name, kind, ...cities) => ({
  key,
  name,
  kind,
  cities,
  country: "DE",
  industries: [],
  schedule: { minutes: 60 },
});
const RELEASE = {
  revision: 3,
  items: [
    entry("board-de", "Example Board", "arbeitnow"),
    entry("clinic", "Example Clinic", "personio", "Munich", "Berlin"),
    entry("bakery", "Example Bakery", "greenhouse", "Leipzig"),
  ],
};
const ALL = directory.proposal(RELEASE, null);
const reviewed = (key, effect, overrides = {}) => ({
  key,
  effect,
  status: "proposed",
  manual_sources: [],
  watch: null,
  ...overrides,
});
const reviewOf = (items, overrides = {}) => ({
  version: 0,
  generation: 0,
  directory_revision: 3,
  selection: ALL,
  items,
  stopping: [],
  expected_confirmation_version: 0,
  review_digest: "digest",
  ...overrides,
});
const nameOf = (key) =>
  RELEASE.items.find((item) => item.key === key)?.name ?? key;
const linesOf = (review, own = new Map()) =>
  directory.reviewLines(review, nameOf, own);

test("the directory proposes everything the release reviewed for its country", () => {
  assert.deepEqual(ALL, {
    country: "DE",
    cities: null,
    kinds: ["arbeitnow", "personio", "greenhouse"],
    excluded_keys: [],
  });
  assert.equal(directory.countryName("DE"), "Germany");
});

test("the cities a person looks for work in are proposed, also one without a source", () => {
  const cities = (yours) => directory.proposal(RELEASE, yours).cities;
  assert.deepEqual(cities(["Berlin", "Munich"]), ["Berlin", "Munich"]);
  assert.deepEqual(cities(["Passau"]), ["Passau"]);
  assert.equal(cities(null), null);
  const many = Array.from({ length: 25 }, (_, at) => `City ${at}`);
  assert.equal(cities(many).length, directory.MOST_CITIES);
  assert.equal(directory.proposal({ items: [] }, ["Munich"]), null);
});

test("a source in two cities counts in both and once in all", () => {
  const { items } = RELEASE;
  assert.deepEqual(directory.reach(items, ["Berlin", "Munich"]), {
    there: 1,
    everywhere: 1,
  });
  assert.equal(directory.reach(items, ["Passau"]).there, 0);
  const more = [...items, entry("mill", "Example Mill", "personio", "Leipzig")];
  assert.deepEqual(
    directory
      .cityChoices(more, ["Passau", "Munich"])
      .map(({ name, sources }) => `${name} ${sources}`),
    ["Munich 1", "Passau 0", "Leipzig 2", "Berlin 1"],
  );
});

test("cities keep nationwide sources and send only what they offer", () => {
  const draft = {
    ...ALL,
    cities: ["Berlin", "Kiel"],
    excluded_keys: ["bakery"],
  };
  const offer = directory.options(RELEASE, null, draft);
  assert.deepEqual(
    offer.sources.map(({ key }) => key),
    ["board-de", "clinic"],
  );
  assert.deepEqual(offer.selection, {
    country: "DE",
    cities: ["Berlin", "Kiel"],
    kinds: ["arbeitnow", "personio"],
    excluded_keys: [],
  });
  // The draft keeps what the cities hide, for the way back.
  assert.deepEqual(
    directory.options(RELEASE, null, { ...draft, cities: null }).selection,
    { ...ALL, excluded_keys: ["bakery"] },
  );
});

test("a saved kind or exclusion the release dropped can still be removed", () => {
  const saved = { ...ALL, kinds: ["lever"], excluded_keys: ["old-board"] };
  const offer = directory.options(RELEASE, saved, saved);
  assert.ok(offer.kinds.includes("lever"));
  assert.deepEqual(offer.unlisted, ["old-board"]);
  assert.deepEqual(offer.selection, saved);
  assert.deepEqual(
    directory.options(RELEASE, saved, { ...saved, excluded_keys: [] }).selection
      .excluded_keys,
    [],
  );
});

test("each reviewed source says what confirming does to it", () => {
  const line = (effect, status = "proposed", live, ...own) =>
    directory.effectLine(
      { effect, status, manual_sources: own.map((enabled) => ({ enabled })) },
      live,
    );
  assert.equal(line("start"), "Starts when you confirm");
  assert.equal(line("change"), "Reads other jobs than before once you confirm");
  assert.equal(line("stop", "excluded"), "Stops when you confirm");
  assert.equal(line("none", "excluded"), "Off");
  assert.equal(line("none"), "Stays on");
  assert.equal(line("none", "proposed", "Checking now…"), "Checking now…");
  const followed = "You follow it with a source of your own";
  assert.equal(line("none", "manual", undefined, false, true), followed);
  assert.equal(
    line("none", "manual", undefined, false),
    "Your own source for it is paused",
  );
  assert.equal(
    line("stop", "manual", undefined, true),
    `Stops when you confirm. ${followed}`,
  );
  // Off in the directory does not mean that nobody checks the site.
  assert.equal(
    line("none", "excluded", undefined, true),
    `Off here. ${followed}`,
  );
});

test("the review names every stop, with or without an item, and every overlap", () => {
  assert.deepEqual(linesOf(reviewOf([reviewed("board-de", "start")])), [
    "1 source starts when you confirm.",
  ]);
  const watch = { id: "managed_clinic", name: "Clinic jobs", enabled: true };
  assert.deepEqual(
    linesOf(
      reviewOf(
        [
          reviewed("board-de", "change"),
          reviewed("clinic", "stop", { status: "excluded", watch }),
          reviewed("bakery", "none", {
            status: "manual",
            manual_sources: [
              { id: "S-1", enabled: false },
              { id: "S-501", enabled: true },
            ],
          }),
        ],
        { stopping: [{ id: "managed_x", name: "Example Depot" }] },
      ),
      new Map([["S-1", "My bakery"]]),
    ),
    [
      "1 source reads other jobs than before. Chai looks there again.",
      "Clinic jobs and Example Depot stop. The jobs you already have stay.",
      "You already follow Example Bakery with “My bakery” (paused) and a source you added, so chai does not add it twice.",
    ],
  );
  assert.deepEqual(linesOf(reviewOf([reviewed("board-de", "none")])), [
    "Nothing starts and nothing stops.",
  ]);
  const off = {
    status: "excluded",
    manual_sources: [{ id: "S-1", enabled: true }],
  };
  assert.deepEqual(linesOf(reviewOf([reviewed("bakery", "none", off)])), [
    "Nothing starts and nothing stops.",
    "Example Bakery is off on this list only. You follow it with a source you added, which stays as it is.",
  ]);
});

test("a newer review says what changed, in both directions", () => {
  const before = reviewOf([
    reviewed("board-de", "start"),
    reviewed("clinic", "start"),
  ]);
  const depot = { id: "managed_x", name: "Example Depot" };
  const changes = (after) => directory.reviewChanges(before, after, nameOf);
  assert.deepEqual(
    changes(
      reviewOf(
        [
          reviewed("board-de", "none", {
            status: "manual",
            manual_sources: [{ id: "S-1", enabled: true }],
          }),
          reviewed("bakery", "start"),
        ],
        { stopping: [depot] },
      ),
    ),
    [
      "Example Board: You follow it with a source of your own. Before: Starts when you confirm.",
      "Example Bakery: Starts when you confirm. Before: Not on the list.",
      "Example Depot: Stops when you confirm. Before: Not on the list.",
      "Example Clinic: Not on the list. Before: Starts when you confirm.",
    ],
  );
  assert.deepEqual(changes(before), [
    "The same sources start and stop, but their details changed.",
  ]);
  assert.deepEqual(
    directory.reviewChanges(
      reviewOf(before.items, { stopping: [depot] }),
      before,
      nameOf,
    ),
    ["Example Depot: Not on the list. Before: Stops when you confirm."],
  );
});

test("a choice is confirmed only with its whole scope and nothing left to do", () => {
  const idle = reviewOf([reviewed("board-de", "none")]);
  const scope = {
    kinds: [...ALL.kinds].sort(),
    cities: null,
    excluded_keys: [],
  };
  const confirmed = (scope, review = idle) =>
    directory.isConfirmed({
      state: { confirmed: scope, selection: ALL },
      review,
    });
  assert.equal(confirmed(scope), true);
  assert.equal(confirmed(null), false);
  // Every city is not the same as nationwide sources only.
  assert.equal(confirmed({ ...scope, cities: [] }), false);
  assert.equal(confirmed({ ...scope, excluded_keys: ["clinic"] }), false);
  assert.equal(
    confirmed(scope, reviewOf([reviewed("board-de", "start")])),
    false,
  );
});

test("a fresh confirmation of the same choice settles a conflict", () => {
  const read = {
    state: { selection: null },
    review: reviewOf([reviewed("clinic", "start")]),
  };
  const refused = directory.afterConfirmation(
    { read },
    new ApiError({ code: "conflict" }, 409),
  );
  const confirmed = {
    state: { selection: ALL, confirmed: { ...ALL, cities: null } },
    review: reviewOf([], { review_digest: "new" }),
  };
  assert.deepEqual(directory.updateSnapshot(refused, confirmed), {
    read: confirmed,
  });
  const other = { ...ALL, kinds: ["personio"] };
  const narrowed = {
    state: { selection: other, confirmed: { ...other, cities: null } },
    review: reviewOf([], { selection: other, review_digest: "other" }),
  };
  assert.equal(directory.updateSnapshot(refused, narrowed).mismatch, narrowed);
});

test("a mismatch stays through missing, equal and already confirmed reads", () => {
  const read = {
    state: { selection: null },
    review: reviewOf([reviewed("clinic", "start")]),
  };
  const shown = { read };
  const newer = { ...read, review: reviewOf([], { review_digest: "new" }) };
  const locked = directory.updateSnapshot(shown, newer);
  assert.equal(locked.read, read);
  assert.equal(locked.mismatch, newer);
  const confirmed = {
    state: { selection: ALL, confirmed: { ...ALL, cities: null } },
    review: reviewOf([]),
  };
  for (const refresh of [undefined, read, confirmed]) {
    assert.equal(directory.updateSnapshot(locked, refresh), locked);
  }
  const again = { ...locked, reviewing: true };
  assert.equal(directory.updateSnapshot(again, undefined), again);
  assert.deepEqual(directory.updateSnapshot(again, newer), { read: newer });
});

test("a second look keeps the changes visible while loading and after failure", () => {
  const read = { review: reviewOf([reviewed("clinic", "start")]) };
  const mismatch = {
    review: reviewOf([reviewed("clinic", "none")], { review_digest: "new" }),
  };
  const again = { read, mismatch, reviewing: true };
  for (const failed of [false, true]) {
    const status = directory.reviewStatus(again, failed);
    assert.equal(status.reviewing, !failed);
    assert.deepEqual(
      directory.reviewChanges(status.current.review, mismatch.review, nameOf),
      ["Example Clinic: Stays on. Before: Starts when you confirm."],
    );
  }
  assert.equal(
    directory.reviewStatus({ read, reviewing: true }, false).current,
    undefined,
  );
});

test("undoing an edit before the next request can reuse the same read", () => {
  const read = { state: { selection: null }, review: reviewOf([]) };
  assert.deepEqual(directory.updateSnapshot({ read, reviewing: true }, read), {
    read,
  });
});

test("a confirmation replaces the old selection even without a new review", () => {
  const selection = { ...ALL, excluded_keys: ["clinic"] };
  const read = {
    directory: RELEASE,
    state: { selection: ALL },
    review: reviewOf([reviewed("clinic", "stop")], { selection }),
  };
  const saved = { selection, confirmed: { ...selection, cities: null } };
  const accepted = directory.afterConfirmation({ read }, saved);
  const failed = directory.updateSnapshot(accepted, undefined);
  assert.equal(failed.answer, "accepted");
  assert.equal(failed.read.state, saved);
  assert.equal(failed.read.review, undefined);
  assert.equal(failed.mismatch, undefined);
  assert.equal(directory.updateSnapshot(failed, read).mismatch, read);
});

test("asking again keeps a lost answer until the read succeeds", () => {
  const read = { state: { selection: null }, review: reviewOf([]) };
  const lost = directory.afterConfirmation({ read }, new Error("offline"));
  const asking = { ...lost, reviewing: true };
  assert.equal(directory.updateSnapshot(asking, undefined).answer, "lost");
  assert.equal(directory.updateSnapshot(asking, { ...read }).answer, undefined);
});

test("the confirmed scope counts exclusions only for selected providers", () => {
  const scope = {
    kinds: ["personio"],
    cities: null,
    excluded_keys: ["clinic", "bakery", "unlisted"],
  };
  assert.equal(
    directory.scopeLine(scope, {}, RELEASE.items),
    "Personio, all of Germany, without 1 source you took off",
  );
  assert.equal(
    directory.scopeLine(
      { ...scope, kinds: ["personio", "greenhouse"] },
      {},
      RELEASE.items,
    ),
    "Personio and Greenhouse, all of Germany, without 2 sources you took off",
  );
});

test("a scope tells all cities from sources for the whole country", () => {
  const line = (scope) =>
    directory.scopeLine(
      { excluded_keys: [], ...scope },
      {
        personio: "Personio",
      },
      RELEASE.items,
    );
  const kinds = ["arbeitnow", "personio"];
  assert.equal(
    line({ kinds, cities: null }),
    "Arbeitnow and Personio, all of Germany",
  );
  assert.equal(
    line({ kinds: ["personio"], cities: [] }),
    "Personio, only those for all of Germany",
  );
  assert.equal(
    line({ kinds: ["personio"], cities: ["Munich"] }),
    "Personio, Munich and all of Germany",
  );
  assert.equal(
    line({ kinds: ["personio"], cities: ["Berlin", "Leipzig", "Munich"] }),
    "Personio, Berlin, Leipzig, Munich and all of Germany",
  );
  assert.equal(line({ kinds: [], cities: null }), "nothing");
});

test("a check of a reviewed source says why it waits", () => {
  const provider = {
    id: "arbeitnow",
    name: "Arbeitnow",
    policy: { enabled: true },
    runtime: {},
  };
  const why = (gate) =>
    waiting.waitingReason("arbeitnow", { providers: [provider], ...gate }, NOW);
  assert.equal(why({}), "");
  assert.equal(
    why({ collection: { enabled: false } }),
    "all checks are paused",
  );
  assert.equal(
    why({ automation: { paused: true } }),
    "all automatic work is paused",
  );
  const recovery = (cause) => ({
    collection: { enabled: false },
    automation: { paused: true, recovery: { cause } },
  });
  assert.equal(
    why(recovery("restore")),
    "Chai waits until you have looked at your data",
  );
  // After an unproven stop collection continues, so another reason holds.
  assert.equal(why(recovery("unclean_stop")), "all automatic work is paused");
  assert.equal(
    why({ providers: [{ ...provider, policy: { enabled: false } }] }),
    "requests to Arbeitnow are off",
  );
  const cooling = (hours) => ({
    providers: [
      {
        ...provider,
        runtime: { cooldown_until: hoursAgo(-hours).toISOString() },
      },
    ],
  });
  assert.equal(why(cooling(1)), "Arbeitnow asked chai to wait until 13:00");
  assert.equal(why(cooling(-1)), "");
  const map = { ...cooling(1).providers[0], id: "career_ops" };
  assert.equal(
    waiting.waitingReason("career_ops", { providers: [map] }, NOW),
    "chai can visit the Map again at 13:00",
  );
});

test("the confirmed sources sum up where their checks stand", () => {
  const checked = (state, created) =>
    source({ last_run: { state, counts: { created } } });
  assert.equal(
    directory.checksLine([
      checked("queued"),
      checked("running"),
      checked("succeeded", 4),
      checked("succeeded", 1),
      source({
        kind: "career_ops",
        last_run: { state: "succeeded", partial: true },
      }),
      checked("failed"),
      source({ last_run: { state: "queued", started_at: "2026-01-01" } }),
      undefined,
    ]),
    "1 waiting for their first look, 1 waiting to go on, 1 being read now, 2 read, 1 partly read, 1 did not work, 1 not loaded here, 5 new jobs",
  );
});

test("a new source begins with the work and the place of the first steps", () => {
  const titles = sourceForm.titlesIn;
  assert.deepEqual(titles("Pflegefachkraft, Registered nurse"), [
    "Pflegefachkraft",
    "Registered nurse",
  ]);
  assert.deepEqual(titles("Forward deployed or backend work"), [
    "Forward deployed",
    "backend",
  ]);
  assert.deepEqual(titles("Lehrerin oder Dozentin"), ["Lehrerin", "Dozentin"]);
  assert.deepEqual(titles(" "), []);
  const { query, location, country, include } = sourceForm.wishedFor(
    sourceForm.draftOf(undefined, "france"),
    { work: "Electrician", place: "Graz, Austria" },
  );
  assert.deepEqual(
    [query, location, country, include],
    ["Electrician", "Graz, Austria", "austria", ""],
  );
  // One search has one title. No title is a condition that nobody asked for.
  const several = sourceForm.wishedFor(sourceForm.draftOf(undefined, ""), {
    work: "Baker, confectioner",
    place: "",
  });
  assert.equal(several.query, "Baker");
  assert.equal(several.include, "");
});

test("the preferred field and city come first without changing the choice", () => {
  const local = { ...RELEASE.items[1], industries: ["AI agents", "robotics"] };
  const away = { ...RELEASE.items[2], industries: ["industrial AI"] };
  const shop = { ...RELEASE.items[0], industries: ["retail"] };
  const entries = [shop, away, local];
  assert.deepEqual(
    directory.fieldFirst(entries, "Agent engineer", ["Munich"]),
    [local, shop, away],
  );
  assert.deepEqual(directory.fieldFirst(entries, "AI engineer", ["Munich"]), [
    local,
    away,
    shop,
  ]);
  assert.deepEqual(directory.fieldFirst(entries, "Robotics", null), [
    local,
    shop,
    away,
  ]);
  assert.deepEqual(directory.fieldFirst(entries, "", null), [
    shop,
    away,
    local,
  ]);
});

test("job titles promote fields in the released industry tags, never generic titles", () => {
  const boards = JSON.parse(
    readFileSync(
      new URL(
        "../../backend/chai/jobs/discovery/directory.json",
        import.meta.url,
      ),
      "utf8",
    ),
  ).map((row) => ({ ...row, cities: Object.values(row.cities ?? {}).flat() }));
  const tools = boards.find((row) =>
    row.industries.includes("developer tools"),
  );
  const games = boards.find((row) =>
    row.industries.some((tag) => tag.includes("games")),
  );
  const before = [tools, ...boards.filter((row) => row !== tools)];
  for (const [roles, field] of [
    ["AI engineer", "AI"],
    ["agents", "AI agents"],
    ["robotics", "robotics"],
    ["computer vision", "computer vision"],
    ["simulation", "simulation"],
    ["game developer", "games"],
    ["platform engineer", "platform engineering"],
  ]) {
    const [first] = directory.fieldFirst(before, roles, null);
    assert.ok(
      first.industries.some((tag) =>
        tag.toLowerCase().includes(field.toLowerCase()),
      ),
      roles,
    );
  }
  assert.equal(directory.fieldFirst(before, "game developer", null)[0], games);
  const local = before.filter((row) => row.cities.includes("Munich"));
  for (const role of [
    "game developer",
    "forward deployed engineer",
    "software developer",
    "engineering manager",
  ]) {
    assert.deepEqual(
      directory.fieldFirst(local, role, ["Munich"]).map((e) => e.board),
      local.map((e) => e.board),
      role,
    );
  }
});

test("a shared board counts once and narrowing to one country changes the scope", () => {
  const items = [
    RELEASE.items[0],
    { ...RELEASE.items[1], other_countries: { NL: ["Amsterdam"] } },
    { ...RELEASE.items[2], country: "TR", cities: ["İstanbul"] },
  ];
  const release = { items, revision: 8 };
  const all = directory.proposal(release, null);
  assert.deepEqual(directory.places(all), { DE: null, NL: null, TR: null });
  const both = directory.proposal(release, ["Munich", "Amsterdam"]);
  assert.deepEqual(
    directory.options(release, null, both).sources,
    items.slice(0, 2),
  );
  assert.deepEqual(directory.reach(items, ["Munich", "Amsterdam"]), {
    there: 1,
    everywhere: 1,
  });
  const local = directory.proposal(release, ["Munich"]);
  assert.equal(directory.sameChoice(local, both), false);
  assert.equal(
    directory.sameChoice(both, {
      ...both,
      country: "NL",
      cities: ["Amsterdam"],
      other_countries: { DE: ["Munich"] },
    }),
    true,
  );
  assert.equal(
    directory.isConfirmed({
      state: { selection: both, confirmed: local },
      review: reviewOf([], { selection: both }),
    }),
    false,
  );
  assert.deepEqual(
    directory.cityChoices(items, []).map((row) => row.name),
    ["Berlin", "Munich", "Amsterdam", "İstanbul"],
  );
});

test("a company keeps only the chosen centres and distances, even after clearing", () => {
  const city = { id: 123, name: "York", country: "United Kingdom", km: 30 };
  const saved = source({
    kind: "greenhouse",
    filters: { circles: [{ id: 123, km: 30 }] },
    circles: [city],
  });
  const draft = sourceForm.draftOf(saved);
  assert.equal(draft.places.cities[0].text, "York");
  draft.places.cities[0].km = "0";
  const send = () => sourceForm.bodyOf(draft, saved, true).filters;
  assert.deepEqual(send().circles, [{ id: 123, km: 0 }]);
  draft.places.cities = [];
  assert.deepEqual(send().circles, []);
  assert.deepEqual(send().locations, []);
  draft.places = ["Berlin"];
  assert.deepEqual(send().circles, []);
  assert.deepEqual(send().locations, ["Berlin"]);
});

test("site searches send one distance locally and use it for new Arbeitsagentur requests", () => {
  const picked = {
    id: 2867714,
    name: "Munich",
    country: "Germany",
    state: "Bavaria",
  };
  const draft = {
    ...sourceForm.draftOf(undefined),
    kind: "search",
    query: "Baker",
    location: "Munich",
    country: "germany",
    sites: ["arbeitsagentur", "linkedin"],
    places: { cities: [{ text: "Munich", picked, km: "17" }] },
  };
  const search = sourceForm.bodyOf(draft);
  assert.deepEqual(search.filters.circles, [{ id: picked.id, km: 17 }]);
  assert.equal(search.config.radius_km, 17);
  assert.equal(search.config.location, "Munich");
  const legacy = {
    kind: "sites",
    config: { ...search.config, radius_km: 25, is_remote: true },
    filters: { locations: ["Munich"] },
  };
  const kept = sourceForm.bodyOf(sourceForm.draftOf(legacy), legacy, true);
  assert.equal(kept.config.radius_km, 25);
  assert.equal(kept.config.is_remote, true);
  assert.deepEqual(kept.filters.locations, ["Munich"]);
  assert.equal(kept.filters.circles, undefined);
});

test("new providers join the draft without changing saved exclusions", () => {
  const saved = {
    country: "DE",
    cities: ["Munich"],
    kinds: ["greenhouse"],
    excluded_keys: ["example-board"],
  };
  const state = {
    selection: saved,
    confirmed: { avature_added: true, phenom_added: true },
  };
  const draft = directory.initialChoice({ state });
  assert.deepEqual(draft, {
    ...saved,
    kinds: ["greenhouse", "avature", "phenom"],
  });
  assert.deepEqual(saved.kinds, ["greenhouse"]);
});
