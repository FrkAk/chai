import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
// Node strips the types of these modules; none of them uses React.
const model = await import("../src/screens/templates/model.ts");
const starters = await import("../src/screens/templates/starters.ts");
const preferences = await import("../src/screens/preferences/model.ts");

const example = (name) =>
  readFileSync(new URL(`../../examples/${name}`, import.meta.url), "utf8");

test("the example templates are the repository's examples", () => {
  assert.equal(starters.EXAMPLE_CV.tex, example("cv.tex"));
  assert.equal(starters.EXAMPLE_CV.kind, "cv");
  assert.equal(starters.EXAMPLE_LETTER.tex, example("letter.tex"));
  assert.equal(starters.EXAMPLE_LETTER.kind, "letter");
});

test("limits are typed; other rules are kept as they are", () => {
  const rules = { engine: "lualatex", max_pages: 1, max_bullets: 4 };
  assert.equal(model.limitOf(rules, "max_pages"), 1);
  assert.equal(model.limitOf({ max_pages: "2" }, "max_pages"), null);
  assert.deepEqual(
    model.withLimits(rules, {
      max_pages: "2",
      max_bullets: "",
      max_bullet_chars: "180",
    }),
    { engine: "lualatex", max_pages: 2, max_bullet_chars: 180 },
  );
  assert.equal(model.limitError("", 20), null);
  assert.equal(model.limitError("3", 20), null);
  for (const text of ["0", "21", "1.5", "two"])
    assert.match(model.limitError(text, 20), /whole number/);
  assert.deepEqual(model.otherRules(rules), [
    { label: "Engine", value: "lualatex" },
  ]);
});

test("a template's kind, name and copy name come from plain words", () => {
  assert.equal(model.kindOfFile("my-cover-letter.tex"), "letter");
  assert.equal(model.kindOfFile("resume.tex"), "cv");
  assert.equal(model.nameOfFile("my-cv_2026.tex"), "My cv 2026");
  assert.equal(model.copyName("CV", ["CV"]), "CV copy");
  assert.equal(model.copyName("CV", ["CV", "CV copy"]), "CV copy 2");
  const now = new Date(2026, 10, 14, 15, 0);
  const changed = (...day) => model.changedText(new Date(...day), now);
  assert.equal(changed(2026, 10, 14, 12, 0), "Changed 3h ago");
  assert.equal(changed(2026, 10, 14, 14, 59, 30), "Changed just now");
  assert.equal(changed(2026, 10, 13, 9, 0), "Changed yesterday");
  assert.equal(changed(2026, 10, 1), "Changed 1 November");
});

test("CVs come before letters, and the used look first", () => {
  const look = (name, kind, is_default = false) => ({ name, kind, is_default });
  assert.deepEqual(
    model
      .inOrder([
        look("Letter", "letter", true),
        look("Look 10", "cv"),
        look("Look 2", "cv"),
        look("Plain", "cv", true),
      ])
      .map(({ name }) => name),
    ["Plain", "Look 2", "Look 10", "Letter"],
  );
});

test("the picture of a look is its newest PDF", () => {
  const file = (name, created_at, media_type = "application/pdf") => ({
    name,
    created_at,
    media_type,
  });
  const files = [
    file("old.pdf", "2026-01-01"),
    file("new.pdf", "2026-02-01"),
    file("photo.png", "2026-03-01", "image/png"),
  ];
  assert.equal(model.sampleOf(files).name, "new.pdf");
  assert.equal(model.sampleOf(files.slice(2)), undefined);
});

test("a section keeps its lines, two examples and one place", () => {
  assert.deepEqual(
    preferences.removed([{ text: "a" }, { text: "b" }], 5, "b"),
    [{ text: "a" }],
  );
  // Every section shows two examples while it is empty.
  for (const section of preferences.SECTIONS)
    assert.equal(section.examples.length, 2);
  // And every section has one place: the rules for agents are in the settings.
  assert.deepEqual(
    [...Object.values(preferences.PAGES).flat(), "working_with_me"].sort(),
    preferences.SECTIONS.map(({ name }) => name).sort(),
  );
});
