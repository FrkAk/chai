import assert from "node:assert/strict";
import { test } from "node:test";
import * as names from "../src/screens/sources/names.ts";

const row = (more) =>
  names.rowOf({ query: "Nurse", country: "austria", ...more });

test("each line is one title, and the same title counts once", () => {
  assert.deepEqual(names.linesOf("Nurse\n\n  Ward   sister \nNURSE"), [
    "Nurse",
    "Ward sister",
  ]);
  assert.deepEqual(names.linesOf(" \n"), []);
});

test("the answers of the first steps become titles and one place", () => {
  const wished = (work, place) => names.wishedNames({ work, place });
  assert.deepEqual(wished("Bookkeeper, payroll clerk", "Graz, Austria"), {
    titles: "Bookkeeper\nPayroll clerk",
    place: "Graz, Austria",
    country: "austria",
  });
  assert.equal(wished("Nurse", "Vienna or Linz").place, "Vienna");
  assert.equal(wished("Nurse", "Remote").place, "");
});

test("titles go into the sentence about the work once, and the others stay", () => {
  const add = (work, ...titles) => {
    const items = [
      { text: "Small teams" },
      ...[work || []].flat().map((one) => ({ text: `Roles: ${one}` })),
      { text: "Where: Graz" },
    ];
    const preferences = {
      sections: [{ section: "looking_for", version: 4, items }],
      settings: { version: 1, spoken_languages: [] },
    };
    return names.withTitles(preferences, titles);
  };
  const kept = (...given) =>
    add(...given).body.items.find(({ text }) => text.startsWith("Roles: "))
      .text;
  const { count, body, sentence, fits } = add(
    "Bookkeeper or payroll clerk",
    "PAYROLL  clerk",
    "Tax clerk",
    "tax clerk",
    "Buchhalterin",
  );
  assert.deepEqual([count, fits], [2, true]);
  assert.deepEqual(body, {
    expected_version: 4,
    items: [
      { text: "Small teams" },
      {
        text: "Roles: Bookkeeper or payroll clerk; Tax clerk; Buchhalterin",
      },
      { text: "Where: Graz" },
    ],
  });
  // The person reads the whole sentence before it is written.
  assert.equal(sentence, body.items[1].text);
  // Nothing is missing, also of a title with a comma in it.
  assert.equal(add("Bookkeeper, payroll clerk", "Payroll clerk"), null);
  assert.equal(add("Clerk, Nurse, ICU", "Nurse, ICU"), null);
  assert.equal(add("Nurse"), null);
  // Whatever the person wrote is kept, and a new title stands apart from it.
  assert.equal(kept("Nurse,", "Ward sister"), "Roles: Nurse; Ward sister");
  assert.equal(
    kept("Nurse\nWard sister", "Midwife"),
    "Roles: Nurse\nWard sister; Midwife",
  );
  assert.equal(add("Nurse\nWard sister", "ward sister"), null);
  assert.equal(
    kept("Any office work except sales", "Bookkeeper"),
    "Roles: Any office work except sales; Bookkeeper",
  );
  assert.equal(
    kept("Nurse in a small home.", "Ward sister"),
    "Roles: Nurse in a small home. Ward sister",
  );
  assert.equal(add("Nurse in a small home. Ward sister", "Ward sister"), null);
  // A second sentence about the work counts, and the first one grows.
  const two = ["Nurse", "Midwife"];
  assert.equal(add(two, "Midwife"), null);
  assert.equal(
    kept(two, "Midwife", "Ward sister"),
    "Roles: Nurse; Ward sister",
  );
  // Without a sentence about the work there is one now.
  assert.equal(kept("", "Ward sister"), "Roles: Ward sister");
  assert.equal(add("", "Ward sister").body.items.length, 3);
  // One sentence holds 2,000 characters.
  assert.equal(add("", "N".repeat(1993)).fits, true);
  assert.equal(add("", "N".repeat(1994)).fits, false);
});

test("a search that is there is found, one that is on first", () => {
  const source = (id, enabled, config) => ({
    id,
    kind: "sites",
    enabled,
    config: { query: "nurse", country: "austria", ...config },
  });
  const paused = source("paused", false, { location: "Graz, Austria" });
  const on = source("on", true, { location: "graz" });
  const found = (one, list) => names.sourceOf(one, list)?.id;
  assert.equal(found(row({ place: "Graz" }), [paused, on]), "on");
  assert.equal(found(row({ place: "Graz" }), [paused]), "paused");
  assert.equal(found(row({ place: "Linz" }), [paused, on]), undefined);
  assert.equal(
    found(row({}), [source("all", true, { location: "Austria" })]),
    "all",
  );
  assert.equal(found(row({ place: "Graz", remote: true }), [on]), undefined);
});

test("a row is sent under one key until it says something else", () => {
  const first = names.sending(row({ place: "Graz" }), ["indeed"]);
  const again = names.sending(first.row, ["indeed"]);
  assert.equal(again.item.idempotency_key, first.item.idempotency_key);
  const other = names.sending({ ...first.row, place: "Linz" }, ["indeed"]);
  assert.notEqual(other.item.idempotency_key, first.item.idempotency_key);
  assert.equal(first.item.config.location, "Graz");
  assert.equal(first.item.name, "Nurse, Graz");
});

test("a run that ended without names says what helps", () => {
  const why = (code, reset = null) =>
    names.whyNot({ code, reset, provider: "codex", state: "failed" });
  assert.equal(why("signed_out").what, "Codex is signed out.");
  assert.equal(why("pending_quota").help, "Ask again later.");
  assert.equal(why("model_unavailable").help, "Choose another in Settings.");
  assert.equal(
    why("codex_warning").help,
    "Check your Codex settings before trying again.",
  );
  assert.equal(why("pending_quota", "3:45pm").help, "Ask again at 3:45pm.");
  assert.equal(why(null).what, "You stopped it.");
});

test("a remote proposal keeps the place the person saw", () => {
  const sites = ["linkedin", "indeed", "glassdoor"];
  for (const place of ["Graz", "Graz or Linz", "Graz, Österreich", "Europe"]) {
    const [search] = names.rowsOf([row({ place, remote: true })]);
    assert.equal(search.place, place);
    assert.equal(names.sending(search, sites).item.config.location, place);
  }
});

test("a typed search with a distance is distinct from a search of the same words", () => {
  const city = {
    id: 2778067,
    name: "Graz",
    state: "Styria",
    country: "Austria",
    km: 12,
  };
  const first = names.sending(row({ place: "Graz", city }), [
    "indeed",
    "arbeitsagentur",
  ]);
  assert.deepEqual(first.item.filters.circles, [{ id: city.id, km: 12 }]);
  assert.equal(first.item.config.radius_km, 12);
  const saved = { ...first.item, circles: [city] };
  assert.equal(names.sourceOf(first.row, [saved]), saved);
  assert.equal(
    names.sourceOf({ ...first.row, city: undefined }, [saved]),
    undefined,
  );
  const changed = { ...first.row, city: { ...city, km: 33 } };
  assert.equal(names.sourceOf(changed, [saved]), undefined);
  assert.notEqual(
    names.sending(changed, ["indeed", "arbeitsagentur"]).row.key,
    first.row.key,
  );
});
